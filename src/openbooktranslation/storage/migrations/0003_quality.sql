-- Quality stages (E07): QA findings, LLM review revisions and when the analysis last ran.

-- Findings of the deterministic QA checks. A block's findings are replaced each time it is
-- checked, and deleted when its translation changes (they would describe the old text).
CREATE TABLE qa_findings (
    id         INTEGER PRIMARY KEY,
    block_id   TEXT NOT NULL REFERENCES blocks (id),
    "check"    TEXT NOT NULL,                            -- placeholders | length_ratio | ...
    severity   TEXT NOT NULL CHECK (severity IN ('info', 'warning', 'error')),
    message    TEXT NOT NULL,
    created_at TEXT NOT NULL
);

-- Corrections applied by the LLM review pass (the text before and after).
CREATE TABLE revisions (
    id         INTEGER PRIMARY KEY,
    block_id   TEXT NOT NULL REFERENCES blocks (id),
    job_id     INTEGER REFERENCES jobs (id),
    old_text   TEXT NOT NULL,
    new_text   TEXT NOT NULL,
    engine     TEXT,
    model      TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX idx_qa_findings_block ON qa_findings (block_id);
CREATE INDEX idx_qa_findings_check ON qa_findings ("check");
CREATE INDEX idx_revisions_block ON revisions (block_id);

-- When the analyze stage last ran (NULL: never). A job with analyze enabled runs it first
-- while this is NULL.
ALTER TABLE project ADD COLUMN analyzed_at TEXT;
