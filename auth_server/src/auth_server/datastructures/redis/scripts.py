from typing import Final, LiteralString

from auth_server.datastructures.redis.script_utilities import (
    format_check_argv_int_pair_template,
    format_check_argv_length,
    format_hash_value_bitwise_or_template,
    format_timestamp_conditional_hset_template,
)
from auth_server.datastructures.redis.sentinels import (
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

CONDITIONAL_DELETION_TIMESSTAMPS_HASH_ENTRY_EVICTION_SCRIPT: Final[str] = f"""
    {format_check_argv_length("Expected admin_id/timestamp pairs")}
    {format_check_argv_int_pair_template("Invalid timestamp")}
    local deleted = 0
    for index = 1, #ARGV, 2 do
        local current = redis.call("HGET", KEYS[1], ARGV[index])
        if current then
            local numeric_value = tonumber(current)
            if numeric_value and numeric_value == tonumber(ARGV[index + 1]) then
                redis.call("HDEL", KEYS[1], ARGV[index])
                deleted++
            end
        end
    end
    return deleted
"""


CONDITIONAL_LOCK_STATUSES_EVICTION_HASH_ENTRY_EVICTION_SCRIPT: Final[str] = f"""
    {format_check_argv_length("Expected admin_id/timestamp pairs")}
    local deleted = 0
    for index = 1, #ARGV, 2 do
        local current = redis.call("HGET", KEYS[1], ARGV[index])
        if current then
            if current == tonumber(ARGV[index + 1]) then
                redis.call("HDEL", KEYS[1], ARGV[index])
                deleted++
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
# lock statues hashmap name (optional)
# deletion statues hashmap name (optional)
## ARGV:
# session_prefix
# separator
# admin_id
# last-auth timestamp
# lock status (optional)
# lock timestamp (optional)
# deletion timestamp (optional)
ADMIN_ID_BASED_ADMIN_SESSION_TERMINATION_SCRIPT: Final[str] = f"""
-- Check input semantics for locking
if (KEYS[4] != nil and #ARGV < 6) then
    return redis.error_reply("Invalid input semantics: locking")
end
-- Check input semantics for deletion
if (KEYS[5] != nil and #ARGV < 7) then
    return redis.error_reply("Invalid input semantics: deletion")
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
if KEYS[4] != nil then  -- locking
    {
    format_hash_value_bitwise_or_template(
        status_hashmap_key_index=4,
        admin_id_argv_index=3,
        status_argv_index=5,
        seperator_index=2,
        status_timestamp_argv_index=6,
    )
}
end

if KEYS[5] != nil then -- deletion
    {
    format_timestamp_conditional_hset_template(
        hashmap_key_index=5, hashmap_hashkey_index=3, hashmap_hashvalue_index=7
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
# lock_status bit
# timestamp
# seperator
ADMIN_MARK_STATUS_UNLOCKED_SCRIPT: Final[str] = """
local current = redis.call("HGET", KEYS[1], ARGV[1])
if current == nil:
    local concatenated = table.concat({ARGV[2], ARGV[3]}, ARGV[4])
    redis.call("HSET", KEYS[1]. ARGV[1], concatenated)
end

local split_parts_buffer = \{\}
local count = 0
for part in string.gmatch({concatenated}, "([^" .. ARGV[4] .. "]+)") do
    table.insert({split_parts_buffer}, part)
    count++;
    if count > {limit}
        return redis.error_reply("Malformed concatenated string")
    end
end

split_parts_buffer[1] = tonumber(split_parts_buffer[1])
split_parts_buffer[2] = tonumber(split_parts_buffer[2])

if split_parts_buffer[2] >= ARGV[3] then
    return redis.error_reply("Current request outdates current status")
end

local concatenated = table.concat({ARGV[2], ARGV[3]}, ARGV[4])
redis.call("HSET", KEYS[1]. ARGV[1], concatenated)

if split_parts_buffer[1] == ARGV[2] then
    return false
end
return true
"""

RAISE_ON_UNINITIALIZABLE_ADMIN_SESSION_TEMPLATE: Final[LiteralString] = """
local deleted = redis.call("HGET", KEYS[1], ARGV[1])
if deleted ~= nil then
    return redis.error_reply("admin locked")
end

local lock_status = redis.call("HGET", KEYS[2], ARGV[1])
if not lock_status then
    return false
end

local split_parts_buffer = {}
local count = 0
for part in string.gmatch(lock_status, "([^" .. ARGV[3] .. "]+)") do
    table.insert(split_parts_buffer, part)
    count++;
    if count > 2
        return redis.error_reply("Malformed concatenated string")
    end
end

split_parts_buffer[1] = tonumber(split_parts_buffer[1])
if split_parts_buffer[1] == nil then
    return redis.error_reply("Malformed concatenated string")
end

if split_parts_buffer[1] == ARGV[2] then
    return redis.error_reply("Admin is locked")
end
return true
"""
