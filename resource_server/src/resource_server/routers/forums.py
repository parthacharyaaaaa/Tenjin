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
    derive_cache_key,
)
from resource_auxillary.datastructures.payloads.assosciation import (
    ForumSubscriptionAssosciation,
)
from resource_auxillary.datastructures.payloads.standalone import ForumDeletion
from resource_auxillary.events import (
    DatabaseCounterUpdate,
    DownstreamDeletion,
    Event,
)
from resource_auxillary.strings import (
    NAME_SEPERATOR,
    EventName,
)

from resource_server.config.app_config import AppConfig
from resource_server.datastructures.exceptions import (
    ResourceDeletedError,
    UniquenessViolationError,
)
from resource_server.datastructures.requests import SortOption, TimeFrameOption
from resource_server.depedencies.local import (
    get_anime_repository,
    get_app_config,
    get_cache_manager,
    get_forum_repository,
    get_hypermedia_link_builder,
    get_inbox_repository,
    get_multirepository_work_coordinator,
    get_post_repository,
    get_user_repository,
)
from resource_server.depedencies.request import (
    cursor_preprocessor,
    preprocess_sort_option,
    preprocess_timeframe,
    validate_access_token,
)
from resource_server.models.admin_permissions import AdminPermissions, check_permission
from resource_server.models.database import Anime, Forum, ForumAdmin, Post
from resource_server.models.database_enums import AdminRoles
from resource_server.models.events.counters import (
    prepare_forum_subscription_counter_update,
)
from resource_server.models.events.downstream_deletion import (
    prepare_downstream_deletion_events,
)
from resource_server.models.requests import (
    AdminAddModel,
    ForumCreationModel,
    ForumUpdationModel,
    GenericAdminModel,
)
from resource_server.repositories.anime import AnimeRepository, AnimeResult
from resource_server.repositories.forum import (
    ForumAdminResult,
    ForumRepository,
    ForumResult,
)
from resource_server.repositories.inbox import InboxRepository
from resource_server.repositories.posts import PostRepository, PostResult
from resource_server.repositories.user import UserRepository, UserResult
from resource_server.subsystems.cache_manager import CacheManager
from resource_server.utils.hypermedia import (
    forum_hypermedia,
    paginated_collection_hypermedia,
    single_link_hypermedia,
)
from resource_server.utils.typing import StandardAccessTokenClaims

FORUMS: Final[APIRouter] = APIRouter()


@FORUMS.get("/{forum_id}")
async def get_forum(
    forum_id: int,
    cache_manager: Annotated[CacheManager, Depends(get_cache_manager)],
    forum_repo: Annotated[ForumRepository, Depends(get_forum_repository)],
    link_builder: Annotated[
        HypermediaLinkBuilder, Depends(get_hypermedia_link_builder)
    ],
) -> EnrichedJSONResponse:
    forum: ForumResult | None = await cache_manager.distributed_get_or_load(
        derive_cache_key(Forum.__tablename__, forum_id),
        partial(forum_repo.get_forum, forum_id),
        ForumResult,
    )

    if not forum:
        raise HTTPException(404, f"No forum with id {forum_id} found")

    return EnrichedJSONResponse(
        {"forum": json_repr(forum)},
        hypermedia_data=forum_hypermedia(link_builder, forum),
    )


