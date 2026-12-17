#!/usr/bin/env python3
"""Start the shared MCP server from a Claude Code plugin directory."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _bootstrap() -> None:
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "dream_memory" / "mcp_server.py").is_file() and (parent / "pyproject.toml").is_file():
            sys.path.insert(0, str(parent))
            return


_bootstrap()
os.environ.setdefault("DREAM_MEMORY_ROOT", str(Path.home() / ".dream-memory"))

try:
    from dream_memory.mcp_server import main
except ImportError:
    sys.stderr.write(
        "dream_memory is not importable. From a clone of dream-memory-repro run: pip install -e .\n"
    )
    raise SystemExit(1)

raise SystemExit(main())
