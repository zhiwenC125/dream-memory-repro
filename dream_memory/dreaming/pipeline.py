"""Dreaming orchestrator.

Recommended phase order (architecture repro section 4.4), MVP subset:
  A snapshot -> B D1 correct -> C D5 gap-fill -> D D2 wiki -> E D5 again -> F D3 promote
  (D4 goal-evolve deferred / stub)
"""

from __future__ import annotations

import json
import shutil
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..injected import InjectedStore
from ..notes import NoteStore
from ..paths import MemoryRoot
from ..transcripts import TranscriptStore
from ..wiki import WikiStore
from .correct import CorrectResult, run_correct
from .gap_fill import GapFillResult, run_gap_fill
from .promote import PromoteResult, run_promote
from .wiki_upsert import WikiUpsertResult, run_wiki_upsert


@dataclass
class DreamReport:
    run_id: str
    started_at: str
    finished_at: str = ""
    correct: dict = field(default_factory=dict)
    gap_fill_pre: dict = field(default_factory=dict)
    wiki_upsert: dict = field(default_factory=dict)
    gap_fill_post: dict = field(default_factory=dict)
    promote: dict = field(default_factory=dict)
    snapshot_dir: str = ""
    audit_path: str = ""
    notes: list[str] = field(default_factory=list)


def _snapshot(root: MemoryRoot, run_id: str) -> Path:
    dest = root.dream_snapshots / run_id
    dest.mkdir(parents=True, exist_ok=True)
    for name in ("MEMORY.md", "notes", "wiki", "meta"):
        src = root.root / name
        if not src.exists():
            continue
        target = dest / name
        if src.is_dir():
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(src, target)
        else:
            shutil.copy2(src, target)
    return dest


def run_dreaming(root: MemoryRoot | str, *, goals: list[str] | None = None) -> DreamReport:
    mr = root if isinstance(root, MemoryRoot) else MemoryRoot(root)
    mr.ensure_layout()
    run_id = f"dream_{time.strftime('%Y%m%dT%H%M%S')}_{uuid.uuid4().hex[:6]}"
    report = DreamReport(run_id=run_id, started_at=time.strftime("%Y-%m-%dT%H:%M:%S%z"))

    snap = _snapshot(mr, run_id)
    report.snapshot_dir = str(snap)

    transcripts = TranscriptStore(mr)
    notes = NoteStore(mr)
    wiki = WikiStore(mr)
    injected = InjectedStore(mr)

    c: CorrectResult = run_correct(notes, transcripts)
    report.correct = asdict(c)

    g1: GapFillResult = run_gap_fill(wiki, create_stubs=False)
    report.gap_fill_pre = asdict(g1)

    w: WikiUpsertResult = run_wiki_upsert(notes, wiki, transcripts=transcripts)
    report.wiki_upsert = asdict(w)

    g2: GapFillResult = run_gap_fill(wiki, create_stubs=False)
    report.gap_fill_post = asdict(g2)

    p: PromoteResult = run_promote(notes, wiki, injected, goals=goals)
    report.promote = asdict(p)

    report.notes.append(
        "D4 goal-evolve not run in MVP "
        "(needs eval-failure feedback loop; see article LAB acquisition)."
    )
    report.notes.append(
        "Multi-agent concurrent write governance (single-writer / locks / "
        "verbatim retention) is not implemented in this MVP."
    )

    report.finished_at = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    audit = mr.dream_audits / f"{run_id}.json"
    audit.write_text(json.dumps(asdict(report), indent=2) + "\n", encoding="utf-8")
    report.audit_path = str(audit)

    md = mr.dream_audits / f"{run_id}.diff.md"
    fence = chr(96) * 3
    parts = [
        f"# Dreaming audit {run_id}",
        "",
        f"- started: {report.started_at}",
        f"- finished: {report.finished_at}",
        f"- snapshot: {report.snapshot_dir}",
        "",
        "## D1 Correct",
        fence + "json",
        json.dumps(report.correct, indent=2),
        fence,
        "",
        "## D5 Gap fill (pre)",
        fence + "json",
        json.dumps(report.gap_fill_pre, indent=2),
        fence,
        "",
        "## D2 Wiki upsert",
        fence + "json",
        json.dumps(report.wiki_upsert, indent=2),
        fence,
        "",
        "## D5 Gap fill (post)",
        fence + "json",
        json.dumps(report.gap_fill_post, indent=2),
        fence,
        "",
        "## D3 Promote",
        fence + "json",
        json.dumps(report.promote, indent=2),
        fence,
        "",
        "## Notes",
    ]
    parts.extend(f"- {n}" for n in report.notes)
    parts.append("")
    md.write_text("\n".join(parts), encoding="utf-8")
    return report
