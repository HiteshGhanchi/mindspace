-- Cloud mode has no Redis: the three things Redis did locally live in Postgres.
CREATE TABLE IF NOT EXISTS kv_seen (            -- notifier: which objects were already announced
    name text NOT NULL, k text NOT NULL, v text NOT NULL, PRIMARY KEY (name, k));
CREATE TABLE IF NOT EXISTS ai_lock (            -- per-key lock so two workers never pay for the same AI call
    key text PRIMARY KEY, token text NOT NULL, expires_at timestamptz NOT NULL);
CREATE TABLE IF NOT EXISTS rate_bucket (        -- token bucket for live AI calls
    name text PRIMARY KEY, tokens double precision NOT NULL, ts timestamptz NOT NULL);
