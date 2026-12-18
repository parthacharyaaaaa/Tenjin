from contextlib import asynccontextmanager
from typing import AsyncGenerator, Final

from auxillary.data_structures.enriched.exceptions import EnrichedHTTPException
from auxillary.utils import generic_error_handler
from fastapi import FastAPI

from resource_server.config.app_config import AppConfig
from resource_server.depedencies.local import (
    get_app_config,
    get_key_manager,
    get_script_registry,
)
from resource_server.routers import ROUTER_PREFIXES, t_route_prefixes
from resource_server.subsystems.key_manager import KeyManager


def register_routers(
    app: FastAPI,
    api_prefixes: t_route_prefixes,
    common_prefix: str = "",
) -> None:
    for router, url_prefixes in api_prefixes:
        app.include_router(
            router, prefix="/".join((common_prefix, *[u.value for u in url_prefixes]))
        )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    app.add_exception_handler(EnrichedHTTPException, generic_error_handler)
    app.add_exception_handler(Exception, generic_error_handler)

    app_config: Final[AppConfig] = get_app_config()

    register_routers(
        app, ROUTER_PREFIXES, common_prefix=app_config.CORE.APPLICATION_ROOT
    )

    # Initialize Lua scripts with Redis server through DI function
    get_script_registry()

    key_manager: Final[KeyManager] = get_key_manager()
    await key_manager.update_local_mapping()
    if not key_manager.current_mapping:
        await key_manager.hard_update_jwks()
    key_manager.start_monitoring_tasks()
    yield
    await key_manager.stop_monitoring_tasks()
