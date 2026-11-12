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
