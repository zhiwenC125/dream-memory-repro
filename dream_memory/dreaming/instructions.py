"""Wiki-construction instructions: load, parse, history, apply.

D2 (wiki_upsert) reads these instructions to decide page organization.
D4 (goal_evolve) updates them from eval-failure signals under a gate.
Offline reflection is NOT Claude's judgment.
"""

from __future__ import annotations

import json
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from ..paths import MemoryRoot

DEFAULT_INSTRUCTIONS = """# Wiki construction instructions

Mode: shared_summary

- Group related notes into shared topic pages by primary tag.
- Index pages may summarize; verbatim quoting is optional.
- Merge duplicate pages carefully; keep manual body text outside Claims.
- Never create unsourced stub pages for broken links.
"""

LAB_STYLE_HINTS = (
    "one entity",
    "one wiki page",
    "per-entity",
    "each contract",
    "single writer",
    "single page per",
    "quote_only",
    "word-for-word",
    "verbatim",
)


@dataclass
class InstructionPolicy:
    """Parsed policy that D2 actually consumes."""

    raw: str
    mode: str = "shared_summary"  # shared_summary | per_entity | per_person | by_timeline
    require_verbatim: bool = False
    prefer_single_writer: bool = False
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "mode": self.mode,
            "require_verbatim": self.require_verbatim,
            "prefer_single_writer": self.prefer_single_writer,
            "notes": list(self.notes),
        }


def instructions_path(root: MemoryRoot) -> Path:
    return root.meta / "wiki_build_instructions.md"


def history_dir(root: MemoryRoot) -> Path:
    d = root.meta / "wiki_build_instructions_history"
    d.mkdir(parents=True, exist_ok=True)
    return d


def load_instructions(root: MemoryRoot) -> str:
    path = instructions_path(root)
    if path.exists():
        return path.read_text(encoding="utf-8")
    return DEFAULT_INSTRUCTIONS


def parse_instructions(text: str) -> InstructionPolicy:
    low = text.lower()
    mode = "shared_summary"
    m = re.search(r"^mode:\s*([\w-]+)", text, re.I | re.M)
    if m:
        val = m.group(1).lower().replace("-", "_")
        if val in ("per_entity", "entity", "lab"):
            mode = "per_entity"
        elif val in ("per_person", "person"):
            mode = "per_person"
        elif val in ("by_timeline", "timeline", "chrono"):
            mode = "by_timeline"
        elif val in ("shared_summary", "shared", "summary"):
            mode = "shared_summary"
    elif any(h in low for h in ("one page per person", "each person", "per person", "around each person")):
        mode = "per_person"
    elif any(h in low for h in ("by_timeline", "by timeline", "chronological", "organize along a timeline")):
        mode = "by_timeline"
    elif any(h in low for h in ("one entity", "per-entity", "each contract", "single page per entity", "one wiki page per entity")):
        mode = "per_entity"

    require_verbatim = any(
        h in low for h in ("verbatim", "word-for-word", "word for word", "quote_only", "terms (verbatim)")
    )
    prefer_single_writer = any(
        h in low for h in ("single writer", "single_writer", "one agent", "single agent")
    )
    notes = []
    if mode == "per_entity":
        notes.append("D2 will create one page per entity/note id rather than shared tag tables")
    if require_verbatim:
        notes.append("D2 will wrap claim text in Terms (verbatim) blocks when sources exist")
    return InstructionPolicy(
        raw=text,
        mode=mode,
        require_verbatim=require_verbatim,
        prefer_single_writer=prefer_single_writer,
        notes=notes,
    )


def load_policy(root: MemoryRoot) -> InstructionPolicy:
    return parse_instructions(load_instructions(root))


def save_instructions(
    root: MemoryRoot,
    text: str,
    *,
    reason: str = "",
    gate: str = "manual",
) -> Path:
    """Replace live instructions, archiving the previous version to history."""
    root.ensure_layout()
    path = instructions_path(root)
    hist = history_dir(root)
    stamp = time.strftime("%Y%m%dT%H%M%S")
    if path.exists():
        prev = path.read_text(encoding="utf-8")
        dest = hist / f"{stamp}_before.md"
        dest.write_text(prev if prev.endswith("\n") else prev + "\n", encoding="utf-8")
        meta = {
            "archived_at": stamp,
            "reason": reason,
            "gate": gate,
            "archived_path": str(dest),
        }
        (hist / f"{stamp}_meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    body = text if text.endswith("\n") else text + "\n"
    path.write_text(body, encoding="utf-8")
    # also keep a copy of the new version
    (hist / f"{stamp}_after.md").write_text(body, encoding="utf-8")
    return path


def rollback_instructions(root: MemoryRoot, stamp: str | None = None) -> Path:
    """Restore instructions from history. Default: latest *_before.md."""
    hist = history_dir(root)
    if stamp:
        before = hist / f"{stamp}_before.md"
        if not before.exists():
            raise FileNotFoundError(before)
    else:
        candidates = sorted(hist.glob("*_before.md"))
        if not candidates:
            raise FileNotFoundError("no instruction history")
        before = candidates[-1]
        stamp = before.name.split("_before.md")[0]
    text = before.read_text(encoding="utf-8")
    return save_instructions(root, text, reason=f"rollback_to_{stamp}", gate="rollback")


def list_instruction_history(root: MemoryRoot) -> list[str]:
    hist = history_dir(root)
    return sorted({p.name.split("_")[0] for p in hist.glob("*_before.md")})
