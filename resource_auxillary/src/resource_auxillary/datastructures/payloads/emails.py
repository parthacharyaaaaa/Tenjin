from typing import Annotated

from pydantic import Field
from pydantic.main import BaseModel

from resource_auxillary.datastructures.payloads._utils import string_whitespace_remover
from resource_auxillary.datastructures.payloads.annotations import (
    email_annotation,
    utc_datetime_annotation,
)


class BaseUserEmailPayload(BaseModel):
    recipient: email_annotation
    sender: email_annotation


class UserRecoveryEmailPayload(BaseUserEmailPayload):
    username: Annotated[str, Field(min_length=1), string_whitespace_remover]
    time_of_request: utc_datetime_annotation
    url_token: Annotated[str, Field(min_length=1), string_whitespace_remover]


class UserDeletionEmailPayload(BaseUserEmailPayload):
    username: Annotated[str, Field(min_length=1), string_whitespace_remover]
    time_of_request: utc_datetime_annotation


class UserRegistrationEmailPayload(BaseUserEmailPayload):
    username: str
    profile_url: str
