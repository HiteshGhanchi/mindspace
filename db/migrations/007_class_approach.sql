-- Approach used by each background-class student per question. In production this comes from AI rulings
-- on the class's own photos (a batch job, Case A). The prototype loads the simulator's recorded truth.
CREATE TABLE IF NOT EXISTS class_approach (
    attempt_id  text NOT NULL REFERENCES attempt,
    question_id text NOT NULL,
    approach_id text NOT NULL,
    PRIMARY KEY (attempt_id, question_id)
);
