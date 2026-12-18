from datetime import UTC, datetime
from functools import partial
from http import HTTPMethod
from typing import Annotated, Final

from auxillary.data_structures.enriched.exceptions import EnrichedHTTPException
from auxillary.data_structures.enriched.response import EnrichedJSONResponse
from auxillary.security.hashing import bcrypt_check_password, bcrypt_hash_password
from auxillary.utils import json_repr, to_base64url
from fastapi import APIRouter, Depends, HTTPException, Path, Request
from fastapi.responses import JSONResponse
from resource_auxillary.cache import (
    derive_cache_key,
)
from resource_auxillary.datastructures.payloads.assosciation import (
    BaseUserAssosciation,
)
from resource_auxillary.datastructures.payloads.standalone import UserCleanup
from resource_auxillary.events import (
    DownstreamDeletion,
    EmailDispatch,
    Event,
)
from resource_auxillary.strings import EventName

from resource_server.config.app_config import AppConfig
from resource_server.config.database_constants import UserConstants
from resource_server.datastructures.exceptions import (
    ResourceDeletedError,
    UniquenessViolationError,
)
from resource_server.datastructures.requests import SortOption
from resource_server.depedencies.annotations import (
    anime_repository_dependency_injection,
    app_config_dependency_injection,
    cache_manager_dependency_injection,
    forum_repository_dependency_injection,
    hypermedia_link_builder_dependency_injection,
    inbox_repository_dependency_injection,
    post_repository_dependency_injection,
    receipt_time_dependency_injection,
    user_repository_dependency_injection,
    work_coordinator_dependency_injection,
)
from resource_server.depedencies.local import (
    get_app_config,
)
from resource_server.depedencies.request import (
    cursor_preprocessor,
    preprocess_sort_option,
)
from resource_server.models.events.downstream_deletion import (
    prepare_downstream_deletion_events,
)
from resource_server.models.events.emails import (
    prepare_user_deletion_event_email,
    prepare_user_password_recovery_event_email,
    prepare_user_registration_event_email,
)
from resource_server.models.requests import (
    GenericUserIdentificationModel,
    UserCreationModel,
    UserLoginModel,
    UserPasswordModel,
)
from resource_server.repositories.anime import AnimeResult
from resource_server.repositories.forum import ForumResult
from resource_server.repositories.posts import PostResult
from resource_server.repositories.user import (
    UserResult,
)
from resource_server.subsystems.cache_manager import CacheManager
from resource_server.utils.helpers import generate_url_token
from resource_server.utils.hypermedia import (
    paginated_collection_hypermedia,
    single_link_hypermedia,
    user_hypermedia,
)

USERS: Final[APIRouter] = APIRouter()


