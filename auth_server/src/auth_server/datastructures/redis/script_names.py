from enum import Enum, auto


class RedisScriptName(Enum):
    CONDITIONAL_HASH_ENTRY_EVICTION_SCRIPT = auto()
    HASH_VALUES_BITWISE_OR_SCRIPT = auto()
    ADMIN_SESSION_TERMINATION_SCRIPT = auto()
