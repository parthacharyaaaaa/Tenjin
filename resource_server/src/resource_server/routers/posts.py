from datetime import UTC, datetime
from functools import partial
from http import HTTPMethod
from typing import Annotated, Final

from auxillary.data_structures.enriched.exceptions import EnrichedHTTPException
from auxillary.data_structures.enriched.link_builder import HypermediaLinkBuilder
from auxillary.data_structures.enriched.response import EnrichedJSONResponse
from auxillary.data_structures.uow import MultiRepositoryWorkCoordinator
from auxillary.utils import cache_repr, json_repr, to_base64url
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from resource_auxillary.cache import (
    NAME_SEPERATOR,
    derive_cache_key,
)
from resource_auxillary.datastructures.payloads.assosciation import (
    GenericPostAssosciaation,
    PostReportAssosciation,
    PostVoteAssosciation,
)
from resource_auxillary.datastructures.payloads.standalone import PostDeletion
from resource_auxillary.events import (
    DatabaseCounterUpdate,
    DownstreamDeletion,
    Event,
)
from resource_auxillary.strings import EventName

from resource_server.config.app_config import AppConfig
from resource_server.datastructures.exceptions import (
    ResourceDeletedError,
    UniquenessViolationError,
)
from resource_server.depedencies.local import (
    get_app_config,
    get_cache_manager,
    get_comment_repository,
    get_forum_repository,
    get_hypermedia_link_builder,
    get_inbox_repository,
    get_multirepository_work_coordinator,
    get_post_repository,
)
from resource_server.depedencies.request import (
    cursor_preprocessor,
    validate_access_token,
)
from resource_server.models.admin_permissions import AdminPermissions, check_permission
from resource_server.models.events.counters import (
    prepare_entity_existence_update,
    prepare_entity_report_update,
    prepare_post_save_counter_update,
    prepare_vote_counter_update,
)
from resource_server.models.events.downstream_deletion import (
    prepare_downstream_deletion_events,
)
from resource_server.models.requests import (
    PostAmendmentModel,
    PostCreationModel,
    ReportModel,
    VoteModel,
)
from resource_server.repositories.comment import CommentRepository, CommentResult
from resource_server.repositories.forum import (
    ForumAdminResult,
    ForumRepository,
    ForumResult,
)
from resource_server.repositories.inbox import InboxRepository
from resource_server.repositories.posts import PostRepository, PostResult
from resource_server.subsystems.cache_manager import CacheManager
from resource_server.utils.hypermedia import (
    paginated_collection_hypermedia,
    post_hypermedia,
    single_link_hypermedia,
)
from resource_server.utils.typing import StandardAccessTokenClaims
from resource_server.utils.validation import validate_duplicate_amendment_contents

POSTS: Final[APIRouter] = APIRouter()


@POSTS.post("/")
async def create_post(
    post_model: PostCreationModel,
    access_token: Annotated[StandardAccessTokenClaims, Depends(validate_access_token)],
    cache_manager: Annotated[CacheManager, Depends(get_cache_manager)],
    forum_repo: Annotated[ForumRepository, Depends(get_forum_repository)],
    post_repo: Annotated[PostRepository, Depends(get_post_repository)],
    inbox_repo: Annotated[InboxRepository, Depends(get_inbox_repository)],
    work_coordinator: Annotated[
        MultiRepositoryWorkCoordinator, Depends(get_multirepository_work_coordinator)
    ],
    creation_time: Annotated[datetime, Depends(partial(datetime.now, UTC))],
) -> JSONResponse:
    forum_cache_key: Final[str] = derive_cache_key(
        ForumResult.resource_name, post_model.forum_id
    )
    forum: ForumResult | None = await cache_manager.distributed_get_or_load(
        forum_cache_key, partial(forum_repo.get_forum, post_model.forum_id), ForumResult
    )
    if not forum:
        raise HTTPException(404, "Forum not found")

    async with work_coordinator.external_work_context(post_repo, inbox_repo):
        post_id: int = await post_repo.create_post(
            author_id=access_token["sid"],
            forum_id=forum.id_,
            title=post_model.title,
            body=post_model.body,
            time_posted=creation_time,
        )
        counter_updates: tuple[DatabaseCounterUpdate, ...] = (
            prepare_entity_existence_update(
                post_id, access_token["sid"], EventName.POST_CREATE
            )
        )
        post_event: Event = Event(
            name=EventName.POST_CREATE,
            payload=GenericPostAssosciaation(
                user_id=access_token["sid"], post_id=post_id
            ),
        )
        await inbox_repo.insert_event(post_event, *counter_updates)
    return JSONResponse({"message": "post created"}, 202)


