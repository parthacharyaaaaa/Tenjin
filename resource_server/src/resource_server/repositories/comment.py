from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Row, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import Insert
from sqlalchemy.sql.expression import delete, insert, update

from resource_server.datastructures.exceptions import UniquenessViolationError
from resource_server.models.data_transport.comment import CommentResult
from resource_server.models.database import Comment, CommentReport, CommentVote, User
from resource_server.models.database_enums import ReportTags
from resource_server.repositories.domain import AbstractResourceWorkRepository
from resource_server.utils.helpers import normalize_optional_datetime

type t_comment_result = Row[tuple[Comment, int, str]]


@dataclass(slots=True)
class CommentRepository(AbstractResourceWorkRepository):
    async def get_comment(self, comment_id: int) -> CommentResult | None:
        async with self._work_scoped_session() as session:
            result: t_comment_result | None = (
                await session.execute(
                    select(Comment, User.id_, User.username)
                    .select_from(Comment)
                    .join(User, User.id_ == Comment.author_id)
                    .where(Comment.id_ == comment_id)
                )
            ).first()

            if not result:
                return None

            return CommentResult.construct_from_orm(*result.tuple())

    async def get_post_comments(
        self, post_id: int, limit: int, cursor: int = 0
    ) -> list[CommentResult]:
        async with self._work_scoped_session() as session:
            results: list[t_comment_result] = list(
                (
                    await session.execute(
                        select(Comment, User.id_, User.username)
                        .select_from(Comment)
                        .join(User, User.id_ == Comment.author_id)
                        .where(
                            (Comment.id_ > cursor) & (Comment.parent_post == post_id)
                        )
                    )
                ).all()
            )

            return [CommentResult.construct_from_orm(*r.tuple()) for r in results]

    async def get_vote(self, comment_id: int, user_id: int) -> bool | None:
        async with self._work_scoped_session() as session:
            vote: CommentVote | None = (
                await session.execute(
                    select(CommentVote).where(
                        (CommentVote.voter_id == user_id)
                        & (CommentVote.comment_id == comment_id)
                    )
                )
            ).scalar_one_or_none()

            if not vote:
                return None

            return vote.vote_type

    async def check_reported(
        self, comment_id: int, user_id, report_tag: ReportTags
    ) -> bool:
        async with self._work_scoped_session() as session:
            report: CommentReport | None = (
                await session.execute(
                    select(CommentReport).where(
                        (CommentReport.user_id == user_id)
                        & (CommentReport.comment_id == comment_id)
                        & (CommentReport.report_tag == report_tag.value)
                    )
                )
            ).scalar_one_or_none()
            return bool(report)

    async def create_comment(
        self, author_id: int, parent_forum: int, parent_post: int, comment_body: str
    ) -> int:
        async with self._work_scoped_session() as session:
            comment_id: int = (
                await session.execute(
                    insert(Comment)
                    .values(
                        author_id=author_id,
                        parent_forum=parent_forum,
                        parent_post=parent_post,
                        body=comment_body,
                    )
                    .returning(Comment.id_)
                )
            ).scalar_one()
        return comment_id

    async def soft_delete_comment(
        self, comment_id: int, deletion_time: datetime | None = None
    ) -> int | None:
        async with self._work_scoped_session() as session:
            return (
                await session.execute(
                    update(Comment)
                    .where(
                        (Comment.id_ == comment_id) & (Comment.time_deleted.is_(None))
                    )
                    .values(
                        deleted=True,
                        time_deleted=normalize_optional_datetime(deletion_time),
                    )
                    .returning(Comment.id_)
                )
            ).scalar_one_or_none()

    async def vote_on_comment(
        self,
        comment_id: int,
        user_id: int,
        vote: bool,
        *,
        raise_on_duplicate: bool = True,
    ) -> None:
        async with self._work_scoped_session() as session:
            stmt: Insert = postgresql.insert(CommentVote).values(
                vote_type=vote, voter_id=user_id, comment_id=comment_id
            )
            stmt.on_conflict_do_update(
                index_elements=(CommentVote.voter_id, CommentVote.comment_id),
                set_={CommentVote.vote_type: vote},
                where=CommentVote.vote_type != vote,
            )
            result = (
                await session.execute(stmt.returning(CommentVote.voter_id))
            ).scalar_one_or_none()
            if result and raise_on_duplicate:
                raise UniquenessViolationError("Vote already casted")

    async def report_comment(
        self,
        comment_id: int,
        user_id: int,
        report_tag: ReportTags,
        report_description: str,
        report_time: datetime | None = None,
    ) -> None:
        async with self._work_scoped_session() as session:
            await session.execute(
                insert(CommentReport).values(
                    user_id=user_id,
                    comment_id=comment_id,
                    report_tag=report_tag,
                    report_description=report_description,
                    report_time=normalize_optional_datetime(report_time),
                )
            )

    async def unvote_comment(self, comment_id: int, user_id: int) -> bool:
        async with self._work_scoped_session() as session:
            return bool(
                (
                    await session.execute(
                        delete(CommentVote)
                        .where(
                            (CommentVote.voter_id == user_id)
                            & (CommentVote.comment_id == comment_id)
                        )
                        .returning(CommentVote.comment_id)
                    )
                ).scalar_one_or_none()
            )
