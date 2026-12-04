"""The translation pipeline (architecture §4).

- :mod:`.config`: ``pipeline.yaml`` model, presets and JSON schema
- :mod:`.glossary`: ``glossary.yaml``
- :mod:`.chunker`: blocks → chunks, plus continuity context
- :mod:`.prompts`: Jinja2 prompt templates
- :mod:`.stages`: translate and rebuild (export)
- :mod:`.runner`: runs the translate stage over a project
- :mod:`.jobs`: background jobs with pause, resume, cancel and crash recovery
- :mod:`.events`: the in-process event bus
"""
