-- M9: remember the test at which the last action was given (so "followed" is judged on later tests)
ALTER TABLE concept_state   ADD COLUMN IF NOT EXISTS last_action_seq int;
ALTER TABLE skill_state     ADD COLUMN IF NOT EXISTS last_action_seq int;
ALTER TABLE behaviour_trait ADD COLUMN IF NOT EXISTS last_action_seq int;
