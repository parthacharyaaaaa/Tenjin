import time
from dataclasses import dataclass
from datetime import timedelta
from enum import IntEnum
from typing import (
    Any,
    Callable,
    ClassVar,
    Coroutine,
    Final,
    Literal,
    LiteralString,
    Mapping,
    Sequence,
    TypeVar,
)

import orjson
from auxillary.coordination import exponential_jittered_backoff
from auxillary.data_structures.locks.lock import RedisInstanceLockFactory
from auxillary.data_structures.locks.typing import SupportsBasicLockContext
from auxillary.data_structures.redis_script_registry import RedisScriptRegistry
from auxillary.singleton import SingletonMetaclass
from auxillary.typing_utils import SupportsCache
from auxillary.utils import cache_repr
from redis.asyncio.client import Pipeline, Redis
from redis.typing import EncodableT, KeyT
from resource_auxillary.strings import NAME_SEPERATOR

from resource_server.config.sub_config import CacheConfig
from resource_server.datastructures.exceptions import (
    CacheCoherenceError,
)
from resource_server.repositories.result_protocol import AbstractDTO
from resource_server.scripts.lua.names import CacheScriptName

DTO_T = TypeVar("DTO_T", bound=AbstractDTO)

type database_fallback_callable = Callable[[], Coroutine[Any, Any, AbstractDTO | None]]

type pagination_database_fallback_callable = Callable[
    [], Coroutine[Any, Any, Sequence[AbstractDTO]]
]


class _InternalCacheResultFlag(IntEnum):
    MISSING = 0
    NEGATIVE = 1


