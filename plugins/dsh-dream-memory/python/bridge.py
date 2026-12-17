#!/usr/bin/env python3
"""JSON bridge between the dsh-dream-memory plugin (Node) and dream_memory (Python).

Protocol: argv[1] = operation name, stdin = JSON object of arguments.
stdout = one JSON object {"ok": true, "result": ...} or {"ok": false, "error": "..."}.

The operations live in dream_memory.ops. This file only locates that package
and speaks the plugin's JSON protocol. It does not reimplement the engine.
The package is located via DREAM_MEMORY_PY_PATH, or an installed dream-memory
package, or a vendored copy next to this file (python/vendor).
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _setup_path() -> None:
    candidates = []
    env = os.environ.get("DREAM_MEMORY_PY_PATH", "").strip()
    if env:
        candidates.append(Path(env))
    candidates.append(HERE / "vendor")
    for candidate in candidates:
        if (candidate / "dream_memory" / "__init__.py").exists():
            sys.path.insert(0, str(candidate))
            return


_setup_path()

from dream_memory.ops import OPS, plain  # noqa: E402


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] not in OPS:
        print(json.dumps({"ok": False, "error": f"unknown op; choose one of {sorted(OPS)}"}))
        return 2
    raw = sys.stdin.read()
    try:
        args = json.loads(raw) if raw.strip() else {}
        result = OPS[sys.argv[1]](args)
        print(json.dumps({"ok": True, "result": plain(result)}, ensure_ascii=False, default=str))
        return 0
    except Exception as exc:  # report to the plugin, never crash silently
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
