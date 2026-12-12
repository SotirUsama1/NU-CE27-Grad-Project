"""The Lua scripts of the atomic segment locks (split out of RedisStore.py; see its docstring for the keys
and the rules they enforce)."""

# Acquire layout: edges, their quarantine keys, junctions, their quarantine keys.
# ARGV: robot, TTL milliseconds, edge count, then one capacity per junction.
ACQUIRE_SEGMENT_LUA = """
local robot, ttl, n = ARGV[1], ARGV[2], tonumber(ARGV[3])
local m = #ARGV - 3
for i = 1, n do
    local owner = redis.call('GET', KEYS[i])
    if (owner and owner ~= robot) or redis.call('EXISTS', KEYS[n+i]) == 1 then
        return 0
    end
end
for i = 1, m do
    local node = KEYS[2*n+i]
    if redis.call('EXISTS', KEYS[2*n+m+i]) == 1 or
       (redis.call('HEXISTS', node, robot) == 0 and
        redis.call('HLEN', node) >= tonumber(ARGV[3+i])) then
        return 0
    end
end
for i = 1, n do
    redis.call('SET', KEYS[i], robot, 'PX', ttl)
end
for i = 1, m do
    local node = KEYS[2*n+i]
    redis.call('HSET', node, robot, '1')
    redis.call('PEXPIRE', node, ttl)
end
return 1
"""

# Release and renewal both take edges followed by all held junctions.
RELEASE_SEGMENT_LUA = """
local robot, n = ARGV[1], tonumber(ARGV[2])
local released = 0
for i = 1, n do
    if redis.call('GET', KEYS[i]) == robot then
        released = released + redis.call('DEL', KEYS[i])
    end
end
for i = n+1, #KEYS do
    redis.call('HDEL', KEYS[i], robot)
end
return released
"""

RENEW_SEGMENT_LUA = """
local robot, ttl, n = ARGV[1], ARGV[2], tonumber(ARGV[3])
for i = 1, n do
    if redis.call('GET', KEYS[i]) ~= robot then return 0 end
end
for i = n+1, #KEYS do
    if redis.call('HEXISTS', KEYS[i], robot) == 0 then return 0 end
end
for i = 1, #KEYS do redis.call('PEXPIRE', KEYS[i], ttl) end
return 1
"""
