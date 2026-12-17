"""Minimal Claude Code–style Dream memory reproduction.

Four layers (aligned with Anthropic Engineering article
"The components of agent memory", Lance Martin, 2026-11-06):
  L0 transcripts → L1 memory notes → L2 wiki → L3 injected context

Dreaming runs offline: correct, wiki upsert, promote/demote, gap fill.
Model steps use a deterministic local stand-in (no API keys / network).
"""

__version__ = "0.2.0"
