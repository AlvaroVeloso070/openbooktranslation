-- Findings the LLM review pass marked as fine (false alarms), next to the user's dismissals.
-- A review dismissal records why, which engine and model judged it, and in which job.

ALTER TABLE qa_dismissals ADD COLUMN dismissed_by TEXT NOT NULL DEFAULT 'user'
    CHECK (dismissed_by IN ('user', 'review'));
ALTER TABLE qa_dismissals ADD COLUMN reason TEXT;            -- the reviewer's explanation
ALTER TABLE qa_dismissals ADD COLUMN engine TEXT;
ALTER TABLE qa_dismissals ADD COLUMN model  TEXT;
ALTER TABLE qa_dismissals ADD COLUMN job_id INTEGER REFERENCES jobs (id);
