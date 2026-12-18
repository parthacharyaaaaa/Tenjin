from types import MappingProxyType
from typing import Final

from resource_server.scripts.lua.cache import FETCH_AND_PROMOTE_SCRIPT
from resource_server.scripts.lua.names import CacheScriptName

RAW_SCRIPT_REGISTRY: Final[MappingProxyType[CacheScriptName, str]] = MappingProxyType(
    {CacheScriptName.FETCH_AND_PROMOTE: FETCH_AND_PROMOTE_SCRIPT}
)
