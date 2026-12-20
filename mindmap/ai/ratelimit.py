"""Redis token bucket (atomic Lua). Shared by every live-mode worker process so the API rate limit
is respected across the whole fleet (Case B in the design)."""
from __future__ import annotations

import time

from mindmap.common import redis as redis_client

LUA = """
local key, rate, burst = KEYS[1], tonumber(ARGV[1]), tonumber(ARGV[2])
local t = redis.call('TIME'); local now = t[1] * 1000 + math.floor(t[2] / 1000)
local d = redis.call('HMGET', key, 'tokens', 'ts')
local tokens = tonumber(d[1]) or burst
local ts = tonumber(d[2]) or now
tokens = math.min(burst, tokens + (now - ts) / 1000 * rate)
local wait = 0
if tokens >= 1 then tokens = tokens - 1 else wait = math.ceil((1 - tokens) / rate * 1000) end
redis.call('HMSET', key, 'tokens', tokens, 'ts', now)
redis.call('PEXPIRE', key, 60000)
return wait
"""


class TokenBucket:
    def __init__(self, name: str, rate_per_s: float, burst: int, client=None):
        self.key, self.rate, self.burst = f"ratelimit:{name}", rate_per_s, burst
        self.r = client or redis_client.client()
        self.script = self.r.register_script(LUA)

    def acquire(self) -> float:
        """Block until a token is available. Returns seconds waited."""
        waited = 0.0
        while True:
            wait_ms = int(self.script(keys=[self.key], args=[self.rate, self.burst]))
            if wait_ms == 0:
                return waited
            time.sleep(wait_ms / 1000)
            waited += wait_ms / 1000
