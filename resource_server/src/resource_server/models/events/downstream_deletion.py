from resource_auxillary.events import DownstreamDeletion

from resource_server.models.events.registry import (
    EVENT_DOWNSTREAM_DELETION_DATA_MAPPING,
)
from resource_server.models.events.typing import (
    t_deletion_events,
    t_downstream_deletion_data,
)


def prepare_downstream_deletion_events(
    event_type: t_deletion_events, deleted_entity_primary_key: int
) -> tuple[DownstreamDeletion, ...]:
    downstream_data: t_downstream_deletion_data = (
        EVENT_DOWNSTREAM_DELETION_DATA_MAPPING[event_type]
    )
    return tuple(
        DownstreamDeletion(
            parent_primary_key=deleted_entity_primary_key,
            parent_relation_name=i.parent_relation_name,
            parent_relation_referred_column=i.parent_relation_referred_column,
            orphaned_relation_name=i.orphaned_relation_name,
            orphaned_relation_referral_column=i.orphaned_relation_referral_column,
        )
        for i in downstream_data
    )
