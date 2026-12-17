#!/usr/bin/env python3
"""Print the Claude Code SessionStart hook payload."""

from __future__ import annotations

import sys
from pathlib import Path


def _bootstrap() -> None:
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "dream_memory" / "hooks.py").is_file() and (parent / "pyproject.toml").is_file():
            sys.path.insert(0, str(parent))
            return


_bootstrap()
fmt = sys.argv[1] if len(sys.argv) > 1 else "claude"
try:
    from dream_memory.hooks import main
except ImportError:
    sys.stderr.write(
        "dream_memory is not importable. From a clone of dream-memory-repro run: pip install -e .\n"
    )
    sys.stdout.write(
        '{"hookSpecificOutput":{"hookEventName":"SessionStart","additionalContext":""}}\n'
    )
    raise SystemExit(0)

raise SystemExit(main(["--format", fmt]))
