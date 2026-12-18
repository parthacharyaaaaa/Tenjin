from typing import Final

from auxillary.data_structures.enriched.hypermedia import HypermediaResponseSequence
from auxillary.data_structures.enriched.response import EnrichedJSONResponse
from fastapi import APIRouter
from fastapi.responses import JSONResponse

from resource_server.depedencies.annotations import (
    hypermedia_link_builder_dependency_injection,
    receipt_time_dependency_injection,
    user_repository_dependency_injection,
)
from resource_server.depedencies.local import (
    get_genres,
)
from resource_server.models.database import Genre
from resource_server.models.requests import UserTicketModel

MISC: Final[APIRouter] = APIRouter()


@MISC.get("/genres")
async def get_anime_genres(
    link_builder: hypermedia_link_builder_dependency_injection,
) -> EnrichedJSONResponse:
    genres: list[Genre] = await get_genres()

    return EnrichedJSONResponse(
        {g.name_: g.id_ for g in genres},
        hypermedia_data=HypermediaResponseSequence(
            links=[
                link_builder.link_self(),
                link_builder.link("get_animes", "animes"),
            ]
        ),
        hypermedia_links_key="_links",
    )


@MISC.post("/tickets")
async def issue_ticket(
    request_model: UserTicketModel,
    time_raised: receipt_time_dependency_injection,
    user_repo: user_repository_dependency_injection,
    # inbox_repo: inbox_repository_dependency_injection,
    # work_coordinator: work_coordinator_dependency_injection,
) -> JSONResponse:
    await user_repo.create_user_ticket(
        request_model.email, request_model.description, time_raised
    )
    # async with work_coordinator.external_work_context(user_repo, inbox_repo):
    # event: Event = Event(
    #     name=EventName.USER_TICKET,
    #     payload=UserTicket(
    #         email=request_model.email,
    #         time_raised=time_raised,
    #         description=request_model.description,
    #     ),
    # )
    return JSONResponse(
        {
            "message": "Your report has been recorded",
            "email": request_model.email,
            "time": time_raised,
        },
        202,
    )
