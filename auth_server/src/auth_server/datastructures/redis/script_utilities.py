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
local current = redis.call("HGET", KEYS[status_hashmap_key_index], ARGV[admin_id_argv_index])
if current then
    local numeric_value = tonumber(current)
    if not numeric_value then
        return redis.error_reply("Non-numeric value found for expected value")
    end
    redis.call("HSET", KEYS[status_hashmap_key_index], ARGV[status_flags_argv_index] | numeric_value)
else:
    redis.call("HSET", KEYS[status_hashmap_key_index], ARGV[status_flags_argv_index])
end
"""


def format_hash_value_bitwise_or_template(
    status_hashmap_key_index: int,
    admin_id_argv_index: int,
    status_flags_argv_index: int,
) -> str:
    return _hash_value_bitwise_or_template.format(
        status_hashmap_key_index=status_hashmap_key_index,
        admin_id_argv_index=admin_id_argv_index,
        status_flags_argv_index=status_flags_argv_index,
    )
