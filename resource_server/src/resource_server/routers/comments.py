from datetime import UTC, datetime
from functools import partial
from http import HTTPMethod
from typing import Annotated, Final
from uuid import uuid4

from auxillary.data_structures.enriched.exceptions import EnrichedHTTPException
from auxillary.data_structures.enriched.link_builder import HypermediaLinkBuilder
from auxillary.data_structures.uow import MultiRepositoryWorkCoordinator
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from resource_auxillary.cache import (
    derive_cache_key,
)
from resource_auxillary.datastructures.payloads.assosciation import (
    CommentReportAssosciation,
    CommentVoteAssosciation,
)
from resource_auxillary.datastructures.payloads.standalone import (
    CommentDeletion,
)
from resource_auxillary.events import (
    DatabaseCounterUpdate,
    Event,
)
from resource_auxillary.strings import (
    NAME_SEPERATOR,
    Action,
    EventName,
)

from resource_server.datastructures.exceptions import UniquenessViolationError
from resource_server.depedencies.local import (
    get_cache_manager,
    get_comment_repository,
    get_forum_repository,
    get_hypermedia_link_builder,
    get_inbox_repository,
    get_multirepository_work_coordinator,
    get_post_repository,
)
from resource_server.depedencies.request import validate_access_token
from resource_server.models.admin_permissions import AdminPermissions, check_permission
from resource_server.models.events.counters import (
    prepare_entity_existence_update,
    prepare_entity_report_update,
    prepare_vote_counter_update,
)
from resource_server.models.requests import CommentModel, ReportModel, VoteModel
from resource_server.repositories.comment import CommentRepository, CommentResult
from resource_server.repositories.forum import ForumAdminResult, ForumRepository
from resource_server.repositories.inbox import InboxRepository
from resource_server.repositories.posts import PostRepository, PostResult
from resource_server.subsystems.cache_manager import CacheManager
from resource_server.utils.hypermedia import single_link_hypermedia
from resource_server.utils.typing import StandardAccessTokenClaims

COMMENTS: Final[APIRouter] = APIRouter()


@COMMENTS.post("/")
async def comment_on_post(
    post_id: int,
    access_token: Annotated[StandardAccessTokenClaims, Depends(validate_access_token)],
    comment_model: CommentModel,
    post_repo: Annotated[PostRepository, Depends(get_post_repository)],
    comment_repo: Annotated[CommentRepository, Depends(get_comment_repository)],
    inbox_repo: Annotated[InboxRepository, Depends(get_inbox_repository)],
    cache_manager: Annotated[CacheManager, Depends(get_cache_manager)],
    work_coordinator: Annotated[
        MultiRepositoryWorkCoordinator, Depends(get_multirepository_work_coordinator)
    ],
) -> JSONResponse:
    post_cache_key: Final[str] = derive_cache_key(PostResult.resource_name, post_id)

    post: PostResult | None = await cache_manager.distributed_get_or_load(
        post_cache_key, partial(post_repo.get_post, post_id), PostResult
    )
    if not post:
        raise HTTPException(404, f"No post with id {post_id} found")
    if post.closed:
        raise HTTPException(409, "Post closed")

    intent_id: Final[str] = comment_model.client_tag or uuid4().hex

    lock, latest_intent = await cache_manager.fetch_indicators(
        str(access_token["sid"]),
        intent_id,
        CommentResult.resource_name,
        Action.CREATE,
    )

    if lock or latest_intent:
        raise HTTPException(409, "Identical request being processed")

    async with work_coordinator.external_work_context(comment_repo, inbox_repo):
        comment_id: Final[int] = await comment_repo.create_comment(
            access_token["sid"], post.forum_id, post.id_, comment_model.body
        )
        counter_updates: tuple[DatabaseCounterUpdate, ...] = (
            prepare_entity_existence_update(
                comment_id, access_token["sid"], EventName.COMMENT_CREATE
            )
        )
        event: Event = Event(name=EventName.COMMENT_CREATE)
        await inbox_repo.insert_event(event, *counter_updates)
    return JSONResponse({"message": "Comment created"}, 202)


