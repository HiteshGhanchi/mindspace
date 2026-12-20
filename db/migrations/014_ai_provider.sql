-- M4: which provider produced each reply, and per-visitor daily limits
ALTER TABLE token_ledger ADD COLUMN IF NOT EXISTS provider text NOT NULL DEFAULT 'recorded';
UPDATE token_ledger SET provider='claude' WHERE ai_mode IN ('live', 'batch') AND provider='recorded';
CREATE INDEX IF NOT EXISTS token_ledger_day ON token_ledger (provider, ts);
CREATE TABLE IF NOT EXISTS usage_limit (
    day date NOT NULL, who text NOT NULL, kind text NOT NULL, n int NOT NULL DEFAULT 0,
    PRIMARY KEY (day, who, kind));
