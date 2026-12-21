-- Why the LLM review changed a block (E18-3): the review answers with span edits, each with an
-- MQM-style category and severity and a one-sentence reason, and a block it reports with a
-- passage left out is translated again. A revision that applied several edits keeps the
-- highest severity, the categories joined with ", " and the reasons one per line. NULL for the
-- revisions written before (the review then rewrote whole paragraphs, without a reason).

ALTER TABLE revisions ADD COLUMN category TEXT;
ALTER TABLE revisions ADD COLUMN severity TEXT;
ALTER TABLE revisions ADD COLUMN reason   TEXT;
