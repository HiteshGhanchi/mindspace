-- Reviewer journey: analysis progress per attempt (plays the Step Functions execution view)
CREATE TABLE IF NOT EXISTS analysis_progress (
    attempt_id text NOT NULL REFERENCES attempt,
    ord        int  NOT NULL,
    stage      text NOT NULL,
    status     text NOT NULL CHECK (status IN ('pending', 'running', 'done', 'skipped', 'failed')),
    detail     text,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (attempt_id, stage)
);