@dataclass(slots=True, weakref_slot=True, frozen=True)
class CacheManager(metaclass=SingletonMetaclass):
    redis_client: Redis
    cache_config: CacheConfig
    lock_factory: RedisInstanceLockFactory
    redis_script_registry: RedisScriptRegistry

    PAGINATION_SUB_KEY_SEPERATOR: ClassVar[LiteralString] = "-"
    CURSOR_UNDERIVABLE_SENTINEL: ClassVar[LiteralString] = "X"
    PAGINATION_VERSION_MAP: ClassVar[LiteralString] = "pagination_versions"
    MAX_CACHE_VERSION: ClassVar[int] = 64

    @staticmethod
    def derive_lock_key(*args: str) -> str:
        return NAME_SEPERATOR.join(("lock", *args))

    async def derive_pagination_key(
        self,
        resource_name: str,
        cursor: int = 0,
        *args: str,
    ) -> str:
        version: str = (
            await self.redis_client.hget(self.PAGINATION_VERSION_MAP, resource_name)  # pyrefly: ignore[not-async]
            or "0"
        )
        return NAME_SEPERATOR.join((version, resource_name, str(cursor), *args))

    @staticmethod
    def derive_resource_from_pagination_key(key: str) -> str:
        return key.split(NAME_SEPERATOR)[0]

    @staticmethod
    def derive_cursor_from_pagination_key(key: str) -> str:
        return key.split(NAME_SEPERATOR)[2]

    async def set_negative_mapping(
        self, key: str, *, ttl: timedelta | None = None
    ) -> None:
        ttl = ttl or self.cache_config.TTL_EPHEMERAL
        await self.hset_with_ttl(key, self.cache_config.NF_MAPPING, ttl)

    async def hset_with_ttl(
        self, name: str, mapping: dict, ttl: timedelta, transaction: bool = False
    ):
        async with self.redis_client.pipeline(transaction) as pipe:
            pipe.hset(name=name, mapping=mapping)
            pipe.expire(name=name, time=ttl)
            await pipe.execute()

    async def batch_hset_with_ttl(
        self,
        names: Sequence[str],
        mappings: Sequence[dict],
        ttl: timedelta,
        transaction: bool = True,
    ):
        if len(names) != len(mappings):
            raise ValueError("Names and mappings do not match")

        async with self.redis_client.pipeline(transaction) as pipe:
            for idx, mapping in enumerate(mappings):
                pipe.hset(name=names[idx], mapping=mapping)
                pipe.expire(name=names[idx], time=ttl)
            await pipe.execute()

    async def _primitive_fetch_cache_hashmap(
        self, cache_key: KeyT
    ) -> dict[str, str] | _InternalCacheResultFlag:
        result: dict[str, str] = await self.redis_client.hgetall(cache_key)  # pyrefly: ignore[bad-assignment]
        if not result:  # Genuine miss
            return _InternalCacheResultFlag.MISSING
        if self.cache_config.NF_SENTINEL_KEY in result:  # Hit on negative entry
            return _InternalCacheResultFlag.NEGATIVE
        return result  # Genuine hit

    async def _fetch_and_promote_cache_hashmap(
        self,
        cache_key: KeyT,
        *,
        set_negative_entry: bool = True,
        negative_entry_ttl: int | None = None,
    ) -> dict[str, str] | _InternalCacheResultFlag:
        """
        Attempt to fetch (`HGETALL`) a given cache key and promote it's TTL on hits.
        On cache misses, optionally set a negative value
        """
        argv: list[EncodableT] = [
            self.cache_config.TTL_PROMOTION.total_seconds(),
            self.cache_config.TTL_CAP.total_seconds(),
            _InternalCacheResultFlag.NEGATIVE,
            _InternalCacheResultFlag.MISSING,
        ]
        if set_negative_entry:
            argv.extend(
                (
                    negative_entry_ttl
                    or self.cache_config.TTL_EPHEMERAL.total_seconds(),
                    self.cache_config.NF_SENTINEL_KEY,
                    self.cache_config.NF_SENTINEL_VALUE,
                )
            )
        result: dict[str, str] | int = await self.redis_client.evalsha(
            self.redis_script_registry.registered_script_hashes[
                CacheScriptName.FETCH_AND_PROMOTE
            ],
            1,
            cache_key,
            *argv,
        )
        if isinstance(result, int):
            return _InternalCacheResultFlag(result)
        return result

    async def _primitive_pagination_get_from_cache(
        self, page_key: str
    ) -> tuple[int, dict[str, tuple[dict[str, Any], int] | None], str]:
        keys: list[str] = await self.redis_client.lrange(page_key, 0, -1)  # pyrefly: ignore[not-async, bad-assignment]
        cursor: str = keys.pop(-1)
        async with self.redis_client.pipeline(transaction=False) as pipe:
            pipe.ttl(page_key)
            for key in keys:
                pipe.hgetall(key)
                pipe.ttl(key)

            page_ttl, *results = await pipe.execute()

        result_collection: dict[str, tuple[dict[str, Any], int] | None] = {}
        for i in range(len(keys)):
            if (
                results[i] == self.cache_config.NF_MAPPING or results[i + 1] == -2
            ):  # TTL for non-existent keys in Redis
                result_collection[keys[i]] = None
                continue
            result_collection[keys[i]] = (results[i], results[i + 1])
        return page_ttl, result_collection, cursor

    async def distributed_get_or_load(
        self,
        key: str,
        fallback_coroutine: database_fallback_callable,
        return_dto: type[DTO_T],
    ) -> DTO_T | None:
        result: (
            dict[str, str] | _InternalCacheResultFlag
        ) = await self._fetch_and_promote_cache_hashmap(key)
        # Cache hit, either negative entry or actual entry found
        if isinstance(result, dict):
            return return_dto.construct_from_cache(result)
        if result == _InternalCacheResultFlag.NEGATIVE:
            return None

        # Upon genuine cache miss, elect a leader to actually talk to DB
        lock_name: Final[str] = self.derive_lock_key(key)
        for _leader_attempt in range(self.cache_config.FETCH_MAX_RETRIES):
            leader_lock_context: Final[
                SupportsBasicLockContext
            ] = await self.lock_factory.lock(
                lock_name,
                str(time.time()),
                int(self.cache_config.TTL_FETCH_LOCK.total_seconds() * 1000),
                ttl_in_ms=True,
            )
            if leader_lock_context.valid:
                async with leader_lock_context:
                    result_dto: AbstractDTO | None = await fallback_coroutine()
                    if not result_dto:
                        await self.set_negative_mapping(key)
                        return None
                    await self.hset_with_ttl(
                        key, cache_repr(result_dto), self.cache_config.TTL_STRONG
                    )
                    return result_dto  # type: ignore[reportReturnType]
            else:
                for attempt in range(
                    1, self.cache_config.FETCH_WAITING_MAX_INTERVALS + 1
                ):
                    if await self.redis_client.get(lock_name):
                        await exponential_jittered_backoff(
                            self.cache_config.FETCH_MAX_WAITING_INTERVAL,
                            self.cache_config.FETCH_WAITING_INITIAL_INTERVAL,
                            attempt,
                            exponential=self.cache_config.FETCH_WAITING_EXPONENT,
                        )
                        continue

                    res: (
                        dict[str, str] | _InternalCacheResultFlag
                    ) = await self._primitive_fetch_cache_hashmap(key)  # Read-Only
                    if isinstance(res, dict):  # Hit!
                        return return_dto.construct_from_cache(res)
                    if res == _InternalCacheResultFlag.MISSING:  # leader failed
                        break
                    return None  # Negative mapping/genuine cache miss

        raise CacheCoherenceError(f"Failed to fetch {key}")

    async def _fetch_paginated_resources(
        self,
        page_key: str,
        return_dto: type[DTO_T],
    ) -> tuple[tuple[DTO_T | None, ...] | None, str | None]:
        (
            page_ttl,
            paginated_entries,
            cursor,
        ) = await self._primitive_pagination_get_from_cache(page_key)

        if all(paginated_entries.values()):
            # Cached page clean
            await self._promote_paginated_result(
                page_key,
                page_ttl,
                tuple(paginated_entries.keys()),
                tuple(i[1] for i in paginated_entries.values()),  # pyrefly: ignore[unsupported-operation]
            )
        else:
            # Cached page dirty
            await self.update_cache_version(
                self.derive_resource_from_pagination_key(page_key)
            )

        return (
            tuple(
                map(
                    lambda x: (
                        return_dto.construct_from_cache(x[0]) if x is not None else None
                    ),
                    paginated_entries.values(),
                )
            ),
            cursor,
        )

    async def distributed_pagination_get_or_load(
        self,
        page_key: str,
        fallback_coroutine: pagination_database_fallback_callable,
        return_dto: type[DTO_T],
        *,
        member_identifier: str = "id_",
    ) -> tuple[list[DTO_T], str | None]:
        cached_results, next_cursor = await self._fetch_paginated_resources(
            page_key, return_dto
        )

        if cached_results and all(cached_results):
            return list(cached_results), next_cursor  # type: ignore[reportReturnType]

        # Upon cache miss, elect a leader to actually talk to DB
        lock_name: Final[str] = self.derive_lock_key(page_key)
        for _leader_attempt in range(self.cache_config.FETCH_MAX_RETRIES):
            leader_lock_context: Final[
                SupportsBasicLockContext
            ] = await self.lock_factory.lock(
                lock_name,
                str(time.time()),
                int(self.cache_config.TTL_FETCH_LOCK.total_seconds() * 1000),
                ttl_in_ms=True,
            )
            if leader_lock_context.valid:
                async with leader_lock_context:
                    results: list[AbstractDTO] = list(await fallback_coroutine())
                    await self.cache_grouped_resource(
                        page_key,
                        {getattr(i, member_identifier): i for i in results},
                        self.derive_cursor_from_pagination_key(page_key),
                    )
                    return results, self.CURSOR_UNDERIVABLE_SENTINEL  # type: ignore
            else:
                for attempt in range(
                    1, self.cache_config.FETCH_WAITING_MAX_INTERVALS + 1
                ):
                    if await self.redis_client.get(lock_name):
                        await exponential_jittered_backoff(
                            self.cache_config.FETCH_MAX_WAITING_INTERVAL,
                            self.cache_config.FETCH_WAITING_INITIAL_INTERVAL,
                            attempt,
                            exponential=self.cache_config.FETCH_WAITING_EXPONENT,
                        )
                        continue

                    (
                        page_ttl,
                        res,
                        cursor,
                    ) = await self._primitive_pagination_get_from_cache(page_key)
                    # Leader failed, try again
                    if page_ttl == -2:
                        break
                    return (
                        list(
                            map(
                                lambda x: return_dto.construct_from_cache(x),
                                (i[0] for i in res.values() if i),
                            )
                        ),
                        next_cursor,
                    )

        raise CacheCoherenceError(f"Failed to fetch {page_key}")

    async def _promote_paginated_result(
        self,
        page_key: str,
        page_ttl: int,
        member_keys: Sequence[str],
        member_ttls: Sequence[int],
    ) -> None:
        # Promote TTls
        async with self.redis_client.pipeline() as pipe:
            pipe.expire(
                page_key,
                min(
                    self.cache_config.TTL_CAP,
                    timedelta(seconds=page_ttl) + self.cache_config.TTL_PROMOTION,
                ),
            )

            for idx, key in enumerate(member_keys):
                pipe.expire(
                    key,
                    min(
                        self.cache_config.TTL_CAP,
                        timedelta(seconds=member_ttls[idx])
                        + self.cache_config.TTL_PROMOTION,
                    ),
                )
            await pipe.execute()

    async def cache_grouped_resource(
        self,
        page_key: str,
        resources: Mapping[str, SupportsCache],
        cursor: str | None = None,
        *,
        member_dtype: Literal["mapping", "string"] = "mapping",
    ) -> None:
        async with self.redis_client.pipeline(transaction=True) as pipe:
            pipe.expire(page_key, self.cache_config.TTL_WEAK)
            for resource_key, resource_mapping in resources.items():
                pipe.rpush(
                    page_key, resource_key
                )  # Push key name for resource into list

                if member_dtype == "mapping":
                    pipe.hset(resource_key, mapping=cache_repr(resource_mapping))
                else:
                    pipe.set(resource_key, orjson.dumps(cache_repr(resource_mapping)))
                pipe.expire(resource_key, self.cache_config.TTL_STRONG)

            pipe.rpush(page_key, cursor or "")
            await pipe.execute()

    async def update_cache_version(self, resource_name: str) -> None:
        await self.redis_client.hincrby(self.PAGINATION_VERSION_MAP, resource_name)  # pyrefly: ignore[not-async]

    @classmethod
    def _pipelined_update_cache_version(
        cls, resource_name: str, pipeline: Pipeline
    ) -> None:
        pipeline.hincrby(cls.PAGINATION_VERSION_MAP, resource_name, 1)
