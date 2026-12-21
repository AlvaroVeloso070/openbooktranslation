"""Translation-quality evaluation harness (E18-0).

Pure, typed building blocks used by ``scripts/quality_eval.py``:

- :mod:`.probes`: deterministic regex probes over the translated blocks;
- :mod:`.mqm`: the MQM error model, weights and per-1000-word arithmetic;
- :mod:`.judge`: an LLM judge that reports MQM errors per chunk of blocks;
- :mod:`.project_reader`: a block-level snapshot of a finished project;
- :mod:`.runs`: run layout, command building and project discovery;
- :mod:`.report`: Markdown and JSON reports over several runs.

Nothing here calls a real engine on its own; the script wires the engines in.
"""
