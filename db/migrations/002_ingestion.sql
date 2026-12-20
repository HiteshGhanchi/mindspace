-- Ingestion: attempts, telemetry chunks, raw events, rough-work photo references.
-- Production note: attempt_event would be range-partitioned by test_id / month.

CREATE TABLE IF NOT EXISTS attempt (
    attempt_id   text PRIMARY KEY,               -- e.g. att_8812
    tenant_id    text NOT NULL REFERENCES tenant,
    student_id   text NOT NULL REFERENCES student,
    test_id      text NOT NULL REFERENCES test,
    status       text NOT NULL DEFAULT 'in_progress'
                 CHECK (status IN ('in_progress', 'submitted', 'analysed')),
    started_at   timestamptz,
    submitted_at timestamptz,
    UNIQUE (student_id, test_id)
);

CREATE TABLE IF NOT EXISTS telemetry_chunk (
    attempt_id  text NOT NULL REFERENCES attempt,
    chunk_no    int  NOT NULL,
    seq_from    int  NOT NULL,
    seq_to      int  NOT NULL,
    n_events    int  NOT NULL,
    s3_key      text NOT NULL,                   -- t{tenant}/{test}/{attempt}/{from}-{to}.json.gz
    received_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (attempt_id, chunk_no)           -- idempotency key for a re-delivered chunk
);

CREATE TABLE IF NOT EXISTS attempt_event (
    event_id    text PRIMARY KEY,                -- idempotency key for an event
    attempt_id  text NOT NULL REFERENCES attempt,
    chunk_no    int  NOT NULL,
    seq_no      int  NOT NULL,
    client_ts   timestamptz NOT NULL,            -- device wall clock (may drift / be late)
    mono_ms     bigint NOT NULL,                 -- device monotonic clock, used for durations
    type        text NOT NULL CHECK (type IN (
                    'attempt_started', 'attempt_submitted', 'question_entered', 'question_left',
                    'answer_set', 'answer_cleared', 'marked_for_review', 'unmarked',
                    'app_backgrounded', 'app_foregrounded', 'connection_lost', 'connection_restored')),
    question_id text,
    payload     jsonb NOT NULL DEFAULT '{}',
    UNIQUE (attempt_id, seq_no),
    FOREIGN KEY (attempt_id, chunk_no) REFERENCES telemetry_chunk
);
CREATE INDEX IF NOT EXISTS attempt_event_attempt_q ON attempt_event (attempt_id, question_id, seq_no);

CREATE TABLE IF NOT EXISTS rough_work_ref (
    photo_id    text PRIMARY KEY,
    attempt_id  text NOT NULL REFERENCES attempt,
    question_id text NOT NULL,
    slot        smallint NOT NULL CHECK (slot BETWEEN 1 AND 4),  -- max 4 photos per question
    s3_key      text NOT NULL,
    status      text NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'accepted', 'duplicate', 'rejected')),
    phash       text,                            -- perceptual hash, duplicate detection
    blur_score  real,                            -- Laplacian variance
    quality     text CHECK (quality IN ('good', 'blurry', 'blank')),
    is_real     boolean NOT NULL DEFAULT false,  -- real handwritten photo vs generated placeholder
    created_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (attempt_id, question_id, slot)
);

-- M4: intake bookkeeping
ALTER TABLE rough_work_ref ADD COLUMN IF NOT EXISTS duplicate_of text;   -- photo_id this one repeats
ALTER TABLE rough_work_ref ADD COLUMN IF NOT EXISTS reason text;         -- why rejected / duplicate
ALTER TABLE rough_work_ref ADD COLUMN IF NOT EXISTS note text;           -- seed note (real vs placeholder)
