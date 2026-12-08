-- How long each stage of a job ran (the translate page shows the translation, review and total
-- times of a book). One row per run of a stage: a pause ends the row and resuming starts a new
-- one, so waiting for a usage limit does not count. ``ended_at`` is NULL while the stage runs.
CREATE TABLE stage_times (
    id         INTEGER PRIMARY KEY,
    job_id     INTEGER NOT NULL REFERENCES jobs (id),
    stage      TEXT NOT NULL CHECK (stage IN ('analyze', 'translate', 'review')),
    started_at TEXT NOT NULL,
    ended_at   TEXT
);

CREATE INDEX idx_stage_times_job ON stage_times (job_id);
