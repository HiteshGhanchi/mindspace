"""Redis token bucket (atomic Lua). Shared by every live-mode worker process so the API rate limit
is respected across the whole fleet (Case B in the design)."""
from __future__ import annotations

import time

from mindmap.common import db, redis as redis_client
from mindmap.common.settings import use_redis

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


class PgTokenBucket:
    """Same bucket in a Postgres row (cloud mode has no Redis). One transaction per acquire, row locked while it refills."""

    def __init__(self, name: str, rate_per_s: float, burst: int):
        self.name, self.rate, self.burst = name, rate_per_s, burst

    def _try(self) -> int:
        with db.connect() as con:
            con.execute("INSERT INTO rate_bucket (name, tokens, ts) VALUES (%s,%s, now()) ON CONFLICT DO NOTHING", (self.name, self.burst))
            tokens, el = con.execute("SELECT tokens, extract(epoch FROM now() - ts)::float8 FROM rate_bucket WHERE name=%s FOR UPDATE", (self.name,)).fetchone()
            tokens, wait = min(self.burst, tokens + el * self.rate), 0
            if tokens >= 1:
                tokens -= 1
            else:
                wait = int((1 - tokens) / self.rate * 1000) + 1
            con.execute("UPDATE rate_bucket SET tokens=%s, ts=now() WHERE name=%s", (tokens, self.name))
            con.commit()
        return wait

    def acquire(self) -> float:
        waited = 0.0
        while (w := self._try()):
            time.sleep(w / 1000)
            waited += w / 1000
        return waited


def make_bucket(name: str, rate_per_s: float, burst: int):
    return TokenBucket(name, rate_per_s, burst) if use_redis() else PgTokenBucket(name, rate_per_s, burst)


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
