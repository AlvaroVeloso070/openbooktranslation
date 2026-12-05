-- E16: the book's title and authors in a target language, used inside the exported files and
-- in their names ("<title> - <authors>.epub").

-- One row per target language. "engine" rows are suggestions the engine made at the start of
-- a job (they only fill an empty slot); "user" rows are edits, which the engine never replaces
-- unless the user asks it to. Without a row, exports use the original title and authors.
CREATE TABLE book_metadata (
    language   TEXT PRIMARY KEY,                            -- BCP 47 target language
    title      TEXT NOT NULL,
    authors    TEXT NOT NULL,                               -- JSON list of names
    origin     TEXT NOT NULL CHECK (origin IN ('engine', 'user')),
    engine     TEXT,                                        -- who made a suggestion
    model      TEXT,
    updated_at TEXT NOT NULL
);
