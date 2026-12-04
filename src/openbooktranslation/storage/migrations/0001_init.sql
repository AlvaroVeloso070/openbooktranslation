-- Initial schema (architecture §6). Timestamps are ISO 8601 strings in UTC.

CREATE TABLE project (
    id                INTEGER PRIMARY KEY CHECK (id = 1),  -- exactly one row
    slug              TEXT NOT NULL,
    title             TEXT NOT NULL,
    authors           TEXT NOT NULL,                     -- JSON list of strings
    source_format     TEXT NOT NULL,                     -- epub | txt | md | ...
    source_file       TEXT NOT NULL,                     -- e.g. source.epub, in the project folder
    original_filename TEXT NOT NULL,                     -- name of the imported file
    book_language     TEXT,                              -- language declared in the book metadata
    source_language   TEXT,                              -- given at import, else book_language
    target_language   TEXT NOT NULL,
    format_options    TEXT NOT NULL,                     -- JSON FormatOptions used at import
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);

CREATE TABLE documents (
    idx   INTEGER PRIMARY KEY,
    href  TEXT NOT NULL UNIQUE,
    title TEXT
);

CREATE TABLE blocks (
    id           TEXT PRIMARY KEY,
    document_idx INTEGER NOT NULL REFERENCES documents (idx),
    seq          INTEGER NOT NULL,
    locator      TEXT NOT NULL,
    kind         TEXT NOT NULL,
    source       TEXT NOT NULL,
    spans        TEXT NOT NULL,                          -- JSON list of InlineSpan
    tokens       INTEGER NOT NULL
);

CREATE TABLE jobs (
    id           INTEGER PRIMARY KEY,
    status       TEXT NOT NULL,
    config       TEXT NOT NULL,                          -- JSON snapshot of the pipeline config
    reason       TEXT,
    resume_after TEXT,
    started_at   TEXT NOT NULL,
    finished_at  TEXT
);

CREATE TABLE translations (
    block_id   TEXT PRIMARY KEY REFERENCES blocks (id),
    status     TEXT NOT NULL
               CHECK (status IN ('pending', 'in_progress', 'done', 'failed', 'edited')),
    text       TEXT,
    engine     TEXT,
    model      TEXT,
    job_id     INTEGER REFERENCES jobs (id),
    attempts   INTEGER NOT NULL DEFAULT 0,
    error      TEXT,
    updated_at TEXT
);

CREATE TABLE usage (
    id                 INTEGER PRIMARY KEY,
    job_id             INTEGER REFERENCES jobs (id),
    engine             TEXT NOT NULL,
    model              TEXT,
    input_tokens       INTEGER NOT NULL DEFAULT 0,
    output_tokens      INTEGER NOT NULL DEFAULT 0,
    cache_read_tokens  INTEGER NOT NULL DEFAULT 0,
    cache_write_tokens INTEGER NOT NULL DEFAULT 0,
    cost_usd           REAL,
    created_at         TEXT NOT NULL
);

CREATE INDEX idx_translations_status ON translations (status);
CREATE UNIQUE INDEX idx_blocks_doc ON blocks (document_idx, seq);
CREATE INDEX idx_usage_job ON usage (job_id);
