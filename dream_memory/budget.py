"""Injected-context budget gate.

Article / Claude Code auto memory: load MEMORY.md first 200 lines OR 25 KB
(whichever limit is hit first). This module enforces that hard budget and
supports demote-body-keep-pointer overflow handling for Dreaming.

meta/budgets.json participates: BudgetLimits.from_root() reads injected.max_lines
/ max_bytes when present; otherwise falls back to the article defaults.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


# Claude Code reference values from the article / architecture repro.
MAX_LINES = 200
MAX_BYTES = 25_600  # 25 KB


@dataclass(frozen=True)
class BudgetLimits:
    max_lines: int = MAX_LINES
    max_bytes: int = MAX_BYTES

    @classmethod
    def from_mapping(cls, data: dict[str, Any] | None) -> "BudgetLimits":
        data = data or {}
        inj = data.get("injected") if isinstance(data.get("injected"), dict) else data
        inj = inj or {}
        return cls(
            max_lines=int(inj.get("max_lines", MAX_LINES)),
            max_bytes=int(inj.get("max_bytes", MAX_BYTES)),
        )

    @classmethod
    def from_root(cls, root: Path | str | Any) -> "BudgetLimits":
        """Load limits from memory-root meta/budgets.json when available."""
        # Accept MemoryRoot or Path
        if hasattr(root, "budgets_json"):
            path = Path(root.budgets_json)
        else:
            path = Path(root) / "meta" / "budgets.json"
        if not path.exists():
            return cls()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return cls()
        return cls.from_mapping(data)

    @classmethod
    def load_raw(cls, root: Path | str | Any) -> dict[str, Any]:
        if hasattr(root, "budgets_json"):
            path = Path(root.budgets_json)
        else:
            path = Path(root) / "meta" / "budgets.json"
        if not path.exists():
            return {}
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {}


@dataclass
class TrimResult:
    text: str
    lines_kept: int
    bytes_kept: int
    truncated: bool
    hit_limit: str | None  # "lines" | "bytes" | None


def measure(text: str) -> tuple[int, int]:
    """Return (line_count, utf-8 byte length)."""
    if not text:
        return 0, 0
    lines = text.splitlines()
    n_lines = len(lines)
    n_bytes = len(text.encode("utf-8"))
    return n_lines, n_bytes


def within_budget(text: str, limits: BudgetLimits | None = None) -> bool:
    limits = limits or BudgetLimits()
    n_lines, n_bytes = measure(text)
    return n_lines <= limits.max_lines and n_bytes <= limits.max_bytes


def trim_to_budget(text: str, limits: BudgetLimits | None = None) -> TrimResult:
    """Keep a prefix of text that stays within max_lines AND max_bytes."""
    limits = limits or BudgetLimits()
    if not text:
        return TrimResult("", 0, 0, False, None)

    lines = text.splitlines(keepends=True)
    kept: list[str] = []
    bytes_so_far = 0
    line_count = 0
    hit: str | None = None

    for line in lines:
        line_bytes = len(line.encode("utf-8"))
        next_lines = line_count + 1
        next_bytes = bytes_so_far + line_bytes
        if next_lines > limits.max_lines:
            hit = "lines"
            break
        if next_bytes > limits.max_bytes:
            hit = "bytes"
            break
        kept.append(line)
        line_count = next_lines
        bytes_so_far = next_bytes

    out = "".join(kept)
    truncated = hit is not None or out != text
    if "".join(lines) == out:
        truncated = False
        hit = None
    return TrimResult(out, line_count, bytes_so_far, truncated, hit)


def assert_within_budget(text: str, limits: BudgetLimits | None = None) -> None:
    """Fail closed: raise if text exceeds budget (for writes to MEMORY.md)."""
    limits = limits or BudgetLimits()
    n_lines, n_bytes = measure(text)
    if n_lines > limits.max_lines or n_bytes > limits.max_bytes:
        raise ValueError(
            f"MEMORY.md exceeds budget: {n_lines} lines / {n_bytes} bytes "
            f"(limits {limits.max_lines} lines / {limits.max_bytes} bytes). "
            "Demote body and keep pointers before committing."
        )
