-- Analysis stages S1..S6 (Layer 1: per-attempt, per-question state).

-- S1: facts per question per attempt (code only)
CREATE TABLE IF NOT EXISTS question_fact (
    attempt_id       text NOT NULL REFERENCES attempt,
    question_id      text NOT NULL,
    time_sec         int  NOT NULL,
    visits           smallint NOT NULL,
    visit_order      smallint,                   -- position of first visit in navigation order
    final_answer     text,
    status           text NOT NULL CHECK (status IN ('correct', 'wrong', 'skipped')),
    marked_review    boolean NOT NULL DEFAULT false,
    answer_changes   smallint NOT NULL DEFAULT 0,
    change_direction text CHECK (change_direction IN ('none', 'right_to_wrong', 'wrong_to_right', 'wrong_to_wrong')),
    PRIMARY KEY (attempt_id, question_id)
);

-- S2: class statistics (barrier: needs all bundles of S1 done)
CREATE TABLE IF NOT EXISTS class_stat (
    test_id               text NOT NULL REFERENCES test,
    question_id           text NOT NULL,
    n_attempts            int  NOT NULL,
    pct_correct           real NOT NULL,
    median_time_correct_s real,                  -- median over correct solvers only
    PRIMARY KEY (test_id, question_id)
);

-- S3: triage labels + which questions go to the AI
CREATE TABLE IF NOT EXISTS triage (
    attempt_id   text NOT NULL REFERENCES attempt,
    question_id  text NOT NULL,
    time_ratio   real,                           -- r = time / class median of correct solvers
    speed_bucket text CHECK (speed_bucket IN ('fast', 'normal', 'slow')),
    labels       text[] NOT NULL DEFAULT '{}',   -- wrong, slow_correct, right_to_wrong, long_skip
    has_photo    boolean NOT NULL DEFAULT false,
    selected     boolean NOT NULL DEFAULT false, -- true => AI ruling (call #1)
    PRIMARY KEY (attempt_id, question_id)
);

-- S4: AI ruling output (call #1), validated by Pydantic before insert
CREATE TABLE IF NOT EXISTS ai_ruling (
    attempt_id          text NOT NULL REFERENCES attempt,
    question_id         text NOT NULL,
    approach_id         text NOT NULL,           -- must be in the question's approach list
    matches_specified   boolean NOT NULL,
    other_description   text,
    error_type          text NOT NULL,           -- enum validated in code
    error_step          smallint,
    checks              jsonb NOT NULL,          -- 12 work-quality checks
    confidence          real NOT NULL,
    model               text NOT NULL,
    retried_on_sonnet   boolean NOT NULL DEFAULT false,
    PRIMARY KEY (attempt_id, question_id)
);

-- S5: median time per approach (barrier), only when >= 10 correct solvers
CREATE TABLE IF NOT EXISTS approach_timing (
    test_id        text NOT NULL,
    question_id    text NOT NULL,
    approach_id    text NOT NULL,
    n_correct      int  NOT NULL,
    median_time_s  real NOT NULL,
    PRIMARY KEY (test_id, question_id, approach_id)
);

-- S6: question card (Layer 1). Diagnosis and minutes_saveable are code, not AI.
CREATE TABLE IF NOT EXISTS question_card (
    attempt_id        text NOT NULL REFERENCES attempt,
    question_id       text NOT NULL,
    diagnosis         text NOT NULL,             -- e.g. inefficient_method, concept_error, careless, time_sink, ok
    approach_id       text,
    minutes_saveable  real NOT NULL DEFAULT 0,
    ai_used           boolean NOT NULL DEFAULT false, -- false when guardrails discarded the AI part
    card              jsonb NOT NULL,            -- compact card as shown to the student
    PRIMARY KEY (attempt_id, question_id)
);
