-- E17: embeddings of texts (sentences, blocks) by model, so each text is embedded once.

-- Keyed by the model id (which also says how texts were prepared for it) and the SHA-256 of
-- the text: a changed translation simply gets a new row. Vectors are little-endian float32.
-- Nothing refers to these rows; they can be deleted at any time and are rebuilt on demand.
CREATE TABLE embeddings (
    model     TEXT NOT NULL,
    text_hash TEXT NOT NULL,
    vector    BLOB NOT NULL,
    PRIMARY KEY (model, text_hash)
) WITHOUT ROWID;