@USERS.post("/")
async def register(
    user_model: UserCreationModel,
    app_config: app_config_dependency_injection,
    cache_manager: cache_manager_dependency_injection,
    user_repo: user_repository_dependency_injection,
    inbox_repo: inbox_repository_dependency_injection,
    work_coordinator: work_coordinator_dependency_injection,
    link_builder: hypermedia_link_builder_dependency_injection,
    request: Request,
    time_joined: receipt_time_dependency_injection,
) -> EnrichedJSONResponse:
    # TODO: Add bloom filter

    existing_users: list[UserResult] = await user_repo.get_user_by_identity(
        user_model.username, user_model.email
    )

    if existing_users:
        if len(existing_users) == 2:
            raise EnrichedHTTPException(
                409,
                f"Username {user_model.username} and email {user_model.email} already taken",
                hypermedia=single_link_hypermedia(
                    link_builder, "login", "login", HTTPMethod.POST
                ),
            )
        if existing_users[0].username == user_model.username:
            raise EnrichedHTTPException(
                409,
                f"Username {user_model.username} already taken",
                hypermedia=single_link_hypermedia(
                    link_builder, "login", "login", HTTPMethod.POST
                ),
            )
        raise EnrichedHTTPException(
            409,
            f"Email {user_model.email} already taken",
            hypermedia=single_link_hypermedia(
                link_builder, "login", "login", HTTPMethod.POST
            ),
        )

    # All checks passed, user creation good to go
    pw_hash = bcrypt_hash_password(user_model.password)

    async with work_coordinator.external_work_context(user_repo, inbox_repo):
        try:
            user: UserResult = await user_repo.add_user(
                user_model.username, user_model.email, pw_hash, time_joined=time_joined
            )
        except UniquenessViolationError as e:
            raise HTTPException(
                409, "A user with this username and/or this email already exists"
            ) from e
        email_updates: tuple[EmailDispatch, ...] = (
            prepare_user_registration_event_email(
                app_config.BUSINESS.EMAIL_ADDRESS,
                user.email,
                user.username,
                str(request.url_for("get_user", username=user.username)),
            )
        )
        registration_event: Final[Event] = Event(
            name=EventName.USER_REGISTRATION,
            payload=BaseUserAssosciation(user_id=user.id_),
        )
        await inbox_repo.insert_event(registration_event, *email_updates)

    # await cache_manager.hset_with_ttl(
    #     derive_cache_key(UserResult.resource_name, user.id_),
    #     json_repr(user),
    #     app_config.CACHE.TTL_WEAK,
    # )

    return EnrichedJSONResponse(
        {"message": "account created", "user": json_repr(user)},
        201,
        hypermedia_data=user_hypermedia(link_builder, user),
        hypermedia_links_key="_links",
    )


@USERS.delete("/{username}")
async def delete_user(
    username: str,
    deletion_model: UserPasswordModel,
    cache_manager: cache_manager_dependency_injection,
    user_repo: user_repository_dependency_injection,
    inbox_repo: inbox_repository_dependency_injection,
    work_coordinator: work_coordinator_dependency_injection,
    link_builder: hypermedia_link_builder_dependency_injection,
    time_deleted: receipt_time_dependency_injection,
    app_config: app_config_dependency_injection,
) -> JSONResponse:
    user_cache_key: Final[str] = derive_cache_key(UserResult.resource_name, username)
    user: UserResult | None = await cache_manager.distributed_get_or_load(
        user_cache_key, partial(user_repo.get_user_by_username, username), UserResult
    )
    if not user:
        raise HTTPException(404, f"User {username} not found")

    password_hash: bytes = await user_repo.get_user_password(user.id_)

    if not bcrypt_check_password(deletion_model.password, password_hash):
        raise EnrichedHTTPException(
            403,
            "Incorrect password",
            hypermedia=single_link_hypermedia(
                link_builder,
                "recover_password",
                "recover-password",
                HTTPMethod.POST,
            ),
        )

    # await cache_manager.set_negative_mapping(user_cache_key)
    async with work_coordinator.external_work_context(user_repo, inbox_repo):
        try:
            await user_repo.delete_user(user.id_, deletion_time=time_deleted)
        except ResourceDeletedError as e:
            raise HTTPException(410, str(e)) from e

        deletion_event: Event = Event(
            name=EventName.USER_CLEANUP,
            payload=UserCleanup(user_id=user.id_, time_deleted=time_deleted),
        )
        downstream_deletion_events: tuple[DownstreamDeletion, ...] = (
            prepare_downstream_deletion_events(EventName.USER_CLEANUP, user.id_)
        )
        email_events: tuple[EmailDispatch, ...] = prepare_user_deletion_event_email(
            app_config.BUSINESS.EMAIL_ADDRESS, user.email, user.username, time_deleted
        )

        await inbox_repo.insert_event(
            deletion_event, *downstream_deletion_events, *email_events
        )

    return JSONResponse(
        {
            "message": "Account marked for deletion",
            "details": {
                "info": "Your contributions will soon be deleted",
            },
        },
        202,
    )


