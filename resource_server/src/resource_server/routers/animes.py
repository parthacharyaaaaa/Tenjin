from datetime import UTC, datetime
from functools import partial
from http import HTTPMethod
from typing import Annotated, Final

from auxillary.data_structures.enriched.exceptions import EnrichedHTTPException
from auxillary.data_structures.enriched.link_builder import HypermediaLinkBuilder
from auxillary.data_structures.enriched.response import EnrichedJSONResponse
from auxillary.data_structures.uow import MultiRepositoryWorkCoordinator
from auxillary.utils import (
    json_repr,
    to_base64url,
)
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from resource_auxillary.cache import (
    derive_cache_key,
)
from resource_auxillary.datastructures.payloads.assosciation import (
    AnimeSubscriptionAssosciation,
)
from resource_auxillary.events import (
    DatabaseCounterUpdate,
    Event,
)
from resource_auxillary.strings import EventName

from resource_server.config.app_config import AppConfig
from resource_server.datastructures.exceptions import (
    ResourceDeletedError,
    UniquenessViolationError,
)
from resource_server.depedencies.local import (
    get_anime_repository,
    get_app_config,
    get_cache_manager,
    get_forum_repository,
    get_hypermedia_link_builder,
    get_inbox_repository,
    get_multirepository_work_coordinator,
)
from resource_server.depedencies.request import (
    anime_genres_preprocessor,
    cursor_preprocessor,
    search_param_preprocessor,
    validate_access_token,
)
from resource_server.models.database import (
    Anime,
    Forum,
    Genre,
)
from resource_server.models.events.counters import (
    prepare_anime_subscription_counter_update,
)
from resource_server.repositories.anime import AnimeRepository, AnimeResult
from resource_server.repositories.forum import ForumRepository, ForumResult
from resource_server.repositories.inbox import InboxRepository
from resource_server.subsystems.cache_manager import CacheManager
from resource_server.utils.hypermedia import (
    anime_hypermedia,
    paginated_collection_hypermedia,
    single_link_hypermedia,
)
from resource_server.utils.typing import StandardAccessTokenClaims

ANIMES: Final[APIRouter] = APIRouter()


@ANIMES.get("/{anime_id}")
async def get_anime(
    anime_id: int,
    cache_manager: Annotated[CacheManager, Depends(get_cache_manager)],
    anime_repo: Annotated[AnimeRepository, Depends(get_anime_repository)],
    builder: Annotated[HypermediaLinkBuilder, Depends(get_hypermedia_link_builder)],
) -> JSONResponse:
    anime: AnimeResult | None = await cache_manager.distributed_get_or_load(
        derive_cache_key(Anime.__tablename__, anime_id),
        partial(anime_repo.get_anime, anime_id),
        AnimeResult,
        fetch_dtype="string",
    )

    if not anime:
        raise EnrichedHTTPException(
            404,
            f"No anime with id {anime_id} could be found",
            hypermedia=single_link_hypermedia(
                builder, "get_animes", "collection", HTTPMethod.GET
            ),
        )

    return EnrichedJSONResponse(
        json_repr(anime), hypermedia_data=anime_hypermedia(builder, anime)
    )


