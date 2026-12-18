from types import MappingProxyType
from typing import Final

from pydantic.main import BaseModel

from resource_auxillary.events import (
    DatabaseCounterUpdate,
    DownstreamDeletion,
    EmailDispatch,
)
from resource_auxillary.models.events.enums import InboxEventSubType

SUBEVENT_TYPE_MAPPING: Final[MappingProxyType[type[BaseModel], InboxEventSubType]] = (
    MappingProxyType(
        {
            DatabaseCounterUpdate: InboxEventSubType.DATABASE_COUNTER_UPDATE,
            DownstreamDeletion: InboxEventSubType.DOWNSTREAM_DELETION,
            EmailDispatch: InboxEventSubType.EMAIL_DISPATCH,
        }
    )
)