@COMMENTS.delete("/{comment_id}")
async def delete_comment(
    post_id: int,
    comment_id: int,
    access_token: Annotated[StandardAccessTokenClaims, Depends(validate_access_token)],
    cache_manager: Annotated[CacheManager, Depends(get_cache_manager)],
    comment_repo: Annotated[CommentRepository, Depends(get_comment_repository)],
    forum_repo: Annotated[ForumRepository, Depends(get_forum_repository)],
    inbox_repo: Annotated[InboxRepository, Depends(get_inbox_repository)],
    work_coordinator: Annotated[
        MultiRepositoryWorkCoordinator, Depends(get_multirepository_work_coordinator)
    ],
    link_builder: Annotated[
        HypermediaLinkBuilder, Depends(get_hypermedia_link_builder)
    ],
) -> JSONResponse:
    comment_cache_key: Final[str] = derive_cache_key(
        CommentResult.resource_name, comment_id
    )
    comment: CommentResult | None = await cache_manager.distributed_get_or_load(
        comment_cache_key, partial(comment_repo.get_comment, comment_id), CommentResult
    )

    if not comment:
        raise EnrichedHTTPException(
            404,
            "Comment not found",
            hypermedia=single_link_hypermedia(
                link_builder,
                "get_post_comments",
                "collection",
                HTTPMethod.GET,
                post_id=post_id,
            ),
        )
    if comment.author_id != access_token["sid"]:
        # Check for forum admin
        forum_admin: (
            ForumAdminResult | None
        ) = await cache_manager.distributed_get_or_load(
            derive_cache_key(
                ForumAdminResult.resource_name,
                NAME_SEPERATOR.join(
                    (str(comment.parent_forum), str(access_token["sid"]))
                ),
            ),
            partial(
                forum_repo.get_forum_admin,
                comment.parent_forum,
                access_token["sid"],
            ),
            ForumAdminResult,
        )
        if not forum_admin:
            raise HTTPException(403, "Only author and admins can delete comments")
        if not check_permission(forum_admin.role, AdminPermissions.DELETE_COMMENT):
            raise HTTPException(403, "Insufficient permissions to delete comment")

    async with work_coordinator.external_work_context(comment_repo, inbox_repo):
        deletion_result: int | None = await comment_repo.soft_delete_comment(comment_id)
        if not deletion_result:
            raise HTTPException(410, "Comment already deleted")
        counter_updates: tuple[DatabaseCounterUpdate, ...] = (
            prepare_entity_existence_update(
                comment_id, access_token["sid"], EventName.COMMENT_DELETE
            )
        )
        deletion_event: Event = Event(
            name=EventName.COMMENT_DELETE,
            payload=CommentDeletion(comment_id=comment_id),
        )
        await inbox_repo.insert_event(deletion_event, *counter_updates)

    return JSONResponse({"message": "Comment deleted"}, 202)


@COMMENTS.post("/{comment_id}/votes")
async def vote_comment(
    post_id: int,
    comment_id: int,
    access_token: Annotated[StandardAccessTokenClaims, Depends(validate_access_token)],
    vote_model: VoteModel,
    cache_manager: Annotated[CacheManager, Depends(get_cache_manager)],
    comment_repo: Annotated[CommentRepository, Depends(get_comment_repository)],
    inbox_repo: Annotated[InboxRepository, Depends(get_inbox_repository)],
    work_coordinator: Annotated[
        MultiRepositoryWorkCoordinator, Depends(get_multirepository_work_coordinator)
    ],
    link_builder: Annotated[
        HypermediaLinkBuilder, Depends(get_hypermedia_link_builder)
    ],
) -> JSONResponse:
    comment_cache_key: Final[str] = derive_cache_key(
        CommentResult.resource_name, comment_id
    )
    comment: CommentResult | None = await cache_manager.distributed_get_or_load(
        comment_cache_key, partial(comment_repo.get_comment, comment_id), CommentResult
    )

    if not comment:
        raise EnrichedHTTPException(
            404,
            "Comment not found",
            hypermedia=single_link_hypermedia(
                link_builder,
                "get_post_comments",
                "collection",
                HTTPMethod.GET,
                post_id=post_id,
            ),
        )

    delta: int = vote_model.vote
    existing_vote: bool | None = await comment_repo.get_vote(
        post_id, access_token["sid"]
    )
    if existing_vote:
        if existing_vote == vote_model.vote:
            raise EnrichedHTTPException(
                409,
                f"Comment already {'upvoted' if vote_model.vote == 1 else 'downvoted'}",
                hypermedia=single_link_hypermedia(
                    link_builder,
                    "unvote_comment",
                    "remove-vote",
                    HTTPMethod.DELETE,
                    query={"post_id": post_id},
                    comment_id=comment_id,
                ),
            )
        # If not same vote, then the current vote is a switch
        delta *= 2

    async with work_coordinator.external_work_context(inbox_repo, comment_repo):
        counter_updates: tuple[DatabaseCounterUpdate, ...] = (
            prepare_vote_counter_update(
                comment_id, comment.author_id, delta, EventName.COMMENT_VOTE
            )
        )
        payload: CommentVoteAssosciation = CommentVoteAssosciation(
            user_id=access_token["sid"],
            comment_id=comment_id,
            vote=vote_model.vote,
        )
        vote_event: Event = Event(
            name=EventName.COMMENT_VOTE,
            payload=payload,
        )
        try:
            await comment_repo.vote_on_comment(
                comment_id, access_token["sid"], vote_model.vote
            )
        except UniquenessViolationError as e:
            raise HTTPException(409, "Duplicate vote") from e
        await inbox_repo.insert_event(vote_event, *counter_updates)

    return JSONResponse({"message": "Voted"}, 202)


