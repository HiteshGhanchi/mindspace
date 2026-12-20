-- Reference data: tenants, students, tests, questions, approaches.
-- Questions and approaches are keyed (test_id, id) so spec IDs like Q14 / Q14_A1 stay literal.

CREATE TABLE IF NOT EXISTS tenant (
    tenant_id   text PRIMARY KEY,
    name        text NOT NULL
);

CREATE TABLE IF NOT EXISTS student (
    student_id    text PRIMARY KEY,
    tenant_id     text NOT NULL REFERENCES tenant,
    name          text NOT NULL,
    persona       text,                          -- seed persona label, null for background class
    is_background boolean NOT NULL DEFAULT false -- simulated class used for medians only
);

CREATE TABLE IF NOT EXISTS test (
    test_id          text PRIMARY KEY,           -- GT1..GT4, HW1
    tenant_id        text NOT NULL REFERENCES tenant,
    name             text NOT NULL,
    kind             text NOT NULL CHECK (kind IN ('mock', 'exam', 'homework')),
    status           text NOT NULL CHECK (status IN ('taken', 'upcoming')),
    seq              int  NOT NULL,              -- order in which the test is applied to profiles
    duration_min     int  NOT NULL,
    window_closes_at timestamptz
);

CREATE TABLE IF NOT EXISTS question (
    test_id       text NOT NULL REFERENCES test,
    question_id   text NOT NULL,                 -- Q1..Q30
    section       text NOT NULL CHECK (section IN ('Physics', 'Chemistry', 'Maths')),
    qtype         text NOT NULL CHECK (qtype IN ('MCQ', 'numerical')),
    answer_key    text NOT NULL,
    concept       text NOT NULL,
    difficulty    smallint NOT NULL CHECK (difficulty BETWEEN 1 AND 5),
    stem          text NOT NULL DEFAULT '',
    marks_correct smallint NOT NULL DEFAULT 4,
    marks_wrong   smallint NOT NULL DEFAULT -1,
    PRIMARY KEY (test_id, question_id)
);

CREATE TABLE IF NOT EXISTS approach (
    test_id         text NOT NULL,
    question_id     text NOT NULL,
    approach_id     text NOT NULL,               -- Q14_A1, Q14_A2, Q14_A3, Q14_OTHER
    label           text NOT NULL,               -- "king's property", "substitution", ...
    is_specified    boolean NOT NULL DEFAULT false, -- the reference (most efficient) approach
    reference_steps jsonb NOT NULL DEFAULT '[]', -- 3 steps, only for the specified approach
    PRIMARY KEY (test_id, approach_id),
    FOREIGN KEY (test_id, question_id) REFERENCES question
);

ALTER TABLE question ADD COLUMN IF NOT EXISTS stem text NOT NULL DEFAULT '';
