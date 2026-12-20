-- AI layer: output cache + token ledger.

-- Every AI output, keyed by (subject, type, input_hash, prompt_version).
-- A second pipeline run hits this table and makes zero new AI calls.
CREATE TABLE IF NOT EXISTS ai_cache (
    subject        text NOT NULL,                -- attempt_id:question_id, student_id:test_id, ...
    prompt_type    text NOT NULL CHECK (prompt_type IN ('ruling', 'insight', 'strategy')),
    input_hash     text NOT NULL,
    prompt_version text NOT NULL,
    output         jsonb NOT NULL,
    model          text NOT NULL,
    created_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (subject, prompt_type, input_hash, prompt_version)
);

-- One row per AI call attempt (live, batch or recorded) and per cache hit.
CREATE TABLE IF NOT EXISTS token_ledger (
    id            bigserial PRIMARY KEY,
    ts            timestamptz NOT NULL DEFAULT now(),
    subject       text NOT NULL,
    test_id       text,
    prompt_type   text NOT NULL CHECK (prompt_type IN ('ruling', 'insight', 'strategy')),
    model         text NOT NULL,
    ai_mode       text NOT NULL CHECK (ai_mode IN ('live', 'batch', 'recorded')),
    cache_hit     boolean NOT NULL DEFAULT false,
    is_retry      boolean NOT NULL DEFAULT false,
    input_tokens  int NOT NULL,
    output_tokens int NOT NULL,
    cost_usd      numeric(12, 6) NOT NULL
);
CREATE INDEX IF NOT EXISTS token_ledger_type ON token_ledger (prompt_type, test_id);
