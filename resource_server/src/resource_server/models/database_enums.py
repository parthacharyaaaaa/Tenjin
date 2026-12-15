from enum import StrEnum

from resource_auxillary.models.events.enums import InboxErrorType, InboxEventSubType
from resource_auxillary.strings import SECOND_CLASS_EVENTS, EventName
from sqlalchemy.dialects.postgresql import ENUM

# from resource_auxillary.datastructures.database import SideEffectType


def _str_enum_values_callable(x: type[StrEnum]):
    return [i.value for i in x]


class AdminRoles(StrEnum):
    ADMIN = "ADMIN"
    SUPER = "SUPER"
    OWNER = "OWNER"


class ReportTags(StrEnum):
    SPAM = "SPAM"
    HARASSMENT = "HARASSMENT"
    HATE = "HATE"
    VIOLENCE = "VIOLENCE"
    OTHER = "OTHER"


ADMIN_ROLES = ENUM(
    AdminRoles,
    values_callable=_str_enum_values_callable,
    name="ADMIN_ROLES",
    create_type=True,
)

REPORT_TAGS = ENUM(
    ReportTags,
    values_callable=_str_enum_values_callable,
    name="REPORT_TAGS",
    create_type=True,
)

INBOX_ERROR_TYPE = ENUM(
    InboxErrorType,
    values_callable=_str_enum_values_callable,
    name="INBOX_ERROR_TYPES",
    create_type=True,
)

EVENT_NAME = ENUM(
    *(i.value for i in EventName if i not in SECOND_CLASS_EVENTS),
    name=EventName.__NAME__,
    create_type=True,
)

INBOX_EVENT_SUBTYPE = ENUM(
    InboxEventSubType,
    values_callable=_str_enum_values_callable,
    name="inbox_event_sub_type",
    create_type=True,
)
