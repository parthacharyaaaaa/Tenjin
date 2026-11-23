import hmac
from datetime import UTC, datetime
from typing import Annotated, Final

from auxillary.data_structures.enriched.exceptions import EnrichedHTTPException
from auxillary.data_structures.enriched.link_builder import HypermediaLinkBuilder
from auxillary.data_structures.enriched.response import EnrichedJSONResponse
from auxillary.data_structures.uow import MultiRepositoryWorkCoordinator
from auxillary.security.hashing import bcrypt_check_password, bcrypt_hash_password
from auxillary.utils import generic_database_fetch_exception, json_repr
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from redis.exceptions import RedisError
from sqlalchemy.exc import SQLAlchemyError

from auth_server.admin.permissions import Permission
from auth_server.admin.roles import AdminRole
from auth_server.config.app_config import AppConfig
from auth_server.datastructures.exceptions.admin import (
    AdminPendingDeletionError,
)
from auth_server.dependencies.local import (
    get_admin_repository,
    get_admin_session_manager,
    get_app_config,
    get_hypermedia_link_builder,
    get_repository_work_coordinator,
    get_suspicious_activity_repository,
)
from auth_server.dependencies.requests import get_admin_session, require_permissions
from auth_server.models.cmd_requests import (
    AdminAuthenticationModel,
    AdminIdentificationModel,
    AdminRefreshModel,
)
from auth_server.models.session import AdminSession
from auth_server.repositories.admin import (
    AdminPublicResult,
    AdminRepository,
)
from auth_server.repositories.suspicious_activity import SuspiciousActivityRepository
from auth_server.subsystems.session_manager import AdminSessionManager, ForbiddenStatus
from auth_server.utils.auth_auxillary import (
    raise_on_admin_forbidden_status,
    report_suspicious_activity,
)
from auth_server.utils.hypermedia import (
    admin_lock_hypermedia,
    admin_session_hypermedia,
    login_hypermedia,
)

ADMIN: Final[APIRouter] = APIRouter()


@ADMIN.post("/login")
async def admin_login(
    auth_model: AdminAuthenticationModel,
    config: Annotated[AppConfig, Depends(get_app_config)],
    admin_repository: Annotated[AdminRepository, Depends(get_admin_repository)],
    suspicious_activity_repository: Annotated[
        SuspiciousActivityRepository, Depends(get_suspicious_activity_repository)
    ],
    repository_coordinator: Annotated[
        MultiRepositoryWorkCoordinator, Depends(get_repository_work_coordinator)
    ],
    admin_session_manager: Annotated[
        AdminSessionManager, Depends(get_admin_session_manager)
    ],
    link_builder: Annotated[
        HypermediaLinkBuilder, Depends(get_hypermedia_link_builder)
    ],
) -> JSONResponse:
    admin_result: (
        tuple[AdminPublicResult, bytes] | None
    ) = await admin_repository.get_admin_by_username(
        auth_model.identity, include_deleted=True, include_password_hash=True
    )

    if not admin_result:
        raise HTTPException(404, f"No admin with identity {auth_model.identity} found")
    if admin_result[0].time_deleted is not None:
        raise HTTPException(410, f"Admin {admin_result[0].username} has been deleted")

    if admin_result[0].locked:
        await report_suspicious_activity(
            config,
            admin_result[0].id,
            "Attempt to log into a locked account",
            suspicious_activity_repository,
            admin_repository,
            repository_coordinator,
            admin_session_manager,
            force_logout=False,
        )
        raise HTTPException(
            403,
            "This account is currently locked on grounds of suspicious activities",
        )

    await raise_on_admin_forbidden_status(admin_session_manager, admin_result[0].id)

    if not bcrypt_check_password(auth_model.password, admin_result[1]):
        await report_suspicious_activity(
            config,
            admin_result[0].id,
            "Incorrect password",
            suspicious_activity_repository,
            admin_repository,
            repository_coordinator,
            admin_session_manager,
            force_logout=False,
        )
        raise HTTPException(401, "Incorrect passwword")

    # Exists in DB, check synced_store_client to see if session is already active
    try:
        # Single sign-in policy, invalidate existing session and add entry in logs
        if (
            existing_session
            := await admin_session_manager.get_admin_session_via_admin_id(
                admin_result[0].id
            )
        ):
            await report_suspicious_activity(
                config,
                admin_result[0].id,
                "Session already active",
                suspicious_activity_repository,
                admin_repository,
                repository_coordinator,
                admin_session_manager,
                force_logout=False,
            )
            session_token, revival_digest = await admin_session_manager.refresh_session(
                existing_session
            )
        else:
            (
                session_token,
                revival_digest,
            ) = await admin_session_manager.initialize_session(
                admin_result[0].id, admin_result[0].role
            )
    except RedisError as e:
        raise HTTPException(500, "Failed to perform login") from e

    return EnrichedJSONResponse(
        {"session_token": session_token, "revival_digest": revival_digest},
        hypermedia_data=admin_session_hypermedia(link_builder),
    )


