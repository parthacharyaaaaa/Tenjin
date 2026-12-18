import os
from functools import lru_cache
from typing import AsyncGenerator, Final

from auxillary.data_structures.enriched.link_builder import HypermediaLinkBuilder
from auxillary.data_structures.locks.lock import RedisInstanceLockFactory
from auxillary.data_structures.redis_script_registry import RedisScriptRegistry
from auxillary.data_structures.uow import MultiRepositoryWorkCoordinator
from fastapi import Request
from redis.asyncio import Redis
from redis.client import Redis as SyncRedis
from sqlalchemy import Engine, create_engine, select
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import Session, sessionmaker

from resource_server.config.app_config import AppConfig
from resource_server.datastructures.exceptions import DATABASE_EXCEPTION_MAPPING
from resource_server.models.database import Genre
from resource_server.repositories.anime import AnimeRepository
from resource_server.repositories.comment import CommentRepository
from resource_server.repositories.forum import ForumRepository
from resource_server.repositories.inbox import InboxRepository
from resource_server.repositories.posts import PostRepository
from resource_server.repositories.user import UserRepository
from resource_server.scripts.lua.registry import RAW_SCRIPT_REGISTRY
from resource_server.subsystems.cache_manager import CacheManager
from resource_server.subsystems.event_streamer import EventStreamer
from resource_server.subsystems.key_manager import KeyManager


def get_hypermedia_link_builder(request: Request) -> HypermediaLinkBuilder:
    return HypermediaLinkBuilder(request)


@lru_cache(maxsize=1)
def get_app_config() -> AppConfig:
    return AppConfig()  # type: ignore[reportCallIssue]


@lru_cache(maxsize=1)
def get_app_redis_client() -> Redis:
    config: Final[AppConfig] = get_app_config()

    return Redis(
        host=config.REDIS.APP.HOST,
        port=config.REDIS.APP.PORT,
        db=config.REDIS.APP.DB,
        # username=os.environ["RESOURCE_WORKER_REDIS_USERNAME"],
        # password=os.environ["RESOURCE_WORKER_REDIS_PASSWORD"],
    )


@lru_cache(maxsize=1)
def get_sync_app_redis_client() -> SyncRedis:
    config: Final[AppConfig] = get_app_config()

    return SyncRedis(
        host=config.REDIS.APP.HOST,
        port=config.REDIS.APP.PORT,
        db=config.REDIS.APP.DB,
        # username=os.environ["RESOURCE_WORKER_REDIS_USERNAME"],
        # password=os.environ["RESOURCE_WORKER_REDIS_PASSWORD"],
    )


@lru_cache(maxsize=1)
def get_auth_redis_client() -> Redis:
    config: Final[AppConfig] = get_app_config()

    return Redis(
        host=config.REDIS.AUTH.HOST,
        port=config.REDIS.AUTH.PORT,
        db=config.REDIS.AUTH.DB,
        # username=os.environ["RESOURCE_AUTH_WORKER_REDIS_USERNAME"],
        # password=os.environ["RESOURCE_AUTH_WORKER_REDIS_PASSWORD"],
    )


@lru_cache(maxsize=1)
def get_distributed_lock_factory() -> RedisInstanceLockFactory:
    return RedisInstanceLockFactory(get_app_redis_client())


@lru_cache(maxsize=1)
def get_key_manager() -> KeyManager:
    app_cnofig: Final[AppConfig] = get_app_config()
    return KeyManager(
        app_cnofig.CORE.AUTH_SERVER_NAME,
        app_cnofig.JWKS,
        get_app_redis_client(),
        get_auth_redis_client(),
        get_distributed_lock_factory(),
    )


@lru_cache(maxsize=1)
def get_event_streamer() -> EventStreamer:
    return EventStreamer(get_app_redis_client(), get_app_config().CACHE)


@lru_cache(maxsize=1)
def get_database_session_maker() -> async_sessionmaker[AsyncSession]:
    config: Final[AppConfig] = get_app_config()

    uri: Final[str] = config.DATABASE.derive_sqlalchemy_uri(
        username=os.environ["RESOURCE_SERVER_POSTGRES_USERNAME"],
        password=os.environ["RESOURCE_SERVER_POSTGRES_PASSWORD"],
    )

    engine: Final[AsyncEngine] = create_async_engine(uri)

    session_maker: Final[async_sessionmaker[AsyncSession]] = async_sessionmaker(
        bind=engine, autocommit=False, autoflush=False
    )

    return session_maker


async def get_database_session() -> AsyncGenerator[AsyncSession, None]:
    session_maker: async_sessionmaker = get_database_session_maker()
    session: Final[AsyncSession] = session_maker()
    try:
        yield session
    finally:
        await session.close()


@lru_cache(maxsize=1)
def get_sync_database_session_maker() -> sessionmaker[Session]:
    config: Final[AppConfig] = get_app_config()

    uri: Final[str] = config.DATABASE.derive_sqlalchemy_uri(
        username=os.environ["RESOURCE_SERVER_POSTGRES_USERNAME"],
        password=os.environ["RESOURCE_SERVER_POSTGRES_PASSWORD"],
    )

    engine: Final[Engine] = create_engine(uri)

    session_maker: Final[sessionmaker[Session]] = sessionmaker(
        bind=engine, autocommit=False, autoflush=False
    )

    return session_maker


@lru_cache(maxsize=1)
async def get_genres() -> list[Genre]:
    async with get_database_session_maker()() as session:
        return list((await session.execute(select(Genre))).scalars().all())


@lru_cache(maxsize=1)
def get_anime_repository() -> AnimeRepository:
    return AnimeRepository(get_database_session_maker(), DATABASE_EXCEPTION_MAPPING)


@lru_cache(maxsize=1)
def get_forum_repository() -> ForumRepository:
    return ForumRepository(get_database_session_maker(), DATABASE_EXCEPTION_MAPPING)


@lru_cache(maxsize=1)
def get_post_repository() -> PostRepository:
    return PostRepository(get_database_session_maker(), DATABASE_EXCEPTION_MAPPING)


@lru_cache(maxsize=1)
def get_user_repository() -> UserRepository:
    return UserRepository(get_database_session_maker(), DATABASE_EXCEPTION_MAPPING)


@lru_cache(maxsize=1)
def get_comment_repository() -> CommentRepository:
    return CommentRepository(get_database_session_maker(), DATABASE_EXCEPTION_MAPPING)


@lru_cache(maxsize=1)
def get_inbox_repository() -> InboxRepository:
    return InboxRepository(get_database_session_maker(), DATABASE_EXCEPTION_MAPPING)


@lru_cache(maxsize=1)
def get_multirepository_work_coordinator() -> MultiRepositoryWorkCoordinator:
    return MultiRepositoryWorkCoordinator(get_database_session_maker())


@lru_cache(maxsize=1)
def get_script_registry() -> RedisScriptRegistry:
    return RedisScriptRegistry.sync_initialize_script_registry(
        get_sync_app_redis_client(), RAW_SCRIPT_REGISTRY
    )


@lru_cache(maxsize=1)
def get_cache_manager() -> CacheManager:
    return CacheManager(
        get_app_redis_client(),  # pyrefly: ignore[bad-argument-type]
        get_app_config().CACHE,
        get_distributed_lock_factory(),
        get_script_registry(),
    )
