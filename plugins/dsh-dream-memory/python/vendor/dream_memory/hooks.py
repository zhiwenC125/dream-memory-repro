"""Session-start hooks that print the budgeted MEMORY.md for a harness.

Claude Code reads hookSpecificOutput.additionalContext. Antigravity (`agy`)
reads injectSteps[].userMessage. Both call this module; neither embeds a
second memory engine.
"""

from __future__ import annotations

import argparse
import json
import sys

from .ops import run_op

_GUIDE = (
    "Long-term memory from dream-memory, a local reproduction of the Dream memory "
    "design (not Claude Code source). Tools: memory_search, memory_read, "
    "memory_write_note, memory_log, memory_dream, memory_rollback, memory_injected. "
    "Search before relying on earlier sessions. Save a note only for a fact, rule, "
    "plan, warning, or preference that should outlive this session."
)


def injected_context() -> str:
    try:
        loaded = run_op("injected", {})
        body = str(loaded.get("text") or "").strip()
    except Exception as exc:
        return _GUIDE + f"\n\nMEMORY.md could not be loaded: {type(exc).__name__}: {exc}"
    if not body:
        return _GUIDE + "\n\nMEMORY.md is empty."
    return _GUIDE + "\n\n# MEMORY.md\n\n" + body


def render(fmt: str) -> dict:
    text = injected_context()
    if fmt == "agy":
        return {"injectSteps": [{"userMessage": text}]}
    return {
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": text,
        }
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dream-memory-hook")
    parser.add_argument("--format", choices=["claude", "agy"], default="claude")
    args = parser.parse_args(argv)
    try:
        sys.stdin.read(1_000_000)
    except Exception:
        pass
    json.dump(render(args.format), sys.stdout, ensure_ascii=False)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
