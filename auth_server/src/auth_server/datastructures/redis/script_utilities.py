from typing import Final, LiteralString

_check_argv_length: Final[str] = """
if #ARGV % {modulo} ~= 0 then
    return redis.error_reply({error_msg})
end
"""


def format_check_argv_length(
    error_msg: str = "Invalid arguments-list length", modulo: int = 2
) -> str:
    return _check_argv_length.format(module=modulo, error_msg=error_msg)


_check_argv_int_pair_template: Final[LiteralString] = """
for index = 2, #ARGV, 2 do
    if tonumber(ARGV[index]) == nil then
        return redis.error_reply({error_msg})
    end
end
"""


def format_check_argv_int_pair_template(
    error_msg: str = "Non-integer arg found as pair member",
) -> str:
    return _check_argv_length.format(error_msg=error_msg)


_hash_value_bitwise_or_template: Final[LiteralString] = """
local current = redis.call("HGET", KEYS[{status_hashmap_key_index}], ARGV[{admin_id_argv_index}])

if not current then     -- Set fresh value
    local concatenated = table.concat(\{ARGV[{status_argv_index}], AGRV[{status_timestamp_argv_index}]\}, ARGV[{seperator_index}])
    redis.call("HSET", KEYS[{status_hashmap_key_index}], concatenated)
end

-- Split into status_bit and timestamp
local split_parts_buffer = \{\}
local count = 0
for part in string.gmatch({concatenated}, "([^" .. sep .. "]+)") do
    table.insert({split_parts_buffer}, part)
    count++;
    if count > {limit}
        return redis.error_reply("Malformed concatenated string")
    end
end
split_parts_buffer[1] = tonumber(split_parts_buffer[1])
split_parts_buffer[2] = tonumber(split_parts_buffer[2])

if split_parts_buffer[2] >= ARGV[{status_timestamp_argv_index}] then
    return redis.error_reply("Current request outdates current status")
end

local concatenated = table.concat(\{ARGV[{status_argv_index}], AGRV[{status_timestamp_argv_index}]\}, ARGV[{seperator_index}])
redis.call("HSET", KEYS[{status_hashmap_key_index}], concatenated)

if split_parts_buffer[1] == ARGV[{status_argv_index}] then
    return false
end
return true
"""

_timestamp_conditional_hset_template: Final[LiteralString] = """
ARGV[{hashmap_hashkey_index}] = tonumber(ARGV[{hashmap_hashkey_index}])
if not ARGV[{hashmap_hashkey_index}] then
    return redis.error_reply("Invalid timestamp value supplied")
end
local current = redis.call("HGET", KEYS[{hashmap_key_index}], ARGV[{hashmap_hashkey_index}])
if not current then
    redis.call("HSET", KEYS[{hashmap_key_index}], ARGV[{hashmap_hashkey_index}], ARGV[{hashmap_hashvalue_index}])
    return true
end
local timestamp = tonumber(current)
if not timestamp then
    redis.call("HDEL", KEYS[{hashmap_key_index}], ARGV[{hashmap_hashkey_index}])
    return redis.error_reply("Invalid timestamp")
if ARGV[{hashmap_hashvalue_index}] <=timestamp then
    return false
end
redis.call("HSET", KEYS[{hashmap_key_index}], ARGV[{hashmap_hashkey_index}], ARGV[{hashmap_hashvalue_index}])
"""


def format_timestamp_conditional_hset_template(
    hashmap_key_index: int, hashmap_hashkey_index: int, hashmap_hashvalue_index: int
) -> str:
    return _timestamp_conditional_hset_template.format(
        hashmap_key_index=hashmap_key_index,
        hashmap_hashkey_index=hashmap_hashkey_index,
        hashmap_hashvalue_index=hashmap_hashvalue_index,
    )


def format_hash_value_bitwise_or_template(
    status_hashmap_key_index: int,
    admin_id_argv_index: int,
    status_argv_index: int,
    status_timestamp_argv_index: int,
    seperator_index: int,
) -> str:
    return _hash_value_bitwise_or_template.format(
        status_hashmap_key_index=status_hashmap_key_index,
        admin_id_argv_index=admin_id_argv_index,
        status_argv_index=status_argv_index,
        status_timestamp_argv_index=status_timestamp_argv_index,
        seperator_index=seperator_index,
    )