@USERS.post("/recover-password")
async def recover_password(
    user_model: GenericUserIdentificationModel,
    app_config: Annotated[AppConfig, Depends(get_app_config)],
    user_repo: user_repository_dependency_injection,
    inbox_repo: inbox_repository_dependency_injection,
    work_coordinator: work_coordinator_dependency_injection,
    link_builder: hypermedia_link_builder_dependency_injection,
    request_time: receipt_time_dependency_injection,
) -> JSONResponse:
    email_identity: bool = "@" in user_model.identity
    fetch_method = (
        user_repo.get_user_by_email
        if email_identity
        else user_repo.get_user_by_username
    )
    user: UserResult | None = await fetch_method(user_model.identity)
    if not user:
        raise EnrichedHTTPException(
            404,
            f"No user with {'email' if email_identity else 'username'} {user_model.identity} found",
            hypermedia=single_link_hypermedia(
                link_builder, "register", "register", HTTPMethod.POST
            ),
        )

    url_token: Final[str] = generate_url_token()
    async with work_coordinator.external_work_context(user_repo, inbox_repo):
        await user_repo.set_password_recovery_token(
            user.id_,
            url_token,
            datetime.now(UTC) + app_config.BUSINESS.PASSWORD_TOKEN_MAX_AGE,
        )

        email_events: tuple[EmailDispatch, ...] = (
            prepare_user_password_recovery_event_email(
                sender_email=app_config.BUSINESS.EMAIL_ADDRESS,
                user_email=user.email,
                username=user.username,
                request_time=request_time,
                url_token=url_token,
            )
        )
        recovery_event: Final[Event] = Event(
            name=EventName.USER_PASSWORD_RECOVERY,
            payload=BaseUserAssosciation(user_id=user.id_),
        )
        await inbox_repo.insert_event(recovery_event, *email_events)

    return JSONResponse({"message": "An email has been sent to account"}, 202)


@USERS.patch("{user_id}/update-password/{temp_url}")
async def update_password(
    user_id: int,
    temp_url: Annotated[
        str,
        Path(
            max_length=UserConstants.PASSWORD_RECOVERY_TOKEN_LENGTH,
            min_length=UserConstants.PASSWORD_RECOVERY_TOKEN_LENGTH,
        ),
    ],
    password_model: UserLoginModel,
    app_config: Annotated[AppConfig, Depends(get_app_config)],
    cache_manager: cache_manager_dependency_injection,
    user_repo: user_repository_dependency_injection,
    link_builder: hypermedia_link_builder_dependency_injection,
) -> JSONResponse:
    user, (url, expiry) = await user_repo.get_user_password_recovery_token(user_id)
    if not user:
        raise EnrichedHTTPException(
            404,
            "User not found",
            hypermedia=single_link_hypermedia(
                link_builder,
                "recover_password",
                "recover-password",
                HTTPMethod.POST,
            ),
        )
    if not url:
        raise EnrichedHTTPException(
            404,
            "No password recovery token found",
            hypermedia=single_link_hypermedia(
                link_builder,
                "recover_password",
                "recover-password",
                HTTPMethod.POST,
            ),
        )
    if url != temp_url:
        raise EnrichedHTTPException(
            403,
            "Invalid url",
            hypermedia=single_link_hypermedia(
                link_builder,
                "recover_password",
                "recover-password",
                HTTPMethod.POST,
            ),
        )
    if expiry > datetime.now(UTC):  # type: ignore[reportOptionalOperand]
        raise EnrichedHTTPException(
            403,
            "Token expired",
            hypermedia=single_link_hypermedia(
                link_builder,
                "recover_password",
                "recover-password",
                HTTPMethod.POST,
            ),
        )

    pw_hash: Final[bytes] = bcrypt_hash_password(password_model.password)
    await user_repo.update_password(user_id, pw_hash)

    # User most likely to login, optimistic cache update
    await cache_manager.hset_with_ttl(
        derive_cache_key(UserResult.resource_name, user_id),
        json_repr(user),
        app_config.CACHE.TTL_WEAK,
    )
    return JSONResponse({"message": "password reset"})


