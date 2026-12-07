from collections.abc import Mapping
from datetime import datetime
from functools import partial
from types import MappingProxyType
from typing import Final, LiteralString

from auth_server.config import AdminConfigModel
from auth_server.models.database import Admin
from auth_server.scripts.utilities import script_context_manager
from auth_server.subsystems.session_manager import AdminSessionManager
from auxillary.data_structures.locks.typing import (
    SupportsDistributedLocking,
)
from sqlalchemy.ext.asyncio.session import AsyncSession, async_sessionmaker
from sqlalchemy.sql.dml import Update
from sqlalchemy.sql.expression import bindparam, column, update, values
from sqlalchemy.types import BIGINT, TIMESTAMP

ADMIN_ID_BINDPARAM: Final[LiteralString] = "admin_id"
ADMIN_LOCKED_BINDPARAM: Final[LiteralString] = "locked"
ADMIN_DELETED_BINDPARAM: Final[LiteralString] = "deleted"


async def _admin_deletion_writeback_function(
    session_maker: async_sessionmaker[AsyncSession],
    deletion_stmt: Update,
    deletion_timestamps: Mapping[int, datetime],
) -> None:
    async with session_maker() as session:
        await session.execute(
            deletion_stmt,
            params=[
                {ADMIN_ID_BINDPARAM: admin_id, ADMIN_DELETED_BINDPARAM: timestamp}
                for admin_id, timestamp in deletion_timestamps.items()
            ],
        )
        await session.commit()


async def _admin_lock_status_writeback_function(
    session_maker: async_sessionmaker[AsyncSession],
    lock_stmt: Update,
    lock_statuses: Mapping[int, bool],
) -> None:
    async with session_maker() as session:
        await session.execute(
            lock_stmt,
            params=[
                {ADMIN_ID_BINDPARAM: admin_id, ADMIN_LOCKED_BINDPARAM: lock_bool}
                for admin_id, lock_bool in lock_statuses.items()
            ],
        )
        await session.commit()


async def _admin_auth_time_writeback(
    session_maker: async_sessionmaker[AsyncSession],
    auth_activity_info: Mapping[int, datetime],
) -> None:
    data = values(
        column("id_", BIGINT), column("last_auth_activity_at", TIMESTAMP(timezone=True))
    ).data(tuple((k, v) for k, v in auth_activity_info.items()))
    async with session_maker() as session:
        await session.execute(
            update(Admin)
            .where(
                (Admin.id_ == data.c.id_)
                & (Admin.last_auth_activity_at < data.c.last_auth_activity_at)
            )
            .values(last_auth_activity_at=data.c.last_auth_activity_at)
        )
        await session.commit()
    return


async def coordinated_admin_auth_time_writeback(
    session_maker: async_sessionmaker[AsyncSession],
    session_manager: AdminSessionManager,
    lock_manager: SupportsDistributedLocking,
    admin_config: AdminConfigModel,
) -> None:
    while True:
        auth_activity_info: Final[MappingProxyType[int, datetime]] = MappingProxyType(
            await session_manager.get_admin_latest_auth_timestamp_records()
        )
        core_function: partial = partial(
            _admin_auth_time_writeback, session_maker, auth_activity_info
        )
        async with script_context_manager(
            core_function, lock_manager, admin_config.ADMIN_DELETION_WRITEBACK_CONFIG
        ):
            await session_manager.evict_auth_timestamp_records(auth_activity_info)


async def coordinated_admin_deletion_writeback(
    session_maker: async_sessionmaker[AsyncSession],
    session_manager: AdminSessionManager,
    lock_manager: SupportsDistributedLocking,
    admin_config: AdminConfigModel,
) -> None:
    deletion_updation_statement: Final[Update] = (
        update(Admin)
        .where(
            (Admin.id_ == bindparam(ADMIN_ID_BINDPARAM))
            & (Admin.time_deleted.isnot(None))
        )
        .values(time_deleted=bindparam(ADMIN_DELETED_BINDPARAM))
    )
    while True:
        deletion_timestamps: Final[
            dict[int, datetime]
        ] = await session_manager.get_admin_deletion_timestamps()
        core_function: Final[partial] = partial(
            _admin_deletion_writeback_function,
            session_maker,
            deletion_updation_statement,
            deletion_timestamps,
        )
        async with script_context_manager(
            core_function, lock_manager, admin_config.ADMIN_DELETION_WRITEBACK_CONFIG
        ):
            await session_manager.trim_processed_deletion_timestamps(
                deletion_timestamps
            )


async def coordinated_admin_lock_statuses_writeback(
    session_maker: async_sessionmaker[AsyncSession],
    session_manager: AdminSessionManager,
    lock_manager: SupportsDistributedLocking,
    admin_config: AdminConfigModel,
) -> None:
    lock_updation_statement: Final[Update] = (
        update(Admin)
        .where(
            Admin.id_
            == bindparam(ADMIN_ID_BINDPARAM)
            & (Admin.locked != bindparam(ADMIN_LOCKED_BINDPARAM))
        )
        .values(locked=bindparam(ADMIN_LOCKED_BINDPARAM))
    )
    while True:
        original_lock_statuses: Final[
            dict[str, str]
        ] = await session_manager.get_admin_lock_statuses()
        core_function: Final[partial] = partial(
            _admin_lock_status_writeback_function,
            session_maker,
            lock_updation_statement,
            session_manager.transform_concatenated_lock_status_to_bool(
                original_lock_statuses
            ),
        )
        async with script_context_manager(
            core_function,
            lock_manager,
            admin_config.ADMIN_LOCK_STATUS_UPDATION_WRITEBACK_CONFIG,
        ):
            await session_manager.trim_processed_lock_statuses(original_lock_statuses)