@ANIMES.post("/{anime_id}/subscriptions")
async def sub_anime(
    anime_id: int,
    access_token: Annotated[StandardAccessTokenClaims, Depends(validate_access_token)],
    anime_repo: Annotated[AnimeRepository, Depends(get_anime_repository)],
    inbox_repo: Annotated[InboxRepository, Depends(get_inbox_repository)],
    work_coordinator: Annotated[
        MultiRepositoryWorkCoordinator, Depends(get_multirepository_work_coordinator)
    ],
    cache_manager: Annotated[CacheManager, Depends(get_cache_manager)],
    builder: Annotated[HypermediaLinkBuilder, Depends(get_hypermedia_link_builder)],
    time_subscribed: Annotated[datetime, Depends(partial(datetime.now, UTC))],
) -> JSONResponse:
    cache_key: Final[str] = derive_cache_key(AnimeResult.resource_name, anime_id)
    anime: AnimeResult | None = await cache_manager.distributed_get_or_load(
        cache_key,
        partial(anime_repo.get_anime, anime_id),
        AnimeResult,
        fetch_dtype="string",
    )

    if not anime:
        raise EnrichedHTTPException(
            404,
            f"No anime with id {anime_id} could be found",
            hypermedia=single_link_hypermedia(
                builder, "get_animes", "collection", HTTPMethod.GET
            ),
        )

    conflict_message: str = f"Already subscribed to anime {anime.title}"
    subscription: bool = await anime_repo.check_subscription(
        anime_id, access_token["sid"]
    )
    if subscription:
        raise EnrichedHTTPException(
            409,
            conflict_message,
            hypermedia=single_link_hypermedia(
                builder,
                "unsub_anime",
                "unsubscribe",
                HTTPMethod.DELETE,
                anime_id=anime_id,
            ),
        )

    async with work_coordinator.external_work_context(anime_repo, inbox_repo):
        counter_updates: tuple[DatabaseCounterUpdate, ...] = (
            prepare_anime_subscription_counter_update(anime_id, EventName.ANIME_SUB)
        )
        payload = AnimeSubscriptionAssosciation(
            anime_id=anime_id,
            user_id=access_token["sid"],
            time_subscribed=time_subscribed,
        )
        subscription_event: Event = Event(
            name=EventName.ANIME_SUB,
            payload=payload,
        )
        try:
            await anime_repo.subscribe_to_anime(
                anime_id, access_token["sid"], time_subscribed
            )
        except UniquenessViolationError as e:
            raise HTTPException(
                409, f"Already subscribed to anime: {anime.title}"
            ) from e
        await inbox_repo.insert_event(subscription_event, *counter_updates)

    return JSONResponse({"message": f"subscribed to {anime.title}!"}, 202)


@ANIMES.delete("/{anime_id}/subscriptions")
async def unsub_anime(
    anime_id: int,
    access_token: Annotated[StandardAccessTokenClaims, Depends(validate_access_token)],
    anime_repo: Annotated[AnimeRepository, Depends(get_anime_repository)],
    inbox_repo: Annotated[InboxRepository, Depends(get_inbox_repository)],
    work_coordinator: Annotated[
        MultiRepositoryWorkCoordinator, Depends(get_multirepository_work_coordinator)
    ],
    cache_manager: Annotated[CacheManager, Depends(get_cache_manager)],
    builder: Annotated[HypermediaLinkBuilder, Depends(get_hypermedia_link_builder)],
    time_unsubscribed: Annotated[datetime, Depends(partial(datetime.now, UTC))],
) -> JSONResponse:
    cache_key: Final[str] = derive_cache_key(Anime.__tablename__, anime_id)
    anime: AnimeResult | None = await cache_manager.distributed_get_or_load(
        cache_key,
        partial(anime_repo.get_anime, anime_id),
        AnimeResult,
        fetch_dtype="string",
    )

    if not anime:
        raise EnrichedHTTPException(
            404,
            f"No anime with id {anime_id} could be found",
            hypermedia=single_link_hypermedia(
                builder, "get_animes", "collection", HTTPMethod.GET
            ),
        )

    conflict_message: str = f"Not subscribed to anime {anime.title}"
    if not await anime_repo.check_subscription(anime_id, access_token["sid"]):
        raise HTTPException(409, conflict_message)

    async with work_coordinator.external_work_context(inbox_repo, anime_repo):
        counter_updates: tuple[DatabaseCounterUpdate, ...] = (
            prepare_anime_subscription_counter_update(anime_id, EventName.ANIME_UNSUB)
        )
        payload = AnimeSubscriptionAssosciation(
            anime_id=anime_id,
            user_id=access_token["sid"],
            time_subscribed=time_unsubscribed,
        )
        subscription_event: Event = Event(
            name=EventName.ANIME_UNSUB,
            payload=payload,
        )

        try:
            await anime_repo.unsubscribe_to_anime(anime_id, access_token["sid"])
        except ResourceDeletedError as e:
            raise HTTPException(410, "Already unsubscribed") from e
        await inbox_repo.insert_event(subscription_event, *counter_updates)

    return JSONResponse({"message": f"Unsubscribed from anime: {anime.title}"}, 202)


