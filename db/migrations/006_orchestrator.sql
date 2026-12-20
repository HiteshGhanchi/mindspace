-- Orchestrator bookkeeping (plays the role of Argo's workflow status). One row per bundle per stage.
CREATE TABLE IF NOT EXISTS stage_run (
    test_id      text NOT NULL REFERENCES test,
    stage        text NOT NULL,
    bundle       int  NOT NULL,                  -- 0 for single-run stages
    status       text NOT NULL CHECK (status IN ('running', 'done', 'failed')),
    n_items      int  NOT NULL DEFAULT 0,        -- attempts in the bundle
    rows_written int  NOT NULL DEFAULT 0,
    seconds      real,
    finished_at  timestamptz,
    PRIMARY KEY (test_id, stage, bundle)
);