@FORUMS.get("/{forum_id}/posts")
async def get_forum_posts(
    forum_id: int,
    cursor: Annotated[int, Depends(cursor_preprocessor)],
    sort_option: Annotated[SortOption, Depends(preprocess_sort_option)],
    timeframe_tuple: Annotated[
        tuple[TimeFrameOption, datetime], Depends(preprocess_timeframe)
    ],
    app_config: Annotated[AppConfig, Depends(get_app_config)],
    cache_manager: Annotated[CacheManager, Depends(get_cache_manager)],
    forum_repo: Annotated[ForumRepository, Depends(get_forum_repository)],
    post_repo: Annotated[PostRepository, Depends(get_post_repository)],
    link_builder: Annotated[
        HypermediaLinkBuilder, Depends(get_hypermedia_link_builder)
    ],
) -> EnrichedJSONResponse:
    forum: ForumResult | None = await cache_manager.distributed_get_or_load(
        derive_cache_key(Forum.__tablename__, forum_id),
        partial(forum_repo.get_forum, forum_id),
        ForumResult,
    )

    if not forum:
        raise HTTPException(404, f"No forum with {forum_id} found")

    posts, next_cursor = await cache_manager.distributed_pagination_get_or_load(
        await cache_manager.derive_pagination_key(
            Post.__tablename__,
            cursor,
            Forum.__tablename__,
            str(forum_id),
            str(sort_option),
            str(timeframe_tuple[0]),
        ),
        partial(
            post_repo.get_forum_posts,
            forum_id,
            app_config.BUSINESS.PAGINATION_SIZE,
            cursor,
            sort_option,
            timeframe_tuple[1],
        ),
        PostResult,
    )

    if next_cursor == CacheManager.CURSOR_UNDERIVABLE_SENTINEL:
        next_cursor = to_base64url(
            posts[-1].id_, app_config.BUSINESS.PAGINATION_CURSOR_LENGTH
        )

    return EnrichedJSONResponse(
        {"posts": [json_repr(p) for p in posts], "cursor": next_cursor},
        hypermedia_data=paginated_collection_hypermedia(
            link_builder,
            "get_forum_posts",
            path_parameters={"forum_id": forum_id},
            query={
                "sort": sort_option.value,
                "timeframe": timeframe_tuple[0].value,
            },
            next_cursor=next_cursor,
            related_links=(link_builder.link("get_forum", "forum", forum_id=forum_id),),
        ),
    )


@FORUMS.post("/")
async def create_forum(
    access_token: Annotated[StandardAccessTokenClaims, Depends(validate_access_token)],
    forum_model: ForumCreationModel,
    cache_manager: Annotated[CacheManager, Depends(get_cache_manager)],
    anime_repo: Annotated[AnimeRepository, Depends(get_anime_repository)],
    forum_repo: Annotated[ForumRepository, Depends(get_forum_repository)],
    link_builder: Annotated[
        HypermediaLinkBuilder, Depends(get_hypermedia_link_builder)
    ],
) -> EnrichedJSONResponse:
    anime: AnimeResult | None = await cache_manager.distributed_get_or_load(
        derive_cache_key(Anime.__tablename__, forum_model.parent_anime_id),
        partial(anime_repo.get_anime, forum_model.parent_anime_id),
        AnimeResult,
    )

    if not anime:
        raise EnrichedHTTPException(
            404,
            f"No anime with ID {forum_model.parent_anime_id} found",
            hypermedia=single_link_hypermedia(
                link_builder, "get_animes", "collection", HTTPMethod.GET
            ),
        )

    existing_forum: ForumResult | None = await forum_repo.get_forum_by_name(
        forum_model.title
    )
    if existing_forum:
        raise EnrichedHTTPException(
            409,
            f"A forum with this name, for anime with ID {forum_model.parent_anime_id} already exists",
            hypermedia=single_link_hypermedia(
                link_builder,
                "get_forum",
                "existing",
                HTTPMethod.GET,
                forum_id=existing_forum.id_,
            ),
        )

    created_forum: ForumResult = await forum_repo.create_forum(
        forum_model.title,
        forum_model.description,
        forum_model.parent_anime_id,
        access_token["sid"],
    )
    await cache_manager.batch_hset_with_ttl(
        [
            derive_cache_key(Forum.__tablename__, created_forum.id_),
            derive_cache_key(Anime.__tablename__, created_forum.anime),
        ],
        [cache_repr(created_forum), cache_repr(anime)],
        cache_manager.cache_config.TTL_STRONG,
    )

    return EnrichedJSONResponse(
        {"message": "Forum created", "forum": json_repr(created_forum)},
        201,
        hypermedia_data=forum_hypermedia(link_builder, created_forum),
    )


