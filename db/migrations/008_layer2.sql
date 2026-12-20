-- M8: Layer 2 additions
ALTER TABLE test_summary ADD COLUMN IF NOT EXISTS behaviour jsonb NOT NULL DEFAULT '{}';
ALTER TABLE test_insight ADD COLUMN IF NOT EXISTS prompt_text   text;
ALTER TABLE test_insight ADD COLUMN IF NOT EXISTS prompt_tokens int;
ALTER TABLE test_insight ADD COLUMN IF NOT EXISTS checks        jsonb NOT NULL DEFAULT '[]';
ALTER TABLE test_insight ADD COLUMN IF NOT EXISTS source        text;   -- haiku | sonnet | template
ALTER TABLE test_summary ADD COLUMN IF NOT EXISTS wrong_items jsonb NOT NULL DEFAULT '[]';
