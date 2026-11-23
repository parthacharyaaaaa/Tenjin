from typing import Final

from auth_server.datastructures.redis.script_utilities import (
    format_check_argv_int_pair_template,
    format_check_argv_length,
    format_hash_value_bitwise_or_template,
)
from auth_server.datastructures.redis.sentinels import (
    ADMIN_ID_NULL_SENTINEL,
    SESSION_ID_NULL_SENTINEL,
)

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
## Usage:
# Terminate an active session (if found) and update status bits for an admin
## KEYS:
# session_name or equivalent null-sentinel
# admin_session_reverse_hashmap,
# last_auth_records_hashmap,
# (optional) status_bits_hashmap
## ARGV:
# session_prefix
# separator
# admin_id
# last-auth timestamp
# (optional) status_bits
ADMIN_ID_BASED_ADMIN_SESSION_TERMINATION_SCRIPT: Final[str] = f"""
    if not (ARGV[3] == {ADMIN_ID_NULL_SENTINEL} or KEYS[1] == {
    SESSION_ID_NULL_SENTINEL
}) then
        return redis.error_reply("Must provide atleast session name or admin ID")
    end

    if KEYS[1] == {SESSION_ID_NULL_SENTINEL} then
        KEYS[1] = redis.call("HGET", KEYS[2], ARGV[3])
        if KEYS[1] then     -- session found via reverse mapping
            KEYS[1] = table.concat({{ARGV[1], KEYS[1]}}, ARGV[2])    -- normalize to session_name
        end
    end

    if KEYS[1] then
        redis.call("DEL", KEYS[1])                      -- session
        redis.call("HDEL", KEYS[2], ARGV[3])            -- admin-session reverse-hashmap
        redis.call("HSET", KEYS[3], ARGV[3], ARGV[4])   -- Update last-auth timestamps hashmap
    end
    -- status bits, should be set regardless of session existence if provided
    if #ARGV == 5 then
        {
    format_hash_value_bitwise_or_template(
        status_hashmap_key_index=4, admin_id_argv_index=3, status_flags_argv_index=5
    )
}
    end
    return true
"""  # nosec B608

## SPECS
## KEYS:
# status_bits_hashmap_name
## ARGV:
# admin_id
# lock bit
# set_unlocked bit
ADMIN_MARK_STATUS_UNLOCKED_SCRIPT: Final[str] = """
local current = redis.call("HGET", KEYS[1], ARGV[1])
if current == nil:
    current = 0
end

local numeric_value = tonumber(current)
if not numeric_value then
    return redis.error_reply("Non-numeric value found for expected value")
end

local status_bits = current & ~ARGV[2]      # clear lock_bit
status_bits = status_bits | ARGV[3]         # add set_unlock bit
redis.call("HSET", KEYS[1], status_bits)
return true
"""