@FORUMS.delete("/{forum_id}")
async def delete_forum(
    access_token: Annotated[StandardAccessTokenClaims, Depends(validate_access_token)],
    forum_id: int,
    cache_manager: Annotated[CacheManager, Depends(get_cache_manager)],
    forum_repo: Annotated[ForumRepository, Depends(get_forum_repository)],
    inbox_repo: Annotated[InboxRepository, Depends(get_inbox_repository)],
    work_coordinator: Annotated[
        MultiRepositoryWorkCoordinator, Depends(get_multirepository_work_coordinator)
    ],
    deletion_time: Annotated[datetime, Depends(partial(datetime.now, UTC))],
) -> JSONResponse:
    forum: ForumResult | None = await cache_manager.distributed_get_or_load(
        derive_cache_key(Forum.__tablename__, forum_id),
        partial(forum_repo.get_forum, forum_id),
        ForumResult,
    )

    if not forum:
        raise HTTPException(404, f"No forum with id {forum_id} found")

    forum_owner = await forum_repo.get_forum_owner(forum_id)

    # Validating request
    if forum_owner.id_ != access_token["sid"]:
        raise HTTPException(
            403, "You do not have the necessary permissions to delete this forum"
        )

    async with work_coordinator.external_work_context(forum_repo, inbox_repo):
        downstream_deletions: tuple[DownstreamDeletion, ...] = (
            prepare_downstream_deletion_events(EventName.FORUM_DELETE, forum_id)
        )
        event: Event = Event(
            name=EventName.FORUM_DELETE, payload=ForumDeletion(forum_id=forum_id)
        )

        try:
            await forum_repo.soft_delete_forum(forum_id, deletion_time=deletion_time)
        except UniquenessViolationError as e:
            raise HTTPException(410, "Forum already deleted") from e
        await inbox_repo.insert_event(event, *downstream_deletions)

    return JSONResponse(
        {
            "message": f"Deleted forum {forum.name_}",
            "deletion_time": deletion_time.isoformat(),
            "forum": json_repr(forum),
        },
        202,
    )


@FORUMS.post("/{forum_id}/admins")
async def add_admin(
    forum_id: int,
    access_token: Annotated[StandardAccessTokenClaims, Depends(validate_access_token)],
    admin_model: AdminAddModel,
    cache_manager: Annotated[CacheManager, Depends(get_cache_manager)],
    forum_repo: Annotated[ForumRepository, Depends(get_forum_repository)],
    user_repo: Annotated[UserRepository, Depends(get_user_repository)],
    time_added: Annotated[datetime, Depends(partial(datetime.now, UTC))],
) -> JSONResponse:
    forum: ForumResult | None = await cache_manager.distributed_get_or_load(
        derive_cache_key(Forum.__tablename__, forum_id),
        partial(forum_repo.get_forum, forum_id),
        ForumResult,
    )
    if not forum:
        raise HTTPException(404, f"No forum with id {forum_id} found")

    forum_admin: ForumAdminResult | None = await cache_manager.distributed_get_or_load(
        derive_cache_key(
            ForumAdmin.__tablename__,
            NAME_SEPERATOR.join((str(forum_id), str(access_token["sid"]))),
        ),
        partial(forum_repo.get_forum_admin, forum_id, access_token["sid"]),
        ForumAdminResult,
    )
    if not forum_admin:
        raise HTTPException(403, f"You are not an admin for forum: {forum.name_}")

    match admin_model.role:
        case AdminRoles.ADMIN:
            permission = AdminPermissions.ADD_ADMIN
        case AdminRoles.SUPER:
            permission = AdminPermissions.ADD_SUPER

    if not check_permission(forum_admin.role, permission):
        raise HTTPException(
            403, f"Insufficient permissions to add an admin of role {admin_model.role}"
        )

    existing_admin: (
        ForumAdminResult | None
    ) = await cache_manager.distributed_get_or_load(
        derive_cache_key(
            ForumAdmin.__tablename__,
            NAME_SEPERATOR.join((str(forum_id), str(admin_model.user_id))),
        ),
        partial(forum_repo.get_forum_admin, forum_id, admin_model.user_id),
        ForumAdminResult,
    )
    if existing_admin:
        raise HTTPException(
            409, f"User is already an admin (role: {existing_admin.role.value})"
        )

    if not existing_admin:
        user: UserResult | None = await cache_manager.distributed_get_or_load(
            derive_cache_key(Forum.__tablename__, forum_id),
            partial(user_repo.get_user, admin_model.user_id),
            UserResult,
        )
        if not user:
            raise HTTPException(404, f"No user with id {admin_model.user_id} found")

    await forum_repo.add_forum_admin(forum_id, admin_model.user_id, admin_model.role)
    return JSONResponse(
        {
            "message": "Admin added",
            "role": admin_model.role,
            "time_added": time_added.isoformat(),
        },
        201,
    )