@POSTS.get("/{post_id}")
async def get_post(
    post_id: int,
    cache_manager: Annotated[CacheManager, Depends(get_cache_manager)],
    post_repo: Annotated[PostRepository, Depends(get_post_repository)],
    link_builder: Annotated[
        HypermediaLinkBuilder, Depends(get_hypermedia_link_builder)
    ],
) -> EnrichedJSONResponse:
    post: PostResult | None = await cache_manager.distributed_get_or_load(
        derive_cache_key(PostResult.resource_name, post_id),
        partial(post_repo.get_post, post_id),
        PostResult,
    )

    if not post:
        raise HTTPException(404, f"No post with id {post_id} found")

    return EnrichedJSONResponse(
        json_repr(post), hypermedia_data=post_hypermedia(link_builder, post)
    )


@POSTS.patch("/{post_id}")
async def edit_post(
    post_id: int,
    access_token: Annotated[StandardAccessTokenClaims, Depends(validate_access_token)],
    post_model: PostAmendmentModel,
    app_config: Annotated[AppConfig, Depends(get_app_config)],
    cache_manager: Annotated[CacheManager, Depends(get_cache_manager)],
    post_repo: Annotated[PostRepository, Depends(get_post_repository)],
    link_builder: Annotated[
        HypermediaLinkBuilder, Depends(get_hypermedia_link_builder)
    ],
) -> EnrichedJSONResponse:
    cache_key: Final[str] = derive_cache_key(PostResult.resource_name, post_id)
    post: PostResult | None = await cache_manager.distributed_get_or_load(
        cache_key, partial(post_repo.get_post, post_id), PostResult
    )

    if not post:
        raise HTTPException(404, f"No post with id {post_id} found")

    if post.author_id != access_token["sid"]:
        raise HTTPException(403, "Only owner can edit post details")

    if error_dict := validate_duplicate_amendment_contents(post_model, post):
        e: EnrichedHTTPException = EnrichedHTTPException(
            409,
            "Invalid amendment data provided",
            hypermedia=single_link_hypermedia(
                link_builder,
                "get_post",
                "current",
                HTTPMethod.GET,
                post_id=post_id,
            ),
        )
        setattr(e, "kwargs", error_dict)
        raise e

    await post_repo.update_post(
        post_id, post_model.title, post_model.body, bool(post_model.closed)
    )
    post.body_text = post_model.body or post.body_text
    post.title = post_model.title or post.title
    if post_model.closed is not None:
        post.closed = post_model.closed

    # Enforce write-through
    await cache_manager.hset_with_ttl(
        cache_key, cache_repr(post), app_config.CACHE.TTL_STRONG
    )

    return EnrichedJSONResponse(
        {"message": "Post edited.", "post": json_repr(post)},
        hypermedia_data=post_hypermedia(link_builder, post),
    )


