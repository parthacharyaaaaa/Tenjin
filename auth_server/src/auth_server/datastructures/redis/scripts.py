from typing import Final

from auth_server.datastructures.redis.script_utilities import (
    format_check_argv_int_pair_template,
    format_check_argv_length,
    format_hash_value_bitwise_or_template,
)
from auth_server.datastructures.redis.sentinels import ADMIN_ID_NULL_SENTINEL

CONDITIONAL_HASH_ENTRY_EVICTION_SCRIPT: Final[str] = f"""
    {format_check_argv_length("Expected admin_id/timestamp pairs")}
    {format_check_argv_int_pair_template("Invalid timestamp")}
    local deleted = 0
    for index = 1, #ARGV, 2 do
        local current = redis.call("HGET", KEYS[1], ARGV[index])
        if current then
            local numeric_value = tonumber(current)
            if numeric_value and numeric_value <= tonumber(ARGV[index + 1]) then
                deleted = deleted + redis.call("HDEL", KEYS[1], ARGV[index])
            end
        end
    end
    return deleted
"""


HASH_VALUES_BITWISE_OR_SCRIPT: Final[str] = f"""
    {format_check_argv_length("Expected hash-key/bits pairs")}
    {format_check_argv_int_pair_template("Invalid hash values")}
    {
    format_hash_value_bitwise_or_template(
        status_hashmap_key_index=1, admin_id_argv_index=1, status_flags_argv_index=2
    )
}
    return true
"""

### SPECS
## KEYS:
# session_id,
# admin_session_reverse_hashmap,
# last_auth_records_hashmap,
# (optional) status_bits_hashmap
## ARGV:
# admin_id
# last-auth timestamp
# (optional) status_bits
ADMIN_SESSION_TERMINATION_SCRIPT: Final[str] = f"""
    -- Check for optionally-provided status bits
    if #KEYS == 4 then
        if #ARGV ~= 3 then
            return redis.error_reply("Mismatch in keys and args lists lengths")
        elif KEYS[2] == {ADMIN_ID_NULL_SENTINEL} then
            return redis.error_reply("Received status bits but no admin ID")
        end

        ARGV[3] = tonumber(ARGV[3]) -- in-place mutation for later usage
        if not ARGV[3] then
            return redis.error_reply("Non-numeric status bits supplied")
        end
    end

    local existing_session = redis.call("HGET", KEYS[1], ARGV[1])
    if existing_session then
        redis.call("DEL", KEYS[1])              -- session
        if KEYS[2] ~= {ADMIN_ID_NULL_SENTINEL} then     -- admin_id supplied
            redis.call("HDEL", KEYS[2], ARGV[1])    -- admin-session reverse-hashmap
            redis.call("HSET", KEYS[3], ARGV[1], ARGV[2])    -- Update last-auth timestamps hashmap
        end
    end
    -- status bits, should be set regardless of session existence if provided
    if #ARGV == 3 then
        {
    format_hash_value_bitwise_or_template(
        status_hashmap_key_index=4, admin_id_argv_index=1, status_flags_argv_index=3
    )
}
    end
    return true
"""  # nosec B608
