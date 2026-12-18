from types import MappingProxyType
from typing import Literal, Protocol

from resource_auxillary.events import CounterUpdate
from resource_auxillary.strings import EventName

from resource_server.models.database import Comment, Forum, Post, User
from resource_server.models.events.data_classes import (
    CounterUpdateData,
    DownstreamDeletionData,
    EmailData,
)


class CounterUpdateDerivationFunction(Protocol):
    def __call__(self, *args, **kwargs) -> tuple[CounterUpdate, ...]: ...


class SupportsTableName(Protocol):
    @property
    def __tablename__(self) -> str: ...


type t_counter_update_data = tuple[CounterUpdateData, ...]
type t_event_counter_update_data_mapping_type = MappingProxyType[
    EventName, t_counter_update_data
]
type t_downstream_deletion_data = tuple[DownstreamDeletionData, ...]
type t_downstream_deletion_data_mapping_type = MappingProxyType[
    EventName, t_downstream_deletion_data
]
type t_event_email_data_mapping = MappingProxyType[EventName, tuple[EmailData, ...]]

type t_deletable_entity = Post | User | Comment | Forum
type t_deletable_parent_entity = Post | User | Forum
type t_deletion_events = Literal[
    EventName.POST_DELETE, EventName.FORUM_DELETE, EventName.USER_CLEANUP
]