@POSTS.delete("/{post_id}")
async def delete_post(
    post_id: int,
    access_token: Annotated[StandardAccessTokenClaims, Depends(validate_access_token)],
    cache_manager: Annotated[CacheManager, Depends(get_cache_manager)],
    post_repo: Annotated[PostRepository, Depends(get_post_repository)],
    forum_repo: Annotated[ForumRepository, Depends(get_forum_repository)],
    inbox_repo: Annotated[InboxRepository, Depends(get_inbox_repository)],
    work_coordinator: Annotated[
        MultiRepositoryWorkCoordinator, Depends(get_multirepository_work_coordinator)
    ],
    deletion_time: Annotated[datetime, Depends(partial(datetime.now, UTC))],
) -> JSONResponse:
    post: PostResult | None = await cache_manager.distributed_get_or_load(
        derive_cache_key(PostResult.resource_name, post_id),
        partial(post_repo.get_post, post_id),
        PostResult,
    )
    if not post:
        raise HTTPException(404, f"No post with id {post_id} found")

    if access_token["sid"] != post.author_id:
        forum_admin: (
            ForumAdminResult | None
        ) = await cache_manager.distributed_get_or_load(
            derive_cache_key(
                ForumAdminResult.resource_name,
                NAME_SEPERATOR.join((str(post.forum_id), str(access_token["sid"]))),
            ),
            partial(forum_repo.get_forum_admin, post.forum_id, access_token["sid"]),
            ForumAdminResult,
        )
        if not forum_admin:
            raise HTTPException(403, "Only author and admins can delete post")
        if not check_permission(forum_admin.role, AdminPermissions.DELETE_POST):
            raise HTTPException(403, "Insufficient permissions to delete post")
    async with work_coordinator.external_work_context(post_repo, inbox_repo):
        counter_updates: tuple[DatabaseCounterUpdate, ...] = (
            prepare_entity_existence_update(
                post_id, post.author_id, EventName.POST_DELETE
            )
        )
        downstream_deletions: tuple[DownstreamDeletion, ...] = (
            prepare_downstream_deletion_events(EventName.POST_DELETE, post_id)
        )
        subscription_event: Event = Event(
            name=EventName.POST_DELETE, payload=PostDeletion(post_id=post_id)
        )
        try:
            await post_repo.soft_delete_post(post_id, deletion_time)
        except ResourceDeletedError as e:
            raise HTTPException(410, str(e)) from e
        await inbox_repo.insert_event(
            subscription_event, *counter_updates, *downstream_deletions
        )

    return JSONResponse(
        {"message": "Post deleted", "deletion_time": deletion_time}, 202
    )


@POSTS.post("/{post_id}/votes")
async def vote_post(
    post_id: int,
    access_token: Annotated[StandardAccessTokenClaims, Depends(validate_access_token)],
    vote_model: VoteModel,
    cache_manager: Annotated[CacheManager, Depends(get_cache_manager)],
    post_repo: Annotated[PostRepository, Depends(get_post_repository)],
    inbox_repo: Annotated[InboxRepository, Depends(get_inbox_repository)],
    work_coordinator: Annotated[
        MultiRepositoryWorkCoordinator, Depends(get_multirepository_work_coordinator)
    ],
    link_builder: Annotated[
        HypermediaLinkBuilder, Depends(get_hypermedia_link_builder)
    ],
) -> JSONResponse:
    post_cache_key: Final[str] = derive_cache_key(PostResult.resource_name, post_id)
    post: PostResult | None = await cache_manager.distributed_get_or_load(
        post_cache_key, partial(post_repo.get_post, post_id), PostResult
    )
    if not post:
        raise HTTPException(404, f"No post with id {post_id} found")

    delta: int = 1 if vote_model.vote == 1 else -1
    existing_vote: bool | None = await post_repo.get_vote(post_id, access_token["sid"])
    if existing_vote is not None:
        if existing_vote == vote_model.vote:
            raise EnrichedHTTPException(
                409,
                f"Post already {'upvoted' if vote_model.vote == 1 else 'downvoted'}",
                hypermedia=single_link_hypermedia(
                    link_builder,
                    "unvote_post",
                    "remove-vote",
                    HTTPMethod.DELETE,
                    post_id=post_id,
                ),
            )
        # Transitioning from upvote to downvote, or vice-versa
        delta *= 2

    async with work_coordinator.external_work_context(post_repo, inbox_repo):
        counter_updates: tuple[DatabaseCounterUpdate, ...] = (
            prepare_vote_counter_update(
                post_id, post.author_id, delta, EventName.POST_VOTE
            )
        )
        payload: PostVoteAssosciation = PostVoteAssosciation(
            user_id=access_token["sid"],
            post_id=post_id,
            vote=vote_model.vote,
        )
        vote_event: Event = Event(name=EventName.POST_VOTE, payload=payload)

        try:
            await post_repo.vote_post(post_id, access_token["sid"], vote_model.vote)
        except UniquenessViolationError as e:
            raise HTTPException(
                409,
                f"Post already {'upvoted' if vote_model.vote == 1 else 'downvoted'}",
            ) from e
        await inbox_repo.insert_event(vote_event, *counter_updates)

    return JSONResponse({"message": "Voted"}, 202)


