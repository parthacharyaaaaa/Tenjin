from typing import Final

## Parameters
## KEYS:
# 1: Hashmap name
## ARGV
# 1: TTL increment value (TTL promotion)
# 2: Maximum allowed TTL value (TTL cap)
# 3: Negative entry sentinel integer
# 4: Missing entry sentinel integer
# (Optional extensions for setting negative entries on cache misses)
# 5: Negative entry TTL
# 6: Negative entry key
# 7: Negative entry value

FETCH_AND_PROMOTE_SCRIPT: Final[str] = """
local result = redis.call("HGETALL", KEYS[1])
local result_ttl = redis.call("TTL", KEYS[1])
if not result then  -- cache miss
    if #ARGV == 7 then
        redis.call("HSET", KEYS[1], ARGV[6], ARGV[7])
        redis.call("EXPIRE", KEYS[1], ARGV[5])
    end
    return ARGV[4]
end

-- Result found, promote before returning
local promoted_ttl_value = math.min(result_ttl + ARGV[1], ARGV[2])
if result_ttl == -2 then        -- edge case where result expired right after HGETALL call
    promoted_ttl_value+=2
end

local ttl_increment_result = redis.call("EXPIRE", KEYS[1], promoted_ttl_value)
if ttl_increment_result == 0 then    -- edge case where result expired before we increment it's TTL
    for key, value in pairs(result) do
        redis.call("HSET", KEYS[1], key, value)
    end
end

-- Final check to see if result is a negative entry or an actual data record
if result[ARGV[6]] ~= nil then
    return ARGV[3]
end
return result
"""
