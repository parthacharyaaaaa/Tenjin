from dataclasses import asdict

from resource_server.models.events.data_classes import PreparedDownstreamDeletionData
from resource_server.models.events.registry import (
    EVENT_DOWNSTREAM_DELETION_DATA_MAPPING,
)
from resource_server.models.events.typing import (
    t_deletion_events,
    t_downstream_deletion_data,
)


def prepare_downstream_deletion_events(
    event_type: t_deletion_events, deleted_entity_primary_key: int
) -> tuple[PreparedDownstreamDeletionData, ...]:
    downstream_data: t_downstream_deletion_data = (
        EVENT_DOWNSTREAM_DELETION_DATA_MAPPING[event_type]
    )
    return tuple(
        PreparedDownstreamDeletionData(
            parent_relation_primary_key=deleted_entity_primary_key, **asdict(i)
        )
        for i in downstream_data
    )