@COMMENTS.delete("/{comment_id}/votes")
async def unvote_comment(
    post_id: int,
    comment_id: int,
    access_token: Annotated[StandardAccessTokenClaims, Depends(validate_access_token)],
    cache_manager: Annotated[CacheManager, Depends(get_cache_manager)],
    comment_repo: Annotated[CommentRepository, Depends(get_comment_repository)],
    inbox_repo: Annotated[InboxRepository, Depends(get_inbox_repository)],
    work_coordinator: Annotated[
        MultiRepositoryWorkCoordinator, Depends(get_multirepository_work_coordinator)
    ],
    link_builder: Annotated[
        HypermediaLinkBuilder, Depends(get_hypermedia_link_builder)
    ],
) -> JSONResponse:
    comment_cache_key: Final[str] = derive_cache_key(
        CommentResult.resource_name, comment_id
    )
    comment: CommentResult | None = await cache_manager.distributed_get_or_load(
        comment_cache_key, partial(comment_repo.get_comment, comment_id), CommentResult
    )
    if not comment:
        raise EnrichedHTTPException(
            404,
            "Comment not found",
            hypermedia=single_link_hypermedia(
                link_builder,
                "get_post_comments",
                "collection",
                HTTPMethod.GET,
                post_id=post_id,
            ),
        )

    existing_vote: bool | None = await comment_repo.get_vote(
        post_id, access_token["sid"]
    )
    if existing_vote is None:
        raise EnrichedHTTPException(
            409,
            "No vote casted on this comment",
            hypermedia=single_link_hypermedia(
                link_builder,
                "vote_comment",
                "vote",
                HTTPMethod.POST,
                query={"post_id": post_id},
                comment_id=comment_id,
            ),
        )

    delta = 1 if existing_vote is False else -1
    async with work_coordinator.external_work_context(inbox_repo, comment_repo):
        counter_updates: tuple[DatabaseCounterUpdate, ...] = (
            prepare_vote_counter_update(
                comment_id, comment.author_id, delta, EventName.COMMENT_UNVOTE
            )
        )
        payload: CommentVoteAssosciation = CommentVoteAssosciation(
            user_id=access_token["sid"], comment_id=comment_id, vote=existing_vote
        )
        vote_event: Event = Event(
            name=EventName.COMMENT_UNVOTE,
            payload=payload,
        )
        unvote_result: bool = await comment_repo.unvote_comment(
            comment_id, access_token["sid"]
        )
        if not unvote_result:
            raise HTTPException(410, "Comment deleted")
        await inbox_repo.insert_event(vote_event, *counter_updates)

    return JSONResponse({"message": "Removed vote"}, 202)


@COMMENTS.delete("/{comment_id}/votes")
async def report_comment(
    post_id: int,
    comment_id: int,
    access_token: Annotated[StandardAccessTokenClaims, Depends(validate_access_token)],
    report_model: ReportModel,
    cache_manager: Annotated[CacheManager, Depends(get_cache_manager)],
    comment_repo: Annotated[CommentRepository, Depends(get_comment_repository)],
    inbox_repo: Annotated[InboxRepository, Depends(get_inbox_repository)],
    work_coordinator: Annotated[
        MultiRepositoryWorkCoordinator, Depends(get_multirepository_work_coordinator)
    ],
    link_builder: Annotated[
        HypermediaLinkBuilder, Depends(get_hypermedia_link_builder)
    ],
    report_time: Annotated[datetime, Depends(partial(datetime.now, UTC))],
) -> JSONResponse:
    comment_cache_key: Final[str] = derive_cache_key(
        CommentResult.resource_name, comment_id
    )
    comment: CommentResult | None = await cache_manager.distributed_get_or_load(
        comment_cache_key, partial(comment_repo.get_comment, comment_id), CommentResult
    )
    if not comment:
        raise EnrichedHTTPException(
            404,
            "Comment not found",
            hypermedia=single_link_hypermedia(
                link_builder,
                "get_post_comments",
                "collection",
                HTTPMethod.GET,
                post_id=post_id,
            ),
        )

    conflict_message: str = f"Comment already reported for reason: {report_model.tag}"
    if await comment_repo.check_reported(
        comment_id, access_token["sid"], report_model.tag
    ):
        raise HTTPException(409, conflict_message)

    async with work_coordinator.external_work_context(comment_repo, inbox_repo):
        counter_updates: tuple[DatabaseCounterUpdate, ...] = (
            prepare_entity_report_update(comment_id, EventName.COMMENT_REPORT)
        )
        payload: CommentReportAssosciation = CommentReportAssosciation(
            comment_id=comment_id,
            user_id=access_token["sid"],
            report_tag=report_model.tag,
            report_description=report_model.description,
            report_time=report_time,
        )
        event: Event = Event(name=EventName.COMMENT_REPORT, payload=payload)
        try:
            await comment_repo.report_comment(
                comment_id,
                access_token["sid"],
                report_model.tag,
                report_model.description,
                report_time,
            )
        except UniquenessViolationError as e:
            raise HTTPException(409, conflict_message) from e
        await inbox_repo.insert_event(event, *counter_updates)

    return JSONResponse({"message": "post reported", "report_time": report_time}, 202)
