"""Guided engine setup (E15, ADR 0012): install recipes, the plan, the runner and the
terminal opener.

- :mod:`.recipes`: the vendors' official install commands, as data.
- :mod:`.plan`: which recipe applies on this computer (pure).
- :mod:`.runner`: runs a ``background`` recipe, one at a time, streaming its output.
- :mod:`.terminal`: opens a terminal window for a sign-in command or a ``terminal`` recipe.
- :mod:`.log`: the numbered event log the runner (and the Ollama model download) stream from.
"""