@FORUMS.delete("/{forum_id}/admins")
async def remove_admin(
    forum_id: int,
    access_token: Annotated[StandardAccessTokenClaims, Depends(validate_access_token)],
    admin_model: GenericAdminModel,
    cache_manager: Annotated[CacheManager, Depends(get_cache_manager)],
    forum_repo: Annotated[ForumRepository, Depends(get_forum_repository)],
    time_removed: Annotated[datetime, Depends(partial(datetime.now, UTC))],
) -> JSONResponse:
    forum: ForumResult | None = await cache_manager.distributed_get_or_load(
        derive_cache_key(Forum.__tablename__, forum_id),
        partial(forum_repo.get_forum, forum_id),
        ForumResult,
    )
    if not forum:
        raise HTTPException(404, f"No forum with id {forum_id} found")

    forum_admin: ForumAdminResult | None = await cache_manager.distributed_get_or_load(
        derive_cache_key(
            ForumAdmin.__tablename__,
            NAME_SEPERATOR.join((str(forum_id), str(access_token["sid"]))),
        ),
        partial(forum_repo.get_forum_admin, forum_id, access_token["sid"]),
        ForumAdminResult,
    )
    if not forum_admin:
        raise HTTPException(403, f"You are not an admin for forum: {forum.name_}")

    existing_admin: (
        ForumAdminResult | None
    ) = await cache_manager.distributed_get_or_load(
        derive_cache_key(
            ForumAdmin.__tablename__,
            NAME_SEPERATOR.join((str(forum_id), str(admin_model.user_id))),
        ),
        partial(forum_repo.get_forum_admin, forum_id, admin_model.user_id),
        ForumAdminResult,
    )
    if not existing_admin:
        raise HTTPException(404, "Admin does not exist")

    if existing_admin.role == AdminRoles.OWNER:
        raise HTTPException(403, "Cannot change forum ownership")

    if existing_admin.role == AdminRoles.ADMIN:
        permission = AdminPermissions.REMOVE_ADMIN
    else:
        permission = AdminPermissions.REMOVE_SUPER

    if not check_permission(forum_admin.role, permission):
        raise HTTPException(
            403,
            f"Insufficient permissions to remove an admin with role {existing_admin.role}",
        )

    await forum_repo.remove_forum_admin(forum_id, existing_admin.user_id)
    return JSONResponse(
        {
            "message": "Admin removed",
            "role": existing_admin.role,
            "time_removed": time_removed.isoformat(),
        }
    )


