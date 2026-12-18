from datetime import datetime

from resource_auxillary.datastructures.payloads.emails import (
    UserDeletionEmailPayload,
    UserRecoveryEmailPayload,
    UserRegistrationEmailPayload,
)
from resource_auxillary.events import EmailDispatch


def prepare_user_registration_event_email(
    sender_email: str, user_email: str, username: str, profile_url: str
) -> tuple[EmailDispatch, ...]:
    payload: UserRegistrationEmailPayload = UserRegistrationEmailPayload(
        username=username, profile_url=profile_url
    )
    return (
        EmailDispatch(
            sender=sender_email,
            receiver=user_email,
            body_parameters=payload.model_dump(),
        ),
    )


def prepare_user_deletion_event_email(
    sender_email: str, user_email: str, username: str, request_time: datetime
) -> tuple[EmailDispatch, ...]:
    payload: UserDeletionEmailPayload = UserDeletionEmailPayload(
        username=username, time_of_request=request_time
    )
    return (
        EmailDispatch(
            sender=sender_email,
            receiver=user_email,
            body_parameters=payload.model_dump(),
        ),
    )


def prepare_user_password_recovery_event_email(
    sender_email: str,
    user_email: str,
    username: str,
    request_time: datetime,
    url_token: str,
) -> tuple[EmailDispatch, ...]:
    payload: UserRecoveryEmailPayload = UserRecoveryEmailPayload(
        username=username, time_of_request=request_time, url_token=url_token
    )
    return (
        EmailDispatch(
            sender=sender_email,
            receiver=user_email,
            body_parameters=payload.model_dump(),
        ),
    )
