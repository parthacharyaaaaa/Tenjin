import secrets
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import IntFlag
from typing import Any, Literal, overload

import pydantic
from auxillary.data_structures.redis_script_registry import RedisScriptRegistry
from auxillary.singleton import SingletonMetaclass
from redis.asyncio.client import Pipeline, Redis
from sqlalchemy.util.typing import Final

from auth_server.admin.roles import AdminRole
from auth_server.config import AdminConfigModel
from auth_server.datastructures.exceptions.admin import (
    InvalidaSessionError,
    MissingSessionError,
)
from auth_server.datastructures.redis.script_names import RedisScriptName
from auth_server.datastructures.redis.sentinels import (
    SESSION_ID_NULL_SENTINEL,
)
from auth_server.models.session import AdminSession
from auth_server.strings import GENERIC_SESSION_SEPARATOR


class ForbiddenStatus(IntFlag):
    SET_UNLOCKED = 0b0
    LOCKED = 0b1


@dataclass(frozen=True, slots=True, weakref_slot=True)
class AdminSessionManager(metaclass=SingletonMetaclass):
    session_store: Redis
    script_registry: RedisScriptRegistry
    admin_config: AdminConfigModel
    session_delimiter_symbol: str = field(
        default=GENERIC_SESSION_SEPARATOR, kw_only=True
    )
    admin_session_name_prefix: str = field(default="admin", kw_only=True)
    admin_session_reverse_mapping_name: str = field(
        default="active_admins", kw_only=True
    )
    admin_last_auth_activity_map_name: str = field(
        default="last_auth_activities", kw_only=True
    )
    admin_deletion_statuses_mapping_name: str = field(
        default="admin_deletion_statuses", kw_only=True
    )
    admin_lock_statuses_mapping_name: str = field(
        default="admin_lock_statuses", kw_only=True
    )

    session_identifier_byte_length: int = field(default=16)

    @overload
    async def get_admin_session(
        self, session_id: str, *, missing_ok: Literal[False]
    ) -> AdminSession: ...

    @overload
    async def get_admin_session(
        self, session_id: str, *, missing_ok: Literal[True] = True
    ) -> AdminSession | None: ...

    async def get_admin_session(
        self, session_id: str, *, missing_ok: bool = True
    ) -> AdminSession | None:
        session_name: Final[str] = self.generate_admin_session_name(session_id)
        admin_session_dict: dict[str, Any] = await self.session_store.hgetall(  # pyrefly: ignore[not-async, bad-assignment]
            session_name
        )

        if not admin_session_dict:
            if missing_ok:
                return None
            raise MissingSessionError(f"No session found with ID: {session_id}")

        try:
            return AdminSession.model_validate(admin_session_dict)
        except pydantic.ValidationError as e:
            await self.terminate_malformed_session(session_name)
            raise InvalidaSessionError("Invalid session, please login again") from e

    @overload
    async def get_admin_session_via_admin_id(
        self, admin_id: int, *, missing_ok: Literal[False]
    ) -> AdminSession: ...

    @overload
    async def get_admin_session_via_admin_id(
        self, admin_id: int, *, missing_ok: Literal[True] = True
    ) -> AdminSession | None: ...

    async def get_admin_session_via_admin_id(
        self, admin_id: int, *, missing_ok: bool = True
    ) -> AdminSession | None:
        session_id: str | None = await self.session_store.hget(  # pyrefly: ignore[not-async, bad-assignment]
            self.admin_session_reverse_mapping_name, str(admin_id)
        )
        if not session_id:
            if missing_ok:
                return None
            raise MissingSessionError(f"No session found for admin with ID: {admin_id}")
        return await self.get_admin_session(session_id, missing_ok=missing_ok)

    def derive_session_expiry(self, session_epoch: int) -> int:
        return session_epoch + int(
            self.admin_config.ADMIN_SESSION_DURATION.total_seconds()
        )

    def generate_session_revival_digest(self) -> str:
        return secrets.token_hex(self.admin_config.REVIVAL_DIGEST_LENGTH)

    def generate_session_id(self) -> str:
        return secrets.token_urlsafe(self.session_identifier_byte_length)

    async def _register_admin_session(
        self, admin_session: AdminSession, *, preceding_session_id: str | None = None
    ) -> tuple[str, str]:
        async with self.session_store.pipeline(transaction=True) as pipeline:
            self._pipeline_evaluate_raise_on_uninitializable_admin_session_template(
                admin_session.admin_id, pipeline
            )
            pipeline.hset(
                self.generate_admin_session_name(admin_session.session_id),
                mapping=admin_session.model_dump_redis(),
            )
            pipeline.hset(
                self.admin_session_reverse_mapping_name,
                str(admin_session.admin_id),
                admin_session.session_id,
            )
            pipeline.hexpire(
                self.admin_session_reverse_mapping_name,
                self.admin_config.ADMIN_SESSION_DURATION
                * self.admin_config.MAX_SESSION_ITERATIONS,
                str(admin_session.admin_id),
            )
            if preceding_session_id is not None:
                pipeline.delete(self.generate_admin_session_name(preceding_session_id))
            pipeline.hset(
                self.admin_last_auth_activity_map_name,
                str(admin_session.admin_id),
                datetime.fromtimestamp(
                    admin_session.epoch_timestamp, tz=UTC
                ).isoformat(),
            )
            await pipeline.execute()

        return admin_session.session_id, admin_session.revival_digest

    async def initialize_session(
        self, admin_id: int, role: AdminRole
    ) -> tuple[str, str]:
        session_epoch: Final[int] = int(time.monotonic())
        admin_session: Final[AdminSession] = AdminSession(
            session_id=self.generate_session_id(),
            admin_id=admin_id,
            epoch_timestamp=session_epoch,
            expiry_timestamp=self.derive_session_expiry(session_epoch),
            revival_digest=self.generate_session_revival_digest(),
            role=role,
        )
        return await self._register_admin_session(admin_session)

    async def refresh_session(self, session: AdminSession) -> tuple[str, str]:
        session_epoch: Final[int] = int(time.monotonic())
        admin_session: Final[AdminSession] = AdminSession.construct_session_successor(
            session,
            self.generate_session_id(),
            session_epoch,
            self.derive_session_expiry(session_epoch),
            self.generate_session_revival_digest(),
        )
        return await self._register_admin_session(
            admin_session, preceding_session_id=session.session_id
        )

    async def terminate_admin_session(
        self,
        admin_id: int,
        *,
        session_name: str | None = None,
        termination_timestamp: int | None = None,
        lock_timestamp: int | None = None,
        deletion_timestamp: int | None = None,
    ) -> None:
        # Technically speaking, the OR on termination_timestamp overrides a value of 0
        # Luckily we do not serve admins from 1st January 1970
        await self._evaluate_admin_id_based_session_termination_script(
            admin_id,
            termination_timestamp or int(time.time()),
            session_name=session_name,
            lock_timestamp=lock_timestamp,
            deletion_timestamp=deletion_timestamp,
        )

    async def terminate_malformed_session(self, session_name: str) -> None:
        await self.session_store.delete(session_name)

    async def terminate_session_via_object(
        self,
        session: AdminSession,
        *,
        status_bits: ForbiddenStatus | None = None,
        session_name: str | None = None,
        termination_timestamp: int | None = None,
        lock_timestamp: int | None = None,
        deletion_timestamp: int | None = None,
    ) -> None:
        return await self.terminate_admin_session(
            session.admin_id,
            session_name=session_name
            or self.generate_admin_session_name(session.session_id),
            termination_timestamp=termination_timestamp,
            lock_timestamp=lock_timestamp,
            deletion_timestamp=deletion_timestamp,
        )

    def generate_admin_session_name(self, session_id: str) -> str:
        return self.session_delimiter_symbol.join(
            (
                self.admin_session_name_prefix,
                session_id,
            )
        )

    async def get_admin_latest_auth_timestamp_records(self) -> dict[int, datetime]:
        records: dict[str, str] = await self.session_store.hgetall(  # pyrefly:ignore[not-async,bad-assignment]
            self.admin_last_auth_activity_map_name
        )
        return {
            int(k): datetime.fromtimestamp(int(v), tz=UTC) for k, v in records.items()
        }

    @staticmethod
    def _serialize_auth_activity_timestamps(
        timestamps: Mapping[int, datetime],
    ) -> tuple[str, ...]:
        return tuple(
            i
            for author_id, ts in timestamps.items()
            for i in (str(author_id), str(ts.timestamp()))
        )

    @staticmethod
    def _serialize_admin_lock_statuses_timestamps(
        updates: Mapping[int, datetime],
    ) -> tuple[str, ...]:
        return tuple(
            i
            for author_id, ts in updates.items()
            for i in (str(author_id), str(ts.timestamp()))
        )

    async def evict_auth_timestamp_records(
        self, timestamps: Mapping[int, datetime]
    ) -> None:
        await self._evaluate_conditional_hash_entry_eviction_script(timestamps)

    async def _evaluate_conditional_hash_entry_eviction_script(
        self,
        timestamps: Mapping[int, datetime],
    ) -> Any:
        return await self.session_store.evalsha(
            self.script_registry.registered_script_hashes[
                RedisScriptName.CONDITIONAL_HASH_ENTRY_EVICTION_SCRIPT
            ],
            1,
            self.admin_last_auth_activity_map_name,  # KEYS[1]
            *self._serialize_auth_activity_timestamps(timestamps),
        )

    async def _evaluate_admin_id_based_session_termination_script(
        self,
        admin_id: int,
        timestamp: int,
        *,
        session_name: str | None = None,
        lock_timestamp: int | None = None,
        deletion_timestamp: int | None = None,
    ) -> Any:
        keys: list[str] = [
            session_name or SESSION_ID_NULL_SENTINEL,
            self.admin_session_reverse_mapping_name,
            self.admin_last_auth_activity_map_name,
        ]
        args: list[str | int] = [
            self.admin_session_name_prefix,
            GENERIC_SESSION_SEPARATOR,
            admin_id,
            timestamp,
        ]

        if lock_timestamp is not None:
            keys.append(self.admin_lock_statuses_mapping_name)
            args.append(ForbiddenStatus.LOCKED)
            args.append(lock_timestamp)
        if deletion_timestamp is not None:
            keys.append(self.admin_deletion_statuses_mapping_name)
            args.append(deletion_timestamp)

        return await self.session_store.evalsha(
            self.script_registry.registered_script_hashes[
                RedisScriptName.ADMIN_ID_BASED_ADMIN_SESSION_TERMINATION_SCRIPT
            ],
            len(keys),
            *keys,
            *args,
        )

    async def _evaluate_admin_mark_status_unlocked_script(self, admin_id: int) -> Any:
        return await self.session_store.evalsha(
            self.script_registry.registered_script_hashes[
                RedisScriptName.ADMIN_MARK_STATUS_UNLOCKED_SCRIPT
            ],
            1,
            self.admin_lock_statuses_mapping_name,
            admin_id,
            ForbiddenStatus.SET_UNLOCKED,
            GENERIC_SESSION_SEPARATOR,
        )

    async def _evaluate_admin_deletion_timestamp_eviction_script(
        self, deletion_timestamps: Mapping[int, datetime]
    ) -> Any:
        return await self.session_store.evalsha(
            self.script_registry.registered_script_hashes[
                RedisScriptName.CONDITIONAL_DELETION_TIMESSTAMPS_HASH_ENTRY_EVICTION_SCRIPT
            ],
            1,
            self.admin_deletion_statuses_mapping_name,
            *self._serialize_auth_activity_timestamps(deletion_timestamps),
        )

    async def _evaluate_admin_lock_statuses_eviction_script(
        self, lock_status_updates: Mapping[str, str]
    ) -> Any:
        return await self.session_store.evalsha(
            self.script_registry.registered_script_hashes[
                RedisScriptName.CONDITIONAL_LOCK_STATUSES_EVICTION_HASH_ENTRY_EVICTION_SCRIPT
            ],
            1,
            self.admin_lock_statuses_mapping_name,
            *tuple(j for i in lock_status_updates.items() for j in i),  # unwrap
        )

    def _pipeline_evaluate_raise_on_uninitializable_admin_session_template(
        self, admin_id: int, pipeline: Pipeline
    ) -> None:
        pipeline.evalsha(
            self.script_registry.registered_script_hashes[
                RedisScriptName.RAISE_ON_UNINITIALIZABLE_ADMIN_SESSION_TEMPLATE
            ],
            2,
            self.admin_deletion_statuses_mapping_name,
            self.admin_lock_statuses_mapping_name,
            admin_id,
            ForbiddenStatus.LOCKED,
            GENERIC_SESSION_SEPARATOR,
        )

    async def get_admin_forbidden_status(self, admin_id: int) -> tuple[bool, bool]:
        async with self.session_store.pipeline(transaction=False) as pipeline:
            pipeline.hget(self.admin_deletion_statuses_mapping_name, admin_id)
            pipeline.hget(self.admin_lock_statuses_mapping_name, admin_id)
            result: list[str | None] = await pipeline.execute()
        return (
            bool(result[0]),
            False if not result[1] else bool(ForbiddenStatus(int(result[1]))),
        )

    async def mark_admin_unlocked(self, admin_id: int) -> None:
        await self._evaluate_admin_mark_status_unlocked_script(admin_id)

    @staticmethod
    def transform_concatenated_lock_status_to_bool(
        lock_statuses: dict[str, str],
    ) -> dict[int, bool]:
        return {
            int(k): bool(ForbiddenStatus(int(v.split(GENERIC_SESSION_SEPARATOR)[0])))
            for k, v in lock_statuses.items()
        }

    async def get_admin_statuses(self) -> tuple[dict[str, datetime], dict[str, bool]]:
        async with self.session_store.pipeline(transaction=False) as pipeline:
            pipeline.hgetall(self.admin_deletion_statuses_mapping_name)
            pipeline.hgetall(self.admin_lock_statuses_mapping_name)
            result: list[dict[str, Any]] = await pipeline.execute()
        result[0] = {
            k: datetime.fromtimestamp(int(v), tz=UTC) for k, v in result[0].items()
        }
        result[1] = {
            k: self._transform_concatenated_lock_status_to_bool(v)
            for k, v in result[1].items()
        }
        return (result[0], result[1])

    async def get_admin_deletion_timestamps(self) -> dict[int, datetime]:
        deletion_timestamps: dict[str, str] = await self.session_store.hgetall(
            self.admin_deletion_statuses_mapping_name
        )  # pyrefly: ignore[bad-assignment]
        return {
            int(k): datetime.fromtimestamp(int(v), tz=UTC)
            for k, v in deletion_timestamps.items()
        }

    async def get_admin_lock_statuses(self) -> dict[str, str]:
        return await self.session_store.hgetall(self.admin_lock_statuses_mapping_name)  # pyrefly: ignore[bad-assignment, bad-return]

    async def trim_processed_deletion_timestamps(
        self, deletion_tiemstamps: Mapping[int, datetime]
    ) -> None:
        return await self._evaluate_admin_deletion_timestamp_eviction_script(
            deletion_tiemstamps
        )

    async def trim_processed_lock_statuses(
        self, lock_statuses: Mapping[str, str]
    ) -> None:
        return await self._evaluate_admin_lock_statuses_eviction_script(lock_statuses)
