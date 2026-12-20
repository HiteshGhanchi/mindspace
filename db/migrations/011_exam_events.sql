-- Web exam app: two extra event types (strategy coaching nudges)
ALTER TABLE attempt_event DROP CONSTRAINT IF EXISTS attempt_event_type_check;
ALTER TABLE attempt_event ADD CONSTRAINT attempt_event_type_check CHECK (type IN (
    'attempt_started', 'attempt_submitted', 'question_entered', 'question_left',
    'answer_set', 'answer_cleared', 'marked_for_review', 'unmarked',
    'app_backgrounded', 'app_foregrounded', 'connection_lost', 'connection_restored',
    'strategy_nudge_shown', 'strategy_nudge_followed'));
