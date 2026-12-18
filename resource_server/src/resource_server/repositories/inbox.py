from typing import Final, Literal, overload

from resource_auxillary.events import (
    DatabaseCounterUpdate,
    DownstreamDeletion,
    EmailDispatch,
    Event,
)
from resource_auxillary.models.events.registry import SUBEVENT_TYPE_MAPPING
from sqlalchemy.sql.expression import insert

from resource_server.models.database import EventDelivery, InboxEvent
from resource_server.repositories.domain import AbstractResourceWorkRepository


class InboxRepository(AbstractResourceWorkRepository):
    @overload
    async def insert_event(
        self,
        event: Event,
        *side_effects: DatabaseCounterUpdate | DownstreamDeletion | EmailDispatch,
        return_event_id: Literal[True],
    ) -> int: ...

    @overload
    async def insert_event(
        self,
        event: Event,
        *side_effects: DatabaseCounterUpdate | DownstreamDeletion | EmailDispatch,
        return_event_id: Literal[False] = False,
    ) -> None: ...

    async def insert_event(
        self,
        event: Event,
        *side_effects: DatabaseCounterUpdate | DownstreamDeletion | EmailDispatch,
        return_event_id: bool = False,
    ) -> int | None:
        async with self._work_scoped_session() as session:
            message_id: Final[int] = (
                await session.execute(
                    insert(InboxEvent)
                    .values(
                        event_type=event.name,
                        payload=event.payload,
                        added_at=event.creation_time,
                    )
                    .returning(InboxEvent.message_id)
                )
            ).scalar_one()

            for side_effect in side_effects:
                await session.execute(
                    insert(EventDelivery).values(
                        message_id=message_id,
                        subscriber_type=SUBEVENT_TYPE_MAPPING[type(side_effect)],
                    )
                )
            await session.commit()

        if return_event_id:
            return message_id