@FORUMS.patch("/{forum_id}/admins")
async def edit_admin_permissions(
    forum_id: int,
    access_token: Annotated[StandardAccessTokenClaims, Depends(validate_access_token)],
    admin_model: AdminAddModel,
    cache_manager: Annotated[CacheManager, Depends(get_cache_manager)],
    forum_repo: Annotated[ForumRepository, Depends(get_forum_repository)],
) -> JSONResponse:
    forum: ForumResult | None = await cache_manager.distributed_get_or_load(
        derive_cache_key(Forum.__tablename__, forum_id),
        partial(forum_repo.get_forum, forum_id),
        ForumResult,
    )
    if not forum:
        raise HTTPException(404, f"No forum with id {forum_id} found")

    forum_admin: ForumAdminResult | None = await cache_manager.distributed_get_or_load(
        derive_cache_key(
            ForumAdmin.__tablename__,
            NAME_SEPERATOR.join((str(forum_id), str(access_token["sid"]))),
        ),
        partial(forum_repo.get_forum_admin, forum_id, access_token["sid"]),
        ForumAdminResult,
    )
    if not forum_admin:
        raise HTTPException(403, f"You are not an admin for forum: {forum.name_}")

    existing_admin: (
        ForumAdminResult | None
    ) = await cache_manager.distributed_get_or_load(
        derive_cache_key(
            ForumAdmin.__tablename__,
            NAME_SEPERATOR.join((str(forum_id), str(admin_model.user_id))),
        ),
        partial(forum_repo.get_forum_admin, forum_id, admin_model.user_id),
        ForumAdminResult,
    )
    if not existing_admin:
        raise HTTPException(404, "Admin does not exist")
    if existing_admin.role == AdminRoles.OWNER:
        raise HTTPException(403, "Owner permissions cannot be changed")

    if admin_model.role == existing_admin.role:
        raise HTTPException(409, "Previous and new roles identical")
    if existing_admin.role == forum_admin.role:
        raise HTTPException(403, "Cannot change roles of peer admins")

    # Very brittle logic, but I can't see adding more admin roles anytime soon
    if admin_model.role == AdminRoles.ADMIN:
        permission = AdminPermissions.DEMOTE_TO_ADMIN
    else:
        permission = AdminPermissions.PROMOTE_TO_SUPER

    if not check_permission(forum_admin.role, permission):
        raise HTTPException(
            403, "Insufficient permissions to change role in this manner"
        )

    await forum_repo.update_admin_role(forum_id, admin_model.user_id, admin_model.role)
    return JSONResponse(
        {
            "message": "Updated role",
            "previous_role": existing_admin.role,
            "new_role": admin_model.role,
        }
    )


@FORUMS.get("/{forum_id}/admins")
async def get_forum_admins(
    forum_id: int,
    app_config: Annotated[AppConfig, Depends(get_app_config)],
    cache_manager: Annotated[CacheManager, Depends(get_cache_manager)],
    forum_repo: Annotated[ForumRepository, Depends(get_forum_repository)],
    link_builder: Annotated[
        HypermediaLinkBuilder, Depends(get_hypermedia_link_builder)
    ],
    subscription_time: Annotated[datetime, Depends(partial(datetime.now, UTC))],
) -> EnrichedJSONResponse:
    pagination_cache_key: str = await cache_manager.derive_pagination_key(
        NAME_SEPERATOR.join((ForumAdmin.__tablename__, str(forum_id)))
    )

    admin_users, next_cursor = await cache_manager.distributed_pagination_get_or_load(
        pagination_cache_key,
        partial(forum_repo.get_forum_admin_users, forum_id),
        ForumAdminResult,
        fetch_dtype="string",
    )

    if next_cursor == CacheManager.CURSOR_UNDERIVABLE_SENTINEL:
        next_cursor = to_base64url(
            admin_users[-1].user_id, app_config.BUSINESS.PAGINATION_CURSOR_LENGTH
        )

    return EnrichedJSONResponse(
        {"admins": [json_repr(i) for i in admin_users], "cursor": next_cursor},
        hypermedia_data=paginated_collection_hypermedia(
            link_builder,
            "get_forum_admins",
            path_parameters={"forum_id": forum_id},
            include_first=False,
            related_links=(link_builder.link("get_forum", "up", forum_id=forum_id),),
        ),
    )


