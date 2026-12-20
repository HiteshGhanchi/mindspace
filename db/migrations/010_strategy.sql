ALTER TABLE strategy_plan ADD COLUMN IF NOT EXISTS source text;               -- haiku | sonnet | template
ALTER TABLE strategy_plan ADD COLUMN IF NOT EXISTS model_view jsonb;          -- the numbers the planner used
ALTER TABLE strategy_plan ADD COLUMN IF NOT EXISTS followed_detail jsonb;     -- plan vs actual, set after the test
