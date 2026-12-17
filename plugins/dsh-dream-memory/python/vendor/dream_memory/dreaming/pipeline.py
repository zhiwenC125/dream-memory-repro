"""Dreaming orchestrator.

Phase order (architecture repro section 4.4):
  A snapshot -> B D1 correct -> C D5 gap-fill -> D D2 wiki -> E D5 again
  -> F D3 promote -> G D4 goal-evolve (gated) -> H audit
Optional: prune after wiki; vector index rebuild.
"""

from __future__ import annotations

import json
import shutil
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..budget import BudgetLimits
from ..injected import InjectedStore
from ..notes import NoteStore
from ..paths import MemoryRoot
from ..transcripts import TranscriptStore
from ..vector_index import VectorIndex
from ..wiki import WikiStore
from .adapters import JudgeAdapter, get_default_judge
from .correct import CorrectResult, run_correct
from .gap_fill import GapFillResult, run_gap_fill
from .goal_evolve import GoalEvolveResult, run_goal_evolve
from .promote import PromoteResult, run_promote
from .prune import PruneResult, run_prune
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
    goal_evolve: dict = field(default_factory=dict)
    prune: dict = field(default_factory=dict)
    vector_index_docs: int = 0
    budget_limits: dict = field(default_factory=dict)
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


def run_dreaming(
    root: MemoryRoot | str,
    *,
    goals: list[str] | None = None,
    judge: JudgeAdapter | None = None,
    run_d4: bool = True,
    d4_auto_apply: bool = False,
    d4_rebuild: bool = False,
    run_prune_pass: bool = False,
    rebuild_vectors: bool = True,
    acquire_lock: bool = True,
) -> DreamReport:
    mr = root if isinstance(root, MemoryRoot) else MemoryRoot(root)
    mr.ensure_layout()
    lock_token = None
    if acquire_lock:
        from .governance import LockError, acquire_exclusive_lock_file
        import uuid as _uuid
        lock_path = mr.dreaming / "locks" / "dreaming.lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock_token = _uuid.uuid4().hex
        try:
            acquire_exclusive_lock_file(
                lock_path,
                {"token": lock_token, "owner": "dream:pipeline"},
                lease_seconds=3600,
                agent_id="dream:pipeline",
            )
        except LockError as exc:
            raise RuntimeError(f"dreaming already running for this memory-root: {exc}") from exc
    try:
        return _run_dreaming_body(
            mr,
            goals=goals,
            judge=judge,
            run_d4=run_d4,
            d4_auto_apply=d4_auto_apply,
            d4_rebuild=d4_rebuild,
            run_prune_pass=run_prune_pass,
            rebuild_vectors=rebuild_vectors,
        )
    finally:
        if lock_token is not None:
            lock_path = mr.dreaming / "locks" / "dreaming.lock"
            try:
                if lock_path.exists():
                    import json as _json
                    cur = _json.loads(lock_path.read_text(encoding="utf-8"))
                    if cur.get("token") == lock_token:
                        lock_path.unlink()
            except OSError:
                pass


def _run_dreaming_body(
    mr: MemoryRoot,
    *,
    goals: list[str] | None = None,
    judge=None,
    run_d4: bool = True,
    d4_auto_apply: bool = False,
    d4_rebuild: bool = False,
    run_prune_pass: bool = False,
    rebuild_vectors: bool = True,
) -> DreamReport:
    limits = BudgetLimits.from_root(mr)
    run_id = f"dream_{time.strftime('%Y%m%dT%H%M%S')}_{uuid.uuid4().hex[:6]}"
    report = DreamReport(run_id=run_id, started_at=time.strftime("%Y-%m-%dT%H:%M:%S%z"))
    report.budget_limits = {"max_lines": limits.max_lines, "max_bytes": limits.max_bytes}

    snap = _snapshot(mr, run_id)
    report.snapshot_dir = str(snap)

    transcripts = TranscriptStore(mr)
    notes = NoteStore(mr)
    wiki = WikiStore(mr)
    injected = InjectedStore(mr, limits=limits)
    adapter = judge or get_default_judge()

    c: CorrectResult = run_correct(notes, transcripts, judge=adapter)
    report.correct = asdict(c)

    g1: GapFillResult = run_gap_fill(wiki, create_stubs=False)
    report.gap_fill_pre = asdict(g1)

    w: WikiUpsertResult = run_wiki_upsert(notes, wiki, transcripts=transcripts)
    report.wiki_upsert = asdict(w)

    g2: GapFillResult = run_gap_fill(wiki, create_stubs=False)
    report.gap_fill_post = asdict(g2)

    p: PromoteResult = run_promote(notes, wiki, injected, goals=goals)
    report.promote = asdict(p)

    if run_prune_pass:
        pr: PruneResult = run_prune(mr, delete=False)
        report.prune = asdict(pr)

    if run_d4:
        d4: GoalEvolveResult = run_goal_evolve(
            mr,
            auto_apply=d4_auto_apply,
            rebuild=d4_rebuild,
            judge=adapter,
            notes=notes,
            wiki=wiki,
            transcripts=transcripts,
        )
        report.goal_evolve = asdict(d4)
        if d4.failures_seen == 0:
            report.notes.append("D4: no eval-failure signals; skipped apply.")
        elif d4.gated:
            report.notes.append("D4: proposal gated (auto_apply=False).")
        elif d4.applied:
            report.notes.append("D4: instructions applied.")
    else:
        report.notes.append("D4: disabled for this run.")

    if rebuild_vectors:
        vidx = VectorIndex(root=mr)
        report.vector_index_docs = vidx.rebuild_from_memory_root(mr)

    report.notes.append(
        "Offline rule judge is not Claude's judgment; set DREAM_MEMORY_LLM_URL for HttpLLMJudge."
    )
    report.notes.append(
        "Compaction and weight learning are intentionally out of scope (article excludes them)."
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
        f"- budget: {report.budget_limits}",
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
        "## D4 Goal evolve",
        fence + "json",
        json.dumps(report.goal_evolve, indent=2),
        fence,
        "",
        "## Prune",
        fence + "json",
        json.dumps(report.prune, indent=2),
        fence,
        "",
        "## Notes",
    ]
    parts.extend(f"- {n}" for n in report.notes)
    parts.append("")
    md.write_text("\n".join(parts), encoding="utf-8")
    return report