@POSTS.delete("/{post_id}/votes")
async def unvote_post(
    post_id: int,
    access_token: Annotated[StandardAccessTokenClaims, Depends(validate_access_token)],
    cache_manager: Annotated[CacheManager, Depends(get_cache_manager)],
    post_repo: Annotated[PostRepository, Depends(get_post_repository)],
    inbox_repo: Annotated[InboxRepository, Depends(get_inbox_repository)],
    work_coordinator: Annotated[
        MultiRepositoryWorkCoordinator, Depends(get_multirepository_work_coordinator)
    ],
    link_builder: Annotated[
        HypermediaLinkBuilder, Depends(get_hypermedia_link_builder)
    ],
) -> JSONResponse:
    post_cache_key: Final[str] = derive_cache_key(PostResult.resource_name, post_id)
    post: PostResult | None = await cache_manager.distributed_get_or_load(
        post_cache_key, partial(post_repo.get_post, post_id), PostResult
    )
    if not post:
        raise HTTPException(404, f"No post with id {post_id} found")

    existing_vote: bool | None = await post_repo.get_vote(post_id, access_token["sid"])
    if existing_vote is None:
        raise EnrichedHTTPException(
            409,
            "No vote casted on post",
            hypermedia=single_link_hypermedia(
                link_builder,
                "vote_post",
                "vote",
                HTTPMethod.POST,
                post_id=post_id,
            ),
        )

    delta = -1 if existing_vote else 1
    async with work_coordinator.external_work_context(post_repo, inbox_repo):
        counter_updates: tuple[DatabaseCounterUpdate, ...] = (
            prepare_vote_counter_update(
                post_id, post.author_id, delta, EventName.POST_UNVOTE
            )
        )
        payload: PostVoteAssosciation = PostVoteAssosciation(
            user_id=access_token["sid"], post_id=post_id, vote=existing_vote
        )
        unvote_event: Event = Event(
            name=EventName.POST_UNVOTE,
            payload=payload,
        )
        try:
            await post_repo.unvote_post(post_id, access_token["sid"])
        except ResourceDeletedError as e:
            raise HTTPException(410, str(e)) from e
        await inbox_repo.insert_event(unvote_event, *counter_updates)

    return JSONResponse({"message": "Unvoted"}, 202)


