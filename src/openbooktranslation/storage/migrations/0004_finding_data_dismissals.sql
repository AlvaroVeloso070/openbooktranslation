-- E12: structured facts of QA findings, and findings the user marked as fine.

-- The facts behind a finding's message (JSON object), e.g. {"term": ..., "rendering": ...}.
-- Findings stored before E12 have none.
ALTER TABLE qa_findings ADD COLUMN data TEXT NOT NULL DEFAULT '{}';

-- A finding dismissed by the user ("this is fine"). It holds while the block's translation is
-- the text it was dismissed for (text_hash = obt_text_hash(translations.text)): re-running QA
-- keeps it, and editing or retranslating the block makes it lapse (the row is deleted then).
CREATE TABLE qa_dismissals (
    block_id   TEXT NOT NULL REFERENCES blocks (id),
    "check"    TEXT NOT NULL,                            -- placeholders | length_ratio | ...
    text_hash  TEXT NOT NULL,                            -- SHA-256 (hex) of the translation
    created_at TEXT NOT NULL,
    PRIMARY KEY (block_id, "check")
);