@FORUMS.post("/{forum_id}/subscriptions")
async def subscribe_forum(
    forum_id: int,
    access_token: Annotated[StandardAccessTokenClaims, Depends(validate_access_token)],
    cache_manager: Annotated[CacheManager, Depends(get_cache_manager)],
    forum_repo: Annotated[ForumRepository, Depends(get_forum_repository)],
    inbox_repo: Annotated[InboxRepository, Depends(get_inbox_repository)],
    work_coordinator: Annotated[
        MultiRepositoryWorkCoordinator, Depends(get_multirepository_work_coordinator)
    ],
    link_builder: Annotated[
        HypermediaLinkBuilder, Depends(get_hypermedia_link_builder)
    ],
    time_subscribed: Annotated[datetime, Depends(partial(datetime.now, UTC))],
) -> JSONResponse:
    cache_key: Final[str] = derive_cache_key(Forum.__tablename__, forum_id)
    forum: ForumResult | None = await cache_manager.distributed_get_or_load(
        cache_key,
        partial(forum_repo.get_forum, forum_id),
        ForumResult,
    )

    if not forum:
        raise HTTPException(404, f"No forum with ID {forum_id} exists")

    conflict_message: str = f"Already subscribed to forum: {forum.name_}"
    subscribed: bool = await forum_repo.check_subscription(
        forum_id=forum_id, user_id=access_token["sid"]
    )
    if subscribed:
        raise EnrichedHTTPException(
            409,
            conflict_message,
            hypermedia=single_link_hypermedia(
                link_builder,
                "unsubscribe_forum",
                "unsubscribe",
                HTTPMethod.DELETE,
                forum_id=forum_id,
            ),
        )

    forum_owner: UserResult | None = await cache_manager.distributed_get_or_load(
        derive_cache_key(
            NAME_SEPERATOR.join((ForumResult.resource_name, "owner")), forum_id
        ),
        partial(forum_repo.get_forum_owner, forum_id),
        UserResult,
    )

    # NOTE: This should never happen
    if not forum_owner:
        raise HTTPException(500, "Failed to perform subscription")

    async with work_coordinator.external_work_context(forum_repo, inbox_repo):
        counter_updates: tuple[DatabaseCounterUpdate, ...] = (
            prepare_forum_subscription_counter_update(
                forum_id, forum_owner.id_, EventName.FORUM_SUB
            )
        )
        payload: ForumSubscriptionAssosciation = ForumSubscriptionAssosciation(
            user_id=access_token["sid"],
            forum_id=forum_id,
            time_subscribed=time_subscribed,
        )
        subscription_event: Event = Event(
            name=EventName.FORUM_SUB,
            payload=payload,
        )
        try:
            await forum_repo.subscribe_to_forum(
                forum_id, access_token["sid"], time_subscribed
            )
        except UniquenessViolationError as e:
            raise HTTPException(
                409, f"Already subscribed to forum: {forum.name_}"
            ) from e
        await inbox_repo.insert_event(subscription_event, *counter_updates)

    return JSONResponse({"message": f"Subscribed to forum: {forum.name_}"}, 202)