@POSTS.post("/{post_id}/saves")
async def save_post(
    post_id: int,
    access_token: Annotated[StandardAccessTokenClaims, Depends(validate_access_token)],
    cache_manager: Annotated[CacheManager, Depends(get_cache_manager)],
    post_repo: Annotated[PostRepository, Depends(get_post_repository)],
    inbox_repo: Annotated[InboxRepository, Depends(get_inbox_repository)],
    work_coordinator: Annotated[
        MultiRepositoryWorkCoordinator, Depends(get_multirepository_work_coordinator)
    ],
    link_builder: Annotated[
        HypermediaLinkBuilder, Depends(get_hypermedia_link_builder)
    ],
) -> JSONResponse:
    post_cache_key: Final[str] = derive_cache_key(PostResult.resource_name, post_id)
    post: PostResult | None = await cache_manager.distributed_get_or_load(
        post_cache_key, partial(post_repo.get_post, post_id), PostResult
    )
    if not post:
        raise HTTPException(404, f"No post with id {post_id} found")

    if await post_repo.check_saved(post_id, access_token["sid"]):
        raise EnrichedHTTPException(
            409,
            "Post already saved",
            hypermedia=single_link_hypermedia(
                link_builder,
                "unsave_post",
                "unsave",
                HTTPMethod.DELETE,
                post_id=post_id,
            ),
        )

    async with work_coordinator.external_work_context(post_repo, inbox_repo):
        counter_updates: tuple[DatabaseCounterUpdate, ...] = (
            prepare_post_save_counter_update(
                post_id, access_token["sid"], EventName.POST_SAVE
            )
        )
        payload: GenericPostAssosciaation = GenericPostAssosciaation(
            user_id=access_token["sid"], post_id=post_id
        )
        save_event: Event = Event(name=EventName.POST_SAVE, payload=payload)
        try:
            await post_repo.save_post(post_id, access_token["sid"])
        except UniquenessViolationError as e:
            raise HTTPException(409, "Post already saved") from e
        await inbox_repo.insert_event(save_event, *counter_updates)
    return JSONResponse({"message": "post saved"}, 202)


@POSTS.delete("/{post_id}/saves")
async def unsave_post(
    post_id: int,
    access_token: Annotated[StandardAccessTokenClaims, Depends(validate_access_token)],
    cache_manager: Annotated[CacheManager, Depends(get_cache_manager)],
    post_repo: Annotated[PostRepository, Depends(get_post_repository)],
    inbox_repo: Annotated[InboxRepository, Depends(get_inbox_repository)],
    work_coordinator: Annotated[
        MultiRepositoryWorkCoordinator, Depends(get_multirepository_work_coordinator)
    ],
    link_builder: Annotated[
        HypermediaLinkBuilder, Depends(get_hypermedia_link_builder)
    ],
) -> JSONResponse:
    post_cache_key: Final[str] = derive_cache_key(PostResult.resource_name, post_id)
    post: PostResult | None = await cache_manager.distributed_get_or_load(
        post_cache_key, partial(post_repo.get_post, post_id), PostResult
    )
    if not post:
        raise HTTPException(404, f"No post with id {post_id} found")

    if not await post_repo.check_saved(post_id, access_token["sid"]):
        raise EnrichedHTTPException(
            409,
            "Post not saved",
            hypermedia=single_link_hypermedia(
                link_builder,
                "save_post",
                "save",
                HTTPMethod.POST,
                post_id=post_id,
            ),
        )

    async with work_coordinator.external_work_context(post_repo, inbox_repo):
        counter_updates: tuple[DatabaseCounterUpdate, ...] = (
            prepare_post_save_counter_update(
                post_id, access_token["sid"], EventName.POST_UNSAVE
            )
        )

        payload: GenericPostAssosciaation = GenericPostAssosciaation(
            user_id=access_token["sid"], post_id=post_id
        )
        unsave_event: Event = Event(name=EventName.POST_UNSAVE, payload=payload)
        try:
            await post_repo.unsave_post(post_id, access_token["sid"])
        except ResourceDeletedError as e:
            raise HTTPException(410, str(e)) from e
        await inbox_repo.insert_event(unsave_event, *counter_updates)
    return JSONResponse({"message": "post unsaved"}, 202)


