from typing import Literal

from resource_auxillary.events import CounterUpdate
from resource_auxillary.strings import EventName

from resource_server.models.events.registry import EVENT_COUNTER_UPDATE_DATA_MAPPING
from resource_server.models.events.typing import t_counter_update_data
from resource_server.models.events.utils import (
    derive_sqla_instrumented_attribute_column_name,
)


def prepare_post_save_counter_update(
    post_cache_key: str,
    post_author_cache_key: str,
    event_type: Literal[EventName.POST_SAVE, EventName.POST_UNSAVE],
) -> tuple[CounterUpdate, ...]:
    event_data: t_counter_update_data = EVENT_COUNTER_UPDATE_DATA_MAPPING[event_type]
    return (
        CounterUpdate(
            cache_key=post_cache_key,
            delta=event_data[0][1],
            field_name=derive_sqla_instrumented_attribute_column_name(event_data[0][0]),
        ),
        CounterUpdate(
            cache_key=post_author_cache_key,
            delta=event_data[1][1],
            field_name=derive_sqla_instrumented_attribute_column_name(event_data[1][0]),
        ),
    )


def prepare_entity_report_update(
    entity_cache_key: str,
    event_type: Literal[EventName.POST_REPORT, EventName.COMMENT_REPORT],
) -> tuple[CounterUpdate, ...]:
    event_data: t_counter_update_data = EVENT_COUNTER_UPDATE_DATA_MAPPING[event_type]
    return (
        CounterUpdate(
            cache_key=entity_cache_key,
            delta=event_data[0][1],
            field_name=derive_sqla_instrumented_attribute_column_name(event_data[0][0]),
        ),
    )


def prepare_entity_existence_update(
    created_entity_cache_key: str,
    entity_creator_cache_key: str,
    event_type: Literal[
        EventName.POST_CREATE,
        EventName.POST_DELETE,
        EventName.COMMENT_CREATE,
        EventName.COMMENT_DELETE,
    ],
) -> tuple[CounterUpdate, ...]:
    event_data: t_counter_update_data = EVENT_COUNTER_UPDATE_DATA_MAPPING[event_type]
    return (
        CounterUpdate(
            cache_key=created_entity_cache_key,
            delta=event_data[0][1],
            field_name=derive_sqla_instrumented_attribute_column_name(event_data[0][0]),
        ),
        CounterUpdate(
            cache_key=entity_creator_cache_key,
            delta=event_data[1][1],
            field_name=derive_sqla_instrumented_attribute_column_name(event_data[1][0]),
        ),
    )


def prepare_forum_subscription_counter_update(
    forum_cache_key: str,
    forum_creator_cache_key: str,
    event_type: Literal[EventName.FORUM_SUB, EventName.FORUM_UNSUB],
) -> tuple[CounterUpdate, ...]:
    event_data: t_counter_update_data = EVENT_COUNTER_UPDATE_DATA_MAPPING[event_type]
    return (
        CounterUpdate(
            cache_key=forum_cache_key,
            delta=event_data[0][1],
            field_name=derive_sqla_instrumented_attribute_column_name(event_data[0][0]),
        ),
        CounterUpdate(
            cache_key=forum_creator_cache_key,
            delta=event_data[1][1],
            field_name=derive_sqla_instrumented_attribute_column_name(event_data[1][0]),
        ),
    )


def prepare_anime_subscription_counter_update(
    anime_cache_key: str,
    event_type: Literal[EventName.FORUM_SUB, EventName.FORUM_UNSUB],
) -> tuple[CounterUpdate, ...]:
    event_data: t_counter_update_data = EVENT_COUNTER_UPDATE_DATA_MAPPING[event_type]
    return (
        CounterUpdate(
            cache_key=anime_cache_key,
            delta=event_data[0][1],
            field_name=derive_sqla_instrumented_attribute_column_name(event_data[0][0]),
        ),
    )


def prepare_vote_counter_update(
    voted_entity_cache_key: str,
    voted_entity_author_cache_key: str,
    delta: int,
    event_type: Literal[
        EventName.POST_VOTE,
        EventName.POST_UNVOTE,
        EventName.COMMENT_VOTE,
        EventName.COMMENT_UNVOTE,
    ],
) -> tuple[CounterUpdate, ...]:
    event_data: t_counter_update_data = EVENT_COUNTER_UPDATE_DATA_MAPPING[event_type]
    return (
        CounterUpdate(
            cache_key=voted_entity_cache_key,
            delta=delta,
            field_name=derive_sqla_instrumented_attribute_column_name(event_data[0][0]),
        ),
        CounterUpdate(
            cache_key=voted_entity_author_cache_key,
            delta=delta,
            field_name=derive_sqla_instrumented_attribute_column_name(event_data[1][0]),
        ),
    )
