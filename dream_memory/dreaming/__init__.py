"""Offline Dreaming pipeline (article five roles; MVP implements D1/D2/D3/D5).

D4 goal-evolve is stubbed: it needs long-horizon eval feedback loops.
"""

from .pipeline import DreamReport, run_dreaming

__all__ = ["DreamReport", "run_dreaming"]
