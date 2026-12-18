from datetime import datetime
from typing import Annotated

from pydantic import Field

from resource_auxillary.datastructures.payloads._utils import (
    datetime_utc_normalizer,
    string_whitespace_remover,
)
from resource_auxillary.datastructures.payloads.constants import (
    EMAIL_MAX_LENGTH,
    EMAIL_MIN_LENGTH,
)

email_annotation = Annotated[
    str,
    Field(max_length=EMAIL_MAX_LENGTH, min_length=EMAIL_MIN_LENGTH),
    string_whitespace_remover,
]
utc_datetime_annotation = Annotated[datetime, datetime_utc_normalizer]
