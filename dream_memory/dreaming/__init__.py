"""Offline Dreaming pipeline (article five roles D1–D5)."""

from .pipeline import DreamReport, run_dreaming
from .rollback import rollback_from_snapshot, list_snapshots
from .prune import run_prune
from .goal_evolve import run_goal_evolve, append_failure
from .scheduler import DreamScheduler
from .governance import Governance, WriteConflictError
from .instructions import (
    load_instructions,
    load_policy,
    save_instructions,
    rollback_instructions,
    list_instruction_history,
)

__all__ = [
    "DreamReport",
    "run_dreaming",
    "rollback_from_snapshot",
    "list_snapshots",
    "run_prune",
    "run_goal_evolve",
    "append_failure",
    "DreamScheduler",
    "Governance",
    "WriteConflictError",
    "load_instructions",
    "load_policy",
    "save_instructions",
    "rollback_instructions",
    "list_instruction_history",
]
