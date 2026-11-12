from typing import Final

from auth_server.datastructures.redis.script_utilities import (
    format_check_argv_int_pair_template,
    format_check_argv_length,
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
    local current = redis.call("HGET", KEYS[1], ARGV[1])
    if current then
        local numeric_value = tonumber(current)
        if not numeric_value then
            return redis.error_reply("Non-numeric value found for expected value")
        end
        redis.call("HSET", KEYS[1], ARGV[2] | numeric_value)
    else:
        redis.call("HSET", KEYS[1], ARGV[2])
    end
    return true
"""
