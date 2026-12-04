"""Project storage: one folder plus one SQLite database per project (ADR 0005).

- :mod:`.paths`: the data-dir layout and slugs
- :mod:`.db`: connections and schema migrations
- :mod:`.repository`: typed, async-safe queries and translation state transitions
- :mod:`.project`: import, open, list and delete projects
"""