@FORUMS.delete("/{forum_id}/subscriptions")
async def unsubscribe_forum(
    forum_id: int,
    access_token: Annotated[StandardAccessTokenClaims, Depends(validate_access_token)],
    cache_manager: Annotated[CacheManager, Depends(get_cache_manager)],
    forum_repo: Annotated[ForumRepository, Depends(get_forum_repository)],
    inbox_repo: Annotated[InboxRepository, Depends(get_inbox_repository)],
    work_coordinator: Annotated[
        MultiRepositoryWorkCoordinator, Depends(get_multirepository_work_coordinator)
    ],
    link_builder: Annotated[
        HypermediaLinkBuilder, Depends(get_hypermedia_link_builder)
    ],
    time_unsubscribed: Annotated[datetime, Depends(partial(datetime.now, UTC))],
) -> JSONResponse:
    cache_key: Final[str] = derive_cache_key(ForumResult.resource_name, forum_id)
    forum: ForumResult | None = await cache_manager.distributed_get_or_load(
        cache_key,
        partial(forum_repo.get_forum, forum_id),
        ForumResult,
    )

    if not forum:
        raise HTTPException(404, f"No forum with ID {forum_id} exists")

    if not await forum_repo.check_subscription(
        forum_id=forum_id, user_id=access_token["sid"]
    ):
        raise EnrichedHTTPException(
            409,
            f"Not subscribed to forum: {forum.name_}",
            hypermedia=single_link_hypermedia(
                link_builder,
                "subscribe_forum",
                "subscribe",
                HTTPMethod.POST,
                forum_id=forum_id,
            ),
        )

    forum_owner: UserResult | None = await cache_manager.distributed_get_or_load(
        derive_cache_key(
            NAME_SEPERATOR.join((ForumResult.resource_name, "owner")), forum_id
        ),
        partial(forum_repo.get_forum_owner, forum_id),
        UserResult,
    )

    # NOTE: This should never happen
    if not forum_owner:
        raise HTTPException(500, "Failed to perform unsubscription")

    async with work_coordinator.external_work_context(forum_repo, inbox_repo):
        counter_updates: tuple[DatabaseCounterUpdate, ...] = (
            prepare_forum_subscription_counter_update(
                forum_id, forum_owner.id_, EventName.FORUM_UNSUB
            )
        )
        payload: ForumSubscriptionAssosciation = ForumSubscriptionAssosciation(
            user_id=access_token["sid"],
            forum_id=forum_id,
            time_subscribed=time_unsubscribed,
        )
        unsubscription_event: Event = Event(name=EventName.FORUM_UNSUB, payload=payload)

        try:
            await forum_repo.unsubscribe_to_forum(forum_id, access_token["sid"])
        except ResourceDeletedError as e:
            raise HTTPException(409, str(e)) from e
        await inbox_repo.insert_event(unsubscription_event, *counter_updates)

    return JSONResponse({"message": f"Unsubsribed from forum: {forum.name_}"}, 202)


@FORUMS.patch("/{forum_id}")
async def edit_forum(
    forum_id: int,
    access_token: Annotated[StandardAccessTokenClaims, Depends(validate_access_token)],
    forum_model: ForumUpdationModel,
    cache_manager: Annotated[CacheManager, Depends(get_cache_manager)],
    forum_repo: Annotated[ForumRepository, Depends(get_forum_repository)],
    link_builder: Annotated[
        HypermediaLinkBuilder, Depends(get_hypermedia_link_builder)
    ],
) -> EnrichedJSONResponse:
    forum: ForumResult | None = await cache_manager.distributed_get_or_load(
        derive_cache_key(Forum.__tablename__, forum_id),
        partial(forum_repo.get_forum, forum_id),
        ForumResult,
    )

    if not forum:
        raise HTTPException(404, f"No forum with ID {forum_id} exists")

    admin_role: ForumAdminResult | None = await cache_manager.distributed_get_or_load(
        derive_cache_key(
            ForumAdmin.__tablename__,
            NAME_SEPERATOR.join((str(forum_id), str(access_token["sid"]))),
        ),
        partial(forum_repo.get_forum_admin, forum_id, access_token["sid"]),
        ForumAdminResult,
    )

    if not admin_role:
        raise HTTPException(403, "You are not an admin for this forum")
    if admin_role.role == AdminRoles.ADMIN:
        raise HTTPException(403, "You do not have access rights to edit this forum")

    updated_forum: ForumResult = await forum_repo.update_forum(
        forum_id, forum_model.title, forum_model.description, return_forum=True
    )

    return EnrichedJSONResponse(
        {"message": "Forum edited succesfully", "forum": json_repr(updated_forum)},
        hypermedia_data=forum_hypermedia(link_builder, updated_forum),
    )
