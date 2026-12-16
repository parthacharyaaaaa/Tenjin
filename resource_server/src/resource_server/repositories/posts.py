from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final

from sqlalchemy import Row, select, update
from sqlalchemy.dialects import postgresql
from sqlalchemy.sql.expression import delete, insert

from resource_server.datastructures.exceptions import (
    ResourceDeletedError,
    UniquenessViolationError,
)
from resource_server.datastructures.requests import SortOption
from resource_server.models.data_transport.posts import PostResult
from resource_server.models.database import Post, PostReport, PostSave, PostVote, User
from resource_server.models.database_enums import ReportTags
from resource_server.repositories.domain import AbstractResourceWorkRepository
from resource_server.utils.helpers import normalize_optional_datetime


@dataclass(slots=True)
class PostRepository(AbstractResourceWorkRepository):
    async def get_post(self, post_id: int) -> PostResult | None:
        async with self._work_scoped_session() as session:
            result: Row[tuple[Post, str]] | None = (
                await session.execute(
                    select(Post, User.username)
                    .join(User, User.id_ == Post.author_id)
                    .where((Post.id_ == post_id) & (Post.deleted.is_(False)))
                )
            ).first()
            if not result:
                return None
            return PostResult.construct_from_orm(*result.tuple())

    async def update_post(
        self,
        post_id: int,
        post_title: str | None = None,
        post_body: str | None = None,
        closed: bool = False,
    ) -> None:
        update_kw: dict[str, Any] = {}
        if post_title:
            update_kw["title"] = post_title
        if post_body:
            update_kw["body"] = post_body
        if closed:
            update_kw["closed"] = True

        if not update_kw:
            raise ValueError("Empty update set provided")

        async with self._work_scoped_session() as session:
            await session.execute(
                update(Post).where(Post.id_ == post_id).values(**update_kw)
            )

    async def get_forum_posts(
        self,
        forum_id: int,
        limit: int,
        cursor: int = 0,
        sort_option: SortOption = SortOption.DESCENDING,
        datetime_bound: datetime | None = None,
    ) -> list[PostResult]:
        datetime_bound = datetime_bound or datetime.min.replace(tzinfo=UTC)
        match sort_option:
            case SortOption.DESCENDING:
                order_clause = Post.time_posted.desc
            case SortOption.ASCENDING:
                order_clause = Post.time_posted.asc

        async with self._work_scoped_session() as session:
            posts: list[Row[tuple[Post, str]]] = list(
                (
                    await session.execute(
                        select(Post, User.username)
                        .join(User, Post.author_id == User.id_)
                        .where(
                            (Post.id_ > cursor)
                            & (Post.forum_id == forum_id)
                            & (Post.time_posted > datetime_bound)
                        )
                        .order_by(order_clause)
                        .limit(limit)
                    )
                ).all()
            )

            return [PostResult.construct_from_orm(*p.tuple()) for p in posts]

    async def get_user_posts(
        self,
        user_id: int,
        limit: int,
        cursor: int = 0,
        sort_option: SortOption = SortOption.DESCENDING,
    ) -> list[PostResult]:
        match sort_option:
            case SortOption.DESCENDING:
                order_clause = Post.time_posted.desc
            case SortOption.ASCENDING:
                order_clause = Post.time_posted.asc

        async with self._work_scoped_session() as session:
            posts: list[Row[tuple[Post, str]]] = list(
                (
                    await session.execute(
                        select(Post, User.username)
                        .join(User, Post.author_id == User.id_)
                        .where((Post.id_ > cursor) & (Post.author_id == user_id))
                        .order_by(order_clause)
                        .limit(limit)
                    )
                ).all()
            )

            return [PostResult.construct_from_orm(*p.tuple()) for p in posts]

    async def check_saved(self, post_id: int, user_id) -> bool:
        async with self._work_scoped_session() as session:
            saved: PostSave | None = (
                await session.execute(
                    select(PostSave).where(
                        (PostSave.user_id == user_id) & (PostSave.post_id == post_id)
                    )
                )
            ).scalar_one_or_none()
            return bool(saved)

    async def get_vote(self, post_id: int, user_id: int) -> bool | None:
        async with self._work_scoped_session() as session:
            vote: PostVote | None = (
                await session.execute(
                    select(PostVote).where(
                        (PostVote.voter_id == user_id) & (PostVote.post_id == post_id)
                    )
                )
            ).scalar_one_or_none()

            if not vote:
                return None

            return vote.vote_type

    async def check_reported(
        self, post_id: int, user_id, report_tag: ReportTags
    ) -> bool:
        async with self._work_scoped_session() as session:
            report: PostReport | None = (
                await session.execute(
                    select(PostReport).where(
                        (PostReport.user_id == user_id)
                        & (PostReport.post_id == post_id)
                        & (PostReport.report_tag == report_tag.value)
                    )
                )
            ).scalar_one_or_none()
            return bool(report)

    async def soft_delete_post(
        self,
        post_id: int,
        deletion_time: datetime | None = None,
        *,
        raise_on_missing: bool = True,
    ) -> None:
        async with self._work_scoped_session() as session:
            result = (
                await session.execute(
                    update(Post)
                    .where(Post.id_ == post_id, Post.time_deleted.is_(None))
                    .values(
                        deleted=True,
                        time_deleted=normalize_optional_datetime(deletion_time),
                    )
                    .returning(Post.id_)
                )
            ).scalar_one_or_none()
        if result is None and raise_on_missing:
            raise ResourceDeletedError(f"Post (ID: {post_id} already deleted)")

    async def vote_post(
        self, post_id: int, user_id: int, vote: bool, *, raise_on_conflict: bool = True
    ) -> None:
        async with self._work_scoped_session() as session:
            vote_result: Final[int | None] = (
                await session.execute(
                    postgresql.insert(PostVote)  # Best db btw
                    .values(voter_id=user_id, post_id=post_id, vote_type=vote)
                    .on_conflict_do_update(
                        index_elements=(PostVote.voter_id, PostVote.post_id),
                        set_={PostVote.vote_type: vote},
                        where=PostVote.vote_type != vote,
                    )
                    .returning(PostVote.voter_id)
                )
            ).scalar_one_or_none()

            # Duplicate vote
            if vote_result is None and raise_on_conflict:
                raise UniquenessViolationError("Duplicate vote")

    async def unvote_post(
        self, post_id: int, user_id: int, *, raise_on_missing: bool = True
    ) -> None:
        async with self._work_scoped_session() as session:
            result: int | None = (
                await session.execute(
                    delete(PostVote)
                    .where(PostVote.voter_id == user_id, PostVote.post_id == post_id)
                    .returning(PostVote.voter_id)
                )
            ).scalar_one_or_none()
        if result is not None and raise_on_missing:
            raise ResourceDeletedError("Already unvoted from post")

    async def save_post(self, post_id: int, user_id: int) -> None:
        async with self._work_scoped_session() as session:
            await session.execute(
                insert(PostSave).values(post_id=post_id, user_id=user_id)
            )

    async def unsave_post(
        self, post_id: int, user_id: int, *, raise_on_missing: bool = True
    ) -> None:
        async with self._work_scoped_session() as session:
            result: int | None = (
                await session.execute(
                    delete(PostSave)
                    .where(PostSave.user_id == user_id, PostSave.post_id == post_id)
                    .returning(PostSave.user_id)
                )
            ).scalar_one_or_none()
        if result is None and raise_on_missing:
            raise ResourceDeletedError("Post already unvoted upon")

    async def report_post(
        self,
        post_id: int,
        user_id: int,
        report_tag: ReportTags,
        report_description: str,
        report_time: datetime | None = None,
    ) -> None:
        async with self._work_scoped_session() as session:
            await session.execute(
                insert(PostReport).values(
                    user_id=user_id,
                    post_id=post_id,
                    report_tag=report_tag,
                    report_time=normalize_optional_datetime(report_time),
                    report_description=report_description,
                )
            )

    async def create_post(
        self,
        author_id: int,
        forum_id: int,
        title: str,
        body: str | None,
        time_posted: datetime | None = None,
    ) -> int:
        async with self._work_scoped_session() as session:
            return (
                await session.execute(
                    insert(Post)
                    .values(
                        author_id=author_id,
                        forum_id=forum_id,
                        title=title,
                        body_text=body,
                        time_posted=normalize_optional_datetime(time_posted),
                    )
                    .returning(Post.id_)
                )
            ).scalar_one()