@ADMIN.delete("/{admin_id}")
async def admin_delete(
    _admin_session: Annotated[
        AdminSession, Depends(require_permissions(Permission.DELETE_ADMIN))
    ],
    admin_repository: Annotated[AdminRepository, Depends(get_admin_repository)],
    admin_session_manager: Annotated[
        AdminSessionManager, Depends(get_admin_session_manager)
    ],
    admin_id: int,
) -> JSONResponse:
    admin: AdminPublicResult | None = await admin_repository.get_admin(
        admin_id, include_deleted=True
    )
    if not admin:
        raise HTTPException(404, f"No admin with ID {admin_id} found")
    if admin.time_deleted:
        raise HTTPException(
            410, f"Admin {admin.username} (ID: {admin.id}) already deleted"
        )

    await raise_on_admin_forbidden_status(admin_session_manager, admin_id)

    deletion_time: Final[datetime] = datetime.now(UTC)
    try:
        await admin_session_manager.terminate_admin_session(
            admin_id,
            status_bits=ForbiddenStatus.DELETED,
            termination_timestamp=int(deletion_time.timestamp()),
        )
    except AdminPendingDeletionError as e:
        raise HTTPException(
            409, f"Admin (ID: {admin_id}) already queued for deleted"
        ) from e
    except Exception as e:
        raise HTTPException(500, "Failed to delete admin account") from e

    return JSONResponse(
        {
            "message": "Admin deleted",
            "admin_id": admin.id,
            "admin_username": admin.username,
            "time_deleted": deletion_time.isoformat(),
        }
    )


@ADMIN.post("/refresh")
async def admin_refresh(
    refresh_model: AdminRefreshModel,
    admin_session: Annotated[AdminSession, Depends(get_admin_session)],
    config: Annotated[AppConfig, Depends(get_app_config)],
    admin_repository: Annotated[AdminRepository, Depends(get_admin_repository)],
    suspicious_activity_repository: Annotated[
        SuspiciousActivityRepository, Depends(get_suspicious_activity_repository)
    ],
    repository_coordinator: Annotated[
        MultiRepositoryWorkCoordinator, Depends(get_repository_work_coordinator)
    ],
    admin_session_manager: Annotated[
        AdminSessionManager, Depends(get_admin_session_manager)
    ],
    link_builder: Annotated[
        HypermediaLinkBuilder, Depends(get_hypermedia_link_builder)
    ],
) -> JSONResponse:
    """
    Refresh an admin's session and enforce a maximum number of times
    a session can be refreshed before requiring reauthentication
    """
    if admin_session.iteration >= config.ADMIN.MAX_SESSION_ITERATIONS:
        raise EnrichedHTTPException(
            409,
            " ".join(
                (
                    "Maximum session reiterations reached,",
                    "please reauthenticate to be",
                    "assigned a fresh session",
                )
            ),
            hypermedia=login_hypermedia(link_builder, admin=True),
        )
    if not hmac.compare_digest(
        admin_session.revival_digest, refresh_model.refresh_digest
    ):
        await report_suspicious_activity(
            config,
            admin_session.admin_id,
            "Invalid session revival digest",
            suspicious_activity_repository,
            admin_repository,
            repository_coordinator,
            admin_session_manager,
        )
        raise EnrichedHTTPException(
            403,
            "Invalid revival digest provided",
            hypermedia=login_hypermedia(link_builder, admin=True),
        )

    #   # Early exit
    await raise_on_admin_forbidden_status(admin_session_manager, admin_session.admin_id)

    admin: AdminPublicResult | None = await admin_repository.get_admin(
        admin_session.admin_id
    )
    if not admin:
        raise

    # Should never happen thanks to cache write-back policy
    # but just in case it does, we terminate the existing session
    if admin.locked or admin.time_deleted is not None:
        await admin_session_manager.terminate_session_via_object(admin_session)
        if admin.locked:
            status_code: int = 403
            err_msg: str = f"Admin (ID: {admin_session.admin_id}) is locked"
        else:
            status_code: int = 409
            err_msg: str = f"Admin (ID: {admin_session.admin_id}) has been deleted"
        raise HTTPException(status_code, err_msg)

    session_token, revival_digest = await admin_session_manager.refresh_session(
        admin_session
    )

    return EnrichedJSONResponse(
        {"session_token": session_token, "revival_digest": revival_digest},
        hypermedia_data=admin_session_hypermedia(link_builder),
    )


@ADMIN.patch("/logout")
async def admin_logout(
    admin_session: Annotated[AdminSession, Depends(get_admin_session)],
    admin_session_manager: Annotated[
        AdminSessionManager, Depends(get_admin_session_manager)
    ],
) -> JSONResponse:
    await admin_session_manager.terminate_session_via_object(admin_session)
    return JSONResponse({"message": "Logout successful"})


