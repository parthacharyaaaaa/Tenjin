from types import MappingProxyType
from typing import Final

from auth_server.datastructures.redis.script_names import RedisScriptName
from auth_server.datastructures.redis.scripts import (
    ADMIN_SESSION_TERMINATION_SCRIPT,
    CONDITIONAL_HASH_ENTRY_EVICTION_SCRIPT,
    HASH_VALUES_BITWISE_OR_SCRIPT,
)

RAW_SCRIPT_REGISTRY: Final[MappingProxyType[RedisScriptName, str]] = MappingProxyType(
    {
        RedisScriptName.CONDITIONAL_HASH_ENTRY_EVICTION_SCRIPT: CONDITIONAL_HASH_ENTRY_EVICTION_SCRIPT,
        RedisScriptName.HASH_VALUES_BITWISE_OR_SCRIPT: HASH_VALUES_BITWISE_OR_SCRIPT,
        RedisScriptName.ADMIN_SESSION_TERMINATION_SCRIPT: ADMIN_SESSION_TERMINATION_SCRIPT,
    }
)