@USERS.get("/{username}")
async def get_user(
    username: str,
    cache_manager: cache_manager_dependency_injection,
    user_repo: user_repository_dependency_injection,
    link_builder: hypermedia_link_builder_dependency_injection,
) -> EnrichedJSONResponse:
    user_cache_key: Final[str] = derive_cache_key(UserResult.resource_name, username)
    user: UserResult | None = await cache_manager.distributed_get_or_load(
        user_cache_key, partial(user_repo.get_user_by_username, username), UserResult
    )
    if not user:
        raise HTTPException(404, f"User {username} not found")
    return EnrichedJSONResponse(
        {"user": json_repr(user)},
        hypermedia_data=user_hypermedia(link_builder, user),
        hypermedia_links_key="_links",
    )


@USERS.get("/{username}/posts")
async def get_user_posts(
    username: str,
    cursor: Annotated[int, Depends(cursor_preprocessor)],
    sort_option: Annotated[SortOption, Depends(preprocess_sort_option)],
    app_config: Annotated[AppConfig, Depends(get_app_config)],
    cache_manager: cache_manager_dependency_injection,
    user_repo: user_repository_dependency_injection,
    post_repo: post_repository_dependency_injection,
    link_builder: hypermedia_link_builder_dependency_injection,
) -> EnrichedJSONResponse:
    user: UserResult | None = await cache_manager.distributed_get_or_load(
        derive_cache_key(UserResult.resource_name, username),
        partial(user_repo.get_user_by_username, username),
        UserResult,
    )
    if not user:
        raise HTTPException(404, f"User {username} not found")

    pagination_cache_key: Final[str] = await cache_manager.derive_pagination_key(
        PostResult.resource_name, cursor, sort_option.value
    )

    posts, next_cursor = await cache_manager.distributed_pagination_get_or_load(
        pagination_cache_key,
        partial(
            post_repo.get_user_posts,
            user.id_,
            app_config.BUSINESS.PAGINATION_SIZE,
            cursor,
            sort_option,
        ),
        PostResult,
    )

    if next_cursor == CacheManager.CURSOR_UNDERIVABLE_SENTINEL:
        next_cursor = to_base64url(
            posts[-1].id_, app_config.BUSINESS.PAGINATION_CURSOR_LENGTH
        )

    return EnrichedJSONResponse(
        {"posts": [json_repr(post) for post in posts], "cursor": next_cursor},
        hypermedia_data=paginated_collection_hypermedia(
            link_builder,
            "get_user_posts",
            path_parameters={"username": username},
            query={"sort": sort_option.value},
            next_cursor=next_cursor,
            related_links=(link_builder.link("get_user", "user", username=username),),
        ),
        hypermedia_links_key="_links",
    )


@USERS.route("/{username}/forums")
async def get_user_forums(
    username: str,
    cursor: Annotated[int, Depends(cursor_preprocessor)],
    sort_option: Annotated[SortOption, Depends(preprocess_sort_option)],
    app_config: Annotated[AppConfig, Depends(get_app_config)],
    cache_manager: cache_manager_dependency_injection,
    user_repo: user_repository_dependency_injection,
    forum_repo: forum_repository_dependency_injection,
    link_builder: hypermedia_link_builder_dependency_injection,
) -> EnrichedJSONResponse:
    user: UserResult | None = await cache_manager.distributed_get_or_load(
        derive_cache_key(UserResult.resource_name, username),
        partial(user_repo.get_user_by_username, username),
        UserResult,
    )
    if not user:
        raise HTTPException(404, f"User {username} not found")

    pagination_cache_key: Final[str] = await cache_manager.derive_pagination_key(
        ForumResult.resource_name, cursor, sort_option.value
    )

    forums, next_cursor = await cache_manager.distributed_pagination_get_or_load(
        pagination_cache_key,
        partial(
            forum_repo.get_user_forums,
            user.id_,
            app_config.BUSINESS.PAGINATION_SIZE,
            cursor,
            sort_option,
        ),
        PostResult,
    )

    if next_cursor == CacheManager.CURSOR_UNDERIVABLE_SENTINEL:
        next_cursor = to_base64url(
            forums[-1].id_, app_config.BUSINESS.PAGINATION_CURSOR_LENGTH
        )

    return EnrichedJSONResponse(
        {"forums": [json_repr(forum) for forum in forums], "cursor": next_cursor},
        hypermedia_data=paginated_collection_hypermedia(
            link_builder,
            "get_user_forums",
            path_parameters={"username": username},
            query={"sort": sort_option.value},
            next_cursor=next_cursor,
            related_links=(link_builder.link("get_user", "user", username=username),),
        ),
        hypermedia_links_key="_links",
    )


