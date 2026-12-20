-- M8: when a plan was generated (shown in the plan header)
ALTER TABLE strategy_plan ADD COLUMN IF NOT EXISTS created_at timestamptz NOT NULL DEFAULT now();