@ANIMES.get("/")
async def get_animes(
    cursor: Annotated[int, Depends(cursor_preprocessor)],
    genres: Annotated[list[Genre], Depends(anime_genres_preprocessor)],
    search_param: Annotated[str | None, Depends(search_param_preprocessor)],
    app_config: Annotated[AppConfig, Depends(get_app_config)],
    cache_manager: Annotated[CacheManager, Depends(get_cache_manager)],
    anime_repo: Annotated[AnimeRepository, Depends(get_anime_repository)],
    builder: Annotated[HypermediaLinkBuilder, Depends(get_hypermedia_link_builder)],
) -> JSONResponse:
    pagination_cache_key: str = await cache_manager.derive_pagination_key(
        Anime.__tablename__,
        cursor,
        CacheManager.PAGINATION_SUB_KEY_SEPERATOR.join([str(g.id_) for g in genres]),
        search_param or "",
    )

    animes, next_cursor = await cache_manager.distributed_pagination_get_or_load(
        pagination_cache_key,
        partial(anime_repo.get_animes, cursor, search_param, genres),
        AnimeResult,
        fetch_dtype="string",
    )

    if next_cursor == CacheManager.CURSOR_UNDERIVABLE_SENTINEL:
        next_cursor = to_base64url(
            animes[-1].id_, app_config.BUSINESS.PAGINATION_CURSOR_LENGTH
        )

    return EnrichedJSONResponse(
        {"animes": [json_repr(i) for i in animes], "cursor": next_cursor},
        hypermedia_data=paginated_collection_hypermedia(
            builder,
            "get_animes",
            query={
                "search": search_param,
                "genre": [genre.name_ for genre in genres],
            },
            next_cursor=next_cursor,
        ),
    )


@ANIMES.route("/{anime_id}/links")
async def get_anime_links(
    anime_id: int,
    cache_manager: Annotated[CacheManager, get_cache_manager],
    anime_repo: Annotated[AnimeRepository, get_anime_repository],
    builder: Annotated[HypermediaLinkBuilder, Depends(get_hypermedia_link_builder)],
) -> JSONResponse:
    anime: AnimeResult | None = await cache_manager.distributed_get_or_load(
        derive_cache_key(Anime.__tablename__, anime_id),
        partial(anime_repo.get_anime, anime_id),
        AnimeResult,
        fetch_dtype="string",
    )

    if not anime:
        raise EnrichedHTTPException(
            404,
            f"No anime with id {anime_id} could be found",
            hypermedia=single_link_hypermedia(
                builder, "get_animes", "collection", HTTPMethod.GET
            ),
        )

    return JSONResponse({"stream_links": anime.stream_links})


@ANIMES.get("{anime_id}/forums")
async def get_anime_forums(
    anime_id: int,
    cursor: Annotated[int, Depends(cursor_preprocessor)],
    search_param: Annotated[str | None, Depends(search_param_preprocessor)],
    app_config: Annotated[AppConfig, Depends(get_app_config)],
    cache_manager: Annotated[CacheManager, Depends(get_cache_manager)],
    anime_repo: Annotated[AnimeRepository, Depends(get_anime_repository)],
    forum_repo: Annotated[ForumRepository, Depends(get_forum_repository)],
    builder: Annotated[HypermediaLinkBuilder, Depends(get_hypermedia_link_builder)],
) -> JSONResponse:
    anime: AnimeResult | None = await cache_manager.distributed_get_or_load(
        derive_cache_key(Anime.__tablename__, anime_id),
        partial(anime_repo.get_anime, anime_id),
        AnimeResult,
        fetch_dtype="string",
    )

    if not anime:
        raise EnrichedHTTPException(
            404,
            f"No anime with id {anime_id} could be found",
            hypermedia=single_link_hypermedia(
                builder, "get_animes", "collection", HTTPMethod.GET
            ),
        )

    pagination_cache_key: str = await cache_manager.derive_pagination_key(
        Forum.__tablename__, cursor, search_param or ""
    )

    forums, next_cursor = await cache_manager.distributed_pagination_get_or_load(
        pagination_cache_key,
        partial(forum_repo.get_forums, cursor, search_param, anime_id),
        ForumResult,
    )

    if next_cursor == CacheManager.CURSOR_UNDERIVABLE_SENTINEL:
        next_cursor = to_base64url(
            forums[-1].id_, app_config.BUSINESS.PAGINATION_CURSOR_LENGTH
        )

    return EnrichedJSONResponse(
        {"forums": [json_repr(f) for f in forums], "cursor": next_cursor},
        hypermedia_data=paginated_collection_hypermedia(
            builder,
            "get_anime_forums",
            path_parameters={"anime_id": anime_id},
            query={"search": search_param},
            next_cursor=next_cursor,
            related_links=(builder.link("get_anime", "anime", anime_id=anime_id),),
        ),
    )
