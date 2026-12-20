-- Memory: Layer 2 (per-test) and Layer 3 (per-student, fixed size) + pre-exam strategy.

-- Layer 2: test summary (code) and test insight (AI call #2)
CREATE TABLE IF NOT EXISTS test_summary (
    attempt_id text PRIMARY KEY REFERENCES attempt,
    totals     jsonb NOT NULL,
    sections   jsonb NOT NULL,
    concepts   jsonb NOT NULL,
    diagnoses  jsonb NOT NULL,                   -- diagnosis counts
    time_sinks jsonb NOT NULL                    -- >= 5 stored, <= 10 ever sent to a prompt
);

CREATE TABLE IF NOT EXISTS test_insight (
    attempt_id text PRIMARY KEY REFERENCES attempt,
    headline   text NOT NULL,                    -- <= 20 words
    findings   jsonb NOT NULL,                   -- (type, target, evidence refs, impact_min, confidence)
    actions    jsonb NOT NULL,                   -- <= 3, action_id from the allowed list
    verified   boolean NOT NULL DEFAULT false    -- code checked every number and ref
);

-- Layer 3: structured profile. Row counts are bounded by the concept / skill / section / trait
-- vocabularies, never by the number of tests taken. Every repair-tracked row has the same
-- repair fields: times_seen, met_streak, status, last_action, action_followed.
CREATE TABLE IF NOT EXISTS concept_state (
    student_id      text NOT NULL REFERENCES student,
    concept         text NOT NULL,
    mastery         real NOT NULL,               -- blended with alpha = max(0.3, 1/(confidence+1))
    confidence      real NOT NULL,               -- halves every 60 days
    times_seen      int  NOT NULL DEFAULT 0,
    met_streak      int  NOT NULL DEFAULT 0,
    status          text NOT NULL DEFAULT 'new'
                    CHECK (status IN ('new', 'open', 'improving', 'resolved', 'recurring')),
    last_action     text,
    action_followed boolean,
    last_test_seq   int,
    updated_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (student_id, concept)
);

CREATE TABLE IF NOT EXISTS skill_state (
    student_id      text NOT NULL REFERENCES student,
    skill           text NOT NULL,               -- e.g. integration_by_parts_signs, method_selection
    score           real NOT NULL,
    confidence      real NOT NULL,
    times_seen      int  NOT NULL DEFAULT 0,
    met_streak      int  NOT NULL DEFAULT 0,
    status          text NOT NULL DEFAULT 'new'
                    CHECK (status IN ('new', 'open', 'improving', 'resolved', 'recurring')),
    last_action     text,
    action_followed boolean,
    last_test_seq   int,
    updated_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (student_id, skill)
);

CREATE TABLE IF NOT EXISTS section_profile (
    student_id  text NOT NULL REFERENCES student,
    section     text NOT NULL,
    accuracy    real NOT NULL,
    speed_ratio real NOT NULL,                   -- vs class median
    confidence  real NOT NULL,
    updated_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (student_id, section)
);

CREATE TABLE IF NOT EXISTS behaviour_trait (
    student_id      text NOT NULL REFERENCES student,
    trait_id        text NOT NULL,               -- from the fixed, code-defined trait list
    strength        real NOT NULL,
    confidence      real NOT NULL,
    times_seen      int  NOT NULL DEFAULT 0,
    met_streak      int  NOT NULL DEFAULT 0,
    status          text NOT NULL DEFAULT 'new'
                    CHECK (status IN ('new', 'open', 'improving', 'resolved', 'recurring')),
    last_action     text,
    action_followed boolean,
    last_test_seq   int,
    updated_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (student_id, trait_id)
);

-- Per-student, per-test snapshot used for the profile timeline UI and 5-test trends.
CREATE TABLE IF NOT EXISTS profile_snapshot (
    student_id text NOT NULL REFERENCES student,
    test_id    text NOT NULL REFERENCES test,
    snapshot   jsonb NOT NULL,
    PRIMARY KEY (student_id, test_id)
);

-- Pre-exam strategy (AI call #3) for an upcoming test
CREATE TABLE IF NOT EXISTS strategy_plan (
    student_id    text NOT NULL REFERENCES student,
    test_id       text NOT NULL REFERENCES test,
    candidates    jsonb NOT NULL,                -- top 3 from the planner
    chosen        jsonb NOT NULL,
    why           text,
    prompt_text   text NOT NULL,                 -- the exact prompt, shown in the UI
    prompt_tokens int  NOT NULL,
    validation    jsonb NOT NULL,
    used_fallback boolean NOT NULL DEFAULT false,
    followed      boolean,                       -- set after the test: plan vs actual
    PRIMARY KEY (student_id, test_id)
);