@ADMIN.post("/locks/lock")
async def admin_lock(
    _admin_session: Annotated[
        AdminSession, Depends(require_permissions(Permission.LOCK_ADMIN))
    ],
    identification_model: AdminIdentificationModel,
    admin_repository: Annotated[AdminRepository, Depends(get_admin_repository)],
    admin_session_manager: Annotated[
        AdminSessionManager, Depends(get_admin_session_manager)
    ],
    link_builder: Annotated[
        HypermediaLinkBuilder, Depends(get_hypermedia_link_builder)
    ],
) -> JSONResponse:
    """Lock a staff admin's account"""
    admin: AdminPublicResult | None = await admin_repository.get_admin_by_username(
        identification_model.username
    )

    if not admin:
        raise HTTPException(
            404, f"Admin {identification_model.username} could not be found"
        )
    if admin.locked:
        raise EnrichedHTTPException(
            409,
            "Admin account is already locked",
            hypermedia=admin_lock_hypermedia(link_builder, locked=True),
        )

    await raise_on_admin_forbidden_status(admin_session_manager, admin.id)

    try:
        await admin_session_manager.terminate_admin_session(
            admin.id, status_bits=ForbiddenStatus.LOCKED
        )
    except Exception as e:
        raise HTTPException(
            500, f"Failed to lock admin {admin.username} (ID: {admin.id})"
        ) from e

    # Optimistically lock
    try:
        await admin_repository.set_admin_locked(admin.id, True)
    except SQLAlchemyError:
        pass

    try:
        if (
            existing_session
            := await admin_session_manager.get_admin_session_via_admin_id(admin.id)
        ):
            await admin_session_manager.terminate_session_via_object(existing_session)
    except RedisError:
        raise HTTPException(
            500, f"Failed to delete active session for locked admin: {admin.username}"
        )
    return JSONResponse({"message": "Admin locked succesfully"})


@ADMIN.delete("/locks/unlock")
async def admin_unlock(
    _admin_session: Annotated[
        AdminSession, Depends(require_permissions(Permission.UNLOCK_ADMIN))
    ],
    identification_model: AdminIdentificationModel,
    admin_repository: Annotated[AdminRepository, Depends(get_admin_repository)],
    link_builder: Annotated[
        HypermediaLinkBuilder, Depends(get_hypermedia_link_builder)
    ],
    admin_session_manager: Annotated[
        AdminSessionManager, Depends(get_admin_session_manager)
    ],
) -> JSONResponse:
    """Unlock a staff admin's account"""
    admin: AdminPublicResult | None = await admin_repository.get_admin_by_username(
        identification_model.username
    )

    if not admin:
        raise HTTPException(
            404, f"Admin {identification_model.username} could not be found"
        )
    if not admin.locked:
        raise EnrichedHTTPException(
            409,
            "Admin account is already unlocked",
            hypermedia=admin_lock_hypermedia(link_builder, locked=False),
        )

    admin_status = await admin_session_manager.get_admin_forbidden_status(admin.id) or 0
    if admin_status & ForbiddenStatus.DELETED:
        raise AdminPendingDeletionError(
            f"Admin {admin.username} is queued for deletion"
        )

    await admin_session_manager.mark_admin_unlocked(admin.id)

    # Optimistically set as unlocked
    try:
        await admin_repository.set_admin_locked(admin.id, False)
    except SQLAlchemyError:
        raise HTTPException(
            500, f"Failed to unlock admin {admin.username} (ID: {admin.id})"
        )

    return JSONResponse({"message": "Admin unlocked succesfully"})


@ADMIN.post("/")
async def create_admin(
    admin_model: AdminAuthenticationModel,
    admin_session: Annotated[
        AdminSession, Depends(require_permissions(Permission.CREATE_ADMIN))
    ],
    admin_repository: Annotated[AdminRepository, Depends(get_admin_repository)],
) -> JSONResponse:
    try:
        existing_admin: (
            AdminPublicResult | None
        ) = await admin_repository.get_admin_by_username(admin_model.identity)
    except SQLAlchemyError:
        generic_database_fetch_exception()
    if existing_admin:
        raise HTTPException(
            409, f"Admin with username {admin_model.identity} already exists"
        )

    pw_hash: Final[bytes] = bcrypt_hash_password(admin_model.password)
    try:
        admin: AdminPublicResult = await admin_repository.create_admin(
            username=admin_model.identity,
            password_hash=pw_hash,
            role=AdminRole.STAFF,
            creation_author=admin_session.admin_id,
            returning=True,
        )
    except SQLAlchemyError as e:
        raise HTTPException(500, "Failed to create a new admin") from e

    return JSONResponse({"message": "Admin created", "admin": json_repr(admin)}, 202)
