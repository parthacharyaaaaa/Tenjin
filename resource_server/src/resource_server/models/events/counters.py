from typing import Literal

from resource_auxillary.events import DatabaseCounterUpdate
from resource_auxillary.strings import EventName

from resource_server.models.events.registry import EVENT_COUNTER_UPDATE_DATA_MAPPING
from resource_server.models.events.typing import t_counter_update_data


def prepare_post_save_counter_update(
    post_primary_key: int,
    post_author_primary_key: int,
    event_type: Literal[EventName.POST_SAVE, EventName.POST_UNSAVE],
) -> tuple[DatabaseCounterUpdate, ...]:
    event_data: t_counter_update_data = EVENT_COUNTER_UPDATE_DATA_MAPPING[event_type]
    return (
        DatabaseCounterUpdate(
            relation_name=event_data[0].relation_name,
            primary_key=post_primary_key,
            delta=event_data[0].delta,
            field_name=event_data[0].counter_field_name,
        ),
        DatabaseCounterUpdate(
            relation_name=event_data[0].relation_name,
            primary_key=post_author_primary_key,
            delta=event_data[1].delta,
            field_name=event_data[1].counter_field_name,
        ),
    )


def prepare_entity_report_update(
    entity_primary_key: int,
    event_type: Literal[EventName.POST_REPORT, EventName.COMMENT_REPORT],
) -> tuple[DatabaseCounterUpdate, ...]:
    event_data: t_counter_update_data = EVENT_COUNTER_UPDATE_DATA_MAPPING[event_type]
    return (
        DatabaseCounterUpdate(
            primary_key=entity_primary_key,
            relation_name=event_data[0].relation_name,
            delta=event_data[0].delta,
            field_name=event_data[0].counter_field_name,
        ),
    )


def prepare_entity_existence_update(
    created_entity_primary_key: int,
    entity_creator_primary_key: int,
    event_type: Literal[
        EventName.POST_CREATE,
        EventName.POST_DELETE,
        EventName.COMMENT_CREATE,
        EventName.COMMENT_DELETE,
    ],
) -> tuple[DatabaseCounterUpdate, ...]:
    event_data: t_counter_update_data = EVENT_COUNTER_UPDATE_DATA_MAPPING[event_type]
    return (
        DatabaseCounterUpdate(
            relation_name=event_data[0].relation_name,
            primary_key=created_entity_primary_key,
            delta=event_data[0].delta,
            field_name=event_data[0].counter_field_name,
        ),
        DatabaseCounterUpdate(
            relation_name=event_data[0].relation_name,
            primary_key=entity_creator_primary_key,
            delta=event_data[1].delta,
            field_name=event_data[1].counter_field_name,
        ),
    )


def prepare_forum_subscription_counter_update(
    forum_primary_key: int,
    forum_creator_primary_key: int,
    event_type: Literal[EventName.FORUM_SUB, EventName.FORUM_UNSUB],
) -> tuple[DatabaseCounterUpdate, ...]:
    event_data: t_counter_update_data = EVENT_COUNTER_UPDATE_DATA_MAPPING[event_type]
    return (
        DatabaseCounterUpdate(
            relation_name=event_data[0].relation_name,
            primary_key=forum_primary_key,
            delta=event_data[0].delta,
            field_name=event_data[0].counter_field_name,
        ),
        DatabaseCounterUpdate(
            relation_name=event_data[0].relation_name,
            primary_key=forum_creator_primary_key,
            delta=event_data[1].delta,
            field_name=event_data[1].counter_field_name,
        ),
    )


def prepare_anime_subscription_counter_update(
    anime_primary_key: int,
    event_type: Literal[EventName.ANIME_SUB, EventName.ANIME_UNSUB],
) -> tuple[DatabaseCounterUpdate, ...]:
    event_data: t_counter_update_data = EVENT_COUNTER_UPDATE_DATA_MAPPING[event_type]
    return (
        DatabaseCounterUpdate(
            relation_name=event_data[0].relation_name,
            primary_key=anime_primary_key,
            delta=event_data[0].delta,
            field_name=event_data[0].counter_field_name,
        ),
    )


def prepare_vote_counter_update(
    voted_entity_primary_key: int,
    voted_entity_author_primary_key: int,
    delta: int,
    event_type: Literal[
        EventName.POST_VOTE,
        EventName.POST_UNVOTE,
        EventName.COMMENT_VOTE,
        EventName.COMMENT_UNVOTE,
    ],
) -> tuple[DatabaseCounterUpdate, ...]:
    event_data: t_counter_update_data = EVENT_COUNTER_UPDATE_DATA_MAPPING[event_type]
    return (
        DatabaseCounterUpdate(
            relation_name=event_data[0].relation_name,
            primary_key=voted_entity_primary_key,
            delta=delta,
            field_name=event_data[0].counter_field_name,
        ),
        DatabaseCounterUpdate(
            relation_name=event_data[0].relation_name,
            primary_key=voted_entity_author_primary_key,
            delta=delta,
            field_name=event_data[1].counter_field_name,
        ),
    )
