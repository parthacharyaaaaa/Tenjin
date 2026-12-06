from datetime import UTC, datetime
from typing import Final, Sequence

from auxillary.data_structures.uow import MultiRepositoryWorkCoordinator
from fastapi import Response
from fastapi.datastructures import URL

from auth_server.config.app_config import AppConfig
from auth_server.datastructures.exceptions.admin import (
    AdminPendingDeletionError,
    AdminPendingLockError,
)
from auth_server.repositories.admin import AdminRepository
from auth_server.repositories.suspicious_activity import (
    SuspiciousActivityRepository,
    SuspiciousActivityResult,
)
from auth_server.subsystems.session_manager import AdminSessionManager


def attach_tokens(
    response: Response,
    access_token: str,
    refresh_token: str,
    access_max_age: int,
    refresh_max_age: int,
    paths: Sequence[URL],
) -> None:
    response.set_cookie(
        key="access",
        value=access_token,
        max_age=access_max_age,
        httponly=True,
    )
    for path in paths:
        response.set_cookie(
            key="refresh",
            value=refresh_token,
            max_age=refresh_max_age,
            httponly=True,
            path=path.path,
        )


async def report_suspicious_activity(
    config: AppConfig,
    admin_id: int,
    desc: str,
    suspicious_activity_repository: SuspiciousActivityRepository,
    admin_repository: AdminRepository,
    coordinator: MultiRepositoryWorkCoordinator,
    admin_session_manager: AdminSessionManager,
    force_logout: bool = True,
) -> None:
    await suspicious_activity_repository.insert_activity(admin_id, desc)
    current_time: datetime = datetime.now(UTC)
    async with coordinator.external_work_context(
        suspicious_activity_repository, admin_repository
    ):
        activities: list[
            SuspiciousActivityResult
        ] = await suspicious_activity_repository.get_activity_log(
            admin_id, config.ADMIN.MAX_ACTIVITY_LIMIT
        )
        if force_logout and (
            (len(activities) > config.ADMIN.MAX_ACTIVITY_LIMIT)
            or (
                activities
                and activities[-1].time_logged
                > current_time - config.ADMIN.SUSPICIOUS_LOOKBACK_TIME
            )
        ):
            locking_timestamp: Final[int] = int(datetime.now(UTC).timestamp())
            await admin_session_manager.terminate_admin_session(
                admin_id,
                lock_timestamp=locking_timestamp,
                termination_timestamp=locking_timestamp,
            )


async def raise_on_admin_forbidden_status(
    session_manager: AdminSessionManager,
    admin_id: int,
) -> None:
    pending_status: tuple[
        bool, bool
    ] = await session_manager.get_admin_forbidden_status(admin_id)
    if not pending_status[0]:
        raise AdminPendingDeletionError(f"Admin (ID: {admin_id}) deleted")
    if not pending_status[1]:
        raise AdminPendingLockError(f"Admin (ID: {admin_id}) locked")
