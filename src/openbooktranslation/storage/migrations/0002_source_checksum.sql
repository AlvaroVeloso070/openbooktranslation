-- SHA-256 of the imported source file, so `obt translate FILE` can find the project that was
-- imported from the same file. NULL for projects imported before this migration; the project
-- store computes it from the stored source file on first use.
ALTER TABLE project ADD COLUMN source_sha256 TEXT;