@POSTS.post("/{post_id}/reports")
async def report_post(
    post_id: int,
    access_token: Annotated[StandardAccessTokenClaims, Depends(validate_access_token)],
    report_model: ReportModel,
    cache_manager: Annotated[CacheManager, Depends(get_cache_manager)],
    post_repo: Annotated[PostRepository, Depends(get_post_repository)],
    inbox_repo: Annotated[InboxRepository, Depends(get_inbox_repository)],
    work_coordinator: Annotated[
        MultiRepositoryWorkCoordinator, Depends(get_multirepository_work_coordinator)
    ],
    report_time: Annotated[datetime, Depends(partial(datetime.now, UTC))],
) -> JSONResponse:
    post_cache_key: Final[str] = derive_cache_key(PostResult.resource_name, post_id)

    post: PostResult | None = await cache_manager.distributed_get_or_load(
        post_cache_key, partial(post_repo.get_post, post_id), PostResult
    )
    if not post:
        raise HTTPException(404, f"No post with id {post_id} found")

    if await post_repo.check_reported(post_id, access_token["sid"], report_model.tag):
        raise HTTPException(
            409, f"Post already reported for reason: {report_model.tag}"
        )
    async with work_coordinator.external_work_context(post_repo, inbox_repo):
        counter_updates: tuple[DatabaseCounterUpdate, ...] = (
            prepare_entity_report_update(post_id, EventName.POST_REPORT)
        )
        payload: PostReportAssosciation = PostReportAssosciation(
            post_id=post_id,
            user_id=access_token["sid"],
            report_tag=report_model.tag,
            report_description=report_model.description,
            report_time=report_time,
        )
        report_event: Event = Event(name=EventName.POST_UNSAVE, payload=payload)

        try:
            await post_repo.report_post(
                post_id,
                access_token["sid"],
                report_model.tag,
                report_model.description,
                report_time,
            )
        except UniquenessViolationError as e:
            raise HTTPException(
                409, f"Post already reported for: {report_model.tag}"
            ) from e
        await inbox_repo.insert_event(report_event, *counter_updates)

    return JSONResponse({"message": "post reported"}, 202)


@POSTS.get("/{post_id}/comments")
async def get_post_comments(
    post_id: int,
    cursor: Annotated[int, Depends(cursor_preprocessor)],
    app_config: Annotated[AppConfig, Depends(get_app_config)],
    cache_manager: Annotated[CacheManager, Depends(get_cache_manager)],
    post_repo: Annotated[PostRepository, Depends(get_post_repository)],
    comment_repo: Annotated[CommentRepository, Depends(get_comment_repository)],
    link_builder: Annotated[
        HypermediaLinkBuilder, Depends(get_hypermedia_link_builder)
    ],
) -> EnrichedJSONResponse:
    post_cache_key: Final[str] = derive_cache_key(PostResult.resource_name, post_id)
    post: PostResult | None = await cache_manager.distributed_get_or_load(
        post_cache_key, partial(post_repo.get_post, post_id), PostResult
    )
    if not post:
        raise HTTPException(404, f"No post with id {post_id} found")

    pagination_cache_key: str = await cache_manager.derive_pagination_key(
        CommentResult.resource_name,
        cursor,
    )

    comments, next_cursor = await cache_manager.distributed_pagination_get_or_load(
        pagination_cache_key,
        partial(
            comment_repo.get_post_comments,
            post_id,
            app_config.BUSINESS.PAGINATION_SIZE,
            cursor,
        ),
        CommentResult,
    )

    if next_cursor == CacheManager.CURSOR_UNDERIVABLE_SENTINEL:
        next_cursor = to_base64url(
            comments[-1].id_, app_config.BUSINESS.PAGINATION_CURSOR_LENGTH
        )

    return EnrichedJSONResponse(
        {"comments": [json_repr(i) for i in comments], "cursor": next_cursor},
        hypermedia_data=paginated_collection_hypermedia(
            link_builder,
            "get_post_comments",
            path_parameters={"post_id": post_id},
            next_cursor=next_cursor,
            related_links=(link_builder.link("get_post", "post", post_id=post_id),),
        ),
    )
