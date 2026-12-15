from types import MappingProxyType
from typing import Protocol

from resource_auxillary.events import CounterUpdate
from resource_auxillary.strings import EventName
from sqlalchemy.orm import InstrumentedAttribute

type t_counter_update_data = tuple[tuple[InstrumentedAttribute[int], int], ...]
type t_event_counter_update_data_mapping_type = MappingProxyType[
    EventName, t_counter_update_data
]


class CounterUpdateDerivationFunction(Protocol):
    def __call__(self, *args, **kwargs) -> tuple[CounterUpdate, ...]: ...