@USERS.route("/{username}/animes")
async def get_user_animes(
    username: str,
    cursor: Annotated[int, Depends(cursor_preprocessor)],
    sort_option: Annotated[SortOption, Depends(preprocess_sort_option)],
    app_config: Annotated[AppConfig, Depends(get_app_config)],
    cache_manager: cache_manager_dependency_injection,
    user_repo: user_repository_dependency_injection,
    anime_repo: anime_repository_dependency_injection,
    link_builder: hypermedia_link_builder_dependency_injection,
) -> EnrichedJSONResponse:
    user: UserResult | None = await cache_manager.distributed_get_or_load(
        derive_cache_key(UserResult.resource_name, username),
        partial(user_repo.get_user_by_username, username),
        UserResult,
    )
    if not user:
        raise HTTPException(404, f"User {username} not found")

    pagination_cache_key: Final[str] = await cache_manager.derive_pagination_key(
        AnimeResult.resource_name, cursor, sort_option.value
    )

    animes, next_cursor = await cache_manager.distributed_pagination_get_or_load(
        pagination_cache_key,
        partial(
            anime_repo.get_user_animes,
            user.id_,
            app_config.BUSINESS.PAGINATION_SIZE,
            cursor,
            sort_option,
        ),
        PostResult,
    )

    if next_cursor == CacheManager.CURSOR_UNDERIVABLE_SENTINEL:
        next_cursor = to_base64url(
            animes[-1].id_, app_config.BUSINESS.PAGINATION_CURSOR_LENGTH
        )

    return EnrichedJSONResponse(
        {"animes": [json_repr(anime) for anime in animes], "cursor": next_cursor},
        hypermedia_data=paginated_collection_hypermedia(
            link_builder,
            "get_user_animes",
            path_parameters={"username": username},
            query={"sort": sort_option.value},
            next_cursor=next_cursor,
            related_links=(link_builder.link("get_user", "user", username=username),),
        ),
        hypermedia_links_key="_links",
    )


@USERS.post("/login")
async def login(
    user_model: UserLoginModel,
    cache_manager: cache_manager_dependency_injection,
    user_repo: user_repository_dependency_injection,
    link_builder: hypermedia_link_builder_dependency_injection,
    login_time: receipt_time_dependency_injection,
) -> EnrichedJSONResponse:
    email_identity: bool = "@" in user_model.identity

    # Early check in case username is available
    # TODO: Add bloom filter
    user: UserResult | None = None
    if not email_identity:
        user = await cache_manager.distributed_get_or_load(
            derive_cache_key(UserResult.resource_name, user_model.identity),
            partial(user_repo.get_user_by_username, user_model.identity),
            UserResult,
        )
    else:
        user = await user_repo.get_user_by_email(user_model.identity)

    if not user:
        raise EnrichedHTTPException(
            404,
            f"User {user_model.identity} not found",
            hypermedia=single_link_hypermedia(
                link_builder, "register", "register", HTTPMethod.POST
            ),
        )

    password_hash: bytes = await user_repo.get_user_password(user.id_)

    if not bcrypt_check_password(user_model.password, password_hash):
        raise EnrichedHTTPException(
            403,
            "Incorrect password",
            hypermedia=single_link_hypermedia(
                link_builder,
                "recover_password",
                "recover-password",
                HTTPMethod.POST,
            ),
        )

    await user_repo.update_login(user.id_, login_time)
    return EnrichedJSONResponse(
        {
            "message": "authentication successful",
            "username": user.username,
            "id": user.id_,
            "login_time": login_time.isoformat(),
        },
        hypermedia_data=user_hypermedia(link_builder, user),
        hypermedia_links_key="_links",
    )
