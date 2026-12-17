"""D4: Goal-directed instruction evolution.

Cycle: eval failure → reflect → propose instruction edits → gate →
save instructions (with history) → rebuild wiki via D2 → re-evaluate → audit.

Does NOT claim LAB 41/57 or 57/57 as scores produced by this project.
Offline reflection is NOT Claude's judgment.
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..notes import NoteStore
from ..paths import MemoryRoot
from ..transcripts import TranscriptStore
from ..wiki import WikiStore
from .adapters import JudgeAdapter, OfflineRuleJudge, get_default_judge
from .instructions import (
    DEFAULT_INSTRUCTIONS,
    load_instructions,
    load_policy,
    parse_instructions,
    save_instructions,
)
from .wiki_upsert import WikiUpsertResult, run_wiki_upsert


@dataclass
class GoalEvolveResult:
    failures_seen: int = 0
    proposed: bool = False
    applied: bool = False
    gated: bool = False
    rebuilt: bool = False
    reevaluated: bool = False
    instructions_path: str = ""
    proposal_path: str = ""
    history_stamp: str = ""
    old_policy: dict = field(default_factory=dict)
    new_policy: dict = field(default_factory=dict)
    reeval: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    wiki_upsert: dict = field(default_factory=dict)
    audit_path: str = ""


def failures_path(root: MemoryRoot) -> Path:
    return root.meta / "eval_failures.jsonl"


def load_failures(root: MemoryRoot) -> list[dict]:
    path = failures_path(root)
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        out.append(json.loads(line))
    return out


def append_failure(root: MemoryRoot, failure: dict) -> None:
    root.ensure_layout()
    path = failures_path(root)
    failure = dict(failure)
    failure.setdefault("at", time.strftime("%Y-%m-%dT%H:%M:%S%z"))
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(failure, ensure_ascii=False) + "\n")


def _reevaluate(wiki: WikiStore, failures: list[dict]) -> dict:
    """Simple local re-eval: count how many failure keywords appear as verbatim on pages."""
    bodies = "\n".join(p.body for p in wiki.list_pages()).lower()
    pages = {p.slug for p in wiki.list_pages()}
    checks = []
    ok = 0
    for f in failures:
        detail = str(f.get("detail") or f.get("message") or "")
        # Extract quoted spans or "clause:..." tokens
        import re
        spans = re.findall(r'"([^"]{3,80})"', detail)
        if not spans:
            spans = re.findall(r"clause:([A-Za-z0-9_-]+)", detail)
        hit = 0
        for sp in spans:
            if sp.lower() in bodies:
                hit += 1
        # Structural checks from evolved policy
        policy = load_policy(wiki.root)
        struct_ok = True
        if policy.mode == "per_entity":
            # Shared dump page should not hold many entities
            if "provisions" in pages and wiki.get("provisions"):
                # provisions as shared table is a smell under per_entity
                struct_ok = "Terms (verbatim)" in (wiki.get("provisions").body if wiki.get("provisions") else "")
        checks.append({"failure": f.get("id"), "spans_found": hit, "spans_total": len(spans), "struct_ok": struct_ok})
        if (not spans or hit > 0) and struct_ok:
            ok += 1
    return {
        "checks": checks,
        "ok": ok,
        "total": len(failures),
        "page_count": len(pages),
        "policy_mode": load_policy(wiki.root).mode,
        "note": "local heuristic re-eval; not Harvey LAB 41/57 or 57/57",
    }


def run_goal_evolve(
    root: MemoryRoot | str,
    *,
    auto_apply: bool = False,
    rebuild: bool = False,
    judge: JudgeAdapter | None = None,
    notes: NoteStore | None = None,
    wiki: WikiStore | None = None,
    transcripts: TranscriptStore | None = None,
) -> GoalEvolveResult:
    mr = root if isinstance(root, MemoryRoot) else MemoryRoot(root)
    mr.ensure_layout()
    # Ensure default instructions exist so D2 always has something to read
    from .instructions import instructions_path
    if not instructions_path(mr).exists():
        save_instructions(mr, DEFAULT_INSTRUCTIONS, reason="seed_default", gate="init")

    result = GoalEvolveResult()
    adapter = judge or get_default_judge()
    result.notes.append(
        f"judge={type(adapter).__name__}; offline rules are not Claude's judgment"
    )

    failures = [f for f in load_failures(mr) if not f.get("consumed")]
    result.failures_seen = len(failures)
    if not failures:
        result.notes.append("No unconsumed eval_failures.jsonl entries; D4 skipped.")
        return result

    current = load_instructions(mr)
    old_policy = parse_instructions(current)
    result.old_policy = old_policy.to_dict()
    proposed = current
    for failure in failures:
        proposed = adapter.reflect_failure(failure, proposed)

    # Mode comes from reflect_failure / failure_reflect (paraphrase-aware).
    result.proposed = True
    new_policy = parse_instructions(proposed)
    result.new_policy = new_policy.to_dict()
    stamp = time.strftime("%Y%m%dT%H%M%S")
    prop_path = mr.dream_audits / f"d4_proposal_{stamp}.md"
    prop_path.write_text(proposed if proposed.endswith("\n") else proposed + "\n", encoding="utf-8")
    result.proposal_path = str(prop_path)

    gate_meta = {
        "auto_apply": auto_apply,
        "failures": [f.get("id") or f.get("kind") for f in failures],
        "proposal_path": str(prop_path),
        "old_policy": result.old_policy,
        "new_policy": result.new_policy,
        "article_note": (
            "Harvey LAB figures 41/57 and 57/57 are from the Anthropic article, "
            "not scores produced by this reproduction."
        ),
    }
    (mr.dream_audits / (prop_path.stem + ".gate.json")).write_text(
        json.dumps(gate_meta, indent=2) + "\n", encoding="utf-8"
    )

    if not auto_apply:
        result.gated = True
        result.notes.append("D4 gated: proposal written; pass auto_apply=True to commit.")
        _write_audit(mr, result, stamp)
        return result

    ipath = save_instructions(
        mr, proposed, reason="d4_goal_evolve", gate="auto_apply" if auto_apply else "gated"
    )
    result.instructions_path = str(ipath)
    result.applied = True
    result.history_stamp = stamp

    # Mark failures consumed
    all_f = load_failures(mr)
    for f in all_f:
        if not f.get("consumed"):
            f["consumed"] = True
            f["consumed_by"] = stamp
    failures_path(mr).write_text(
        "".join(json.dumps(f, ensure_ascii=False) + "\n" for f in all_f),
        encoding="utf-8",
    )

    nstore = notes or NoteStore(mr)
    wstore = wiki or WikiStore(mr)
    tstore = transcripts or TranscriptStore(mr)

    if rebuild:
        wres: WikiUpsertResult = run_wiki_upsert(nstore, wstore, transcripts=tstore)
        result.wiki_upsert = {
            "pages_written": wres.pages_written,
            "slugs": wres.slugs,
            "instruction_mode": wres.instruction_mode,
            "merged_duplicates": wres.merged_duplicates,
        }
        result.rebuilt = True
        result.reeval = _reevaluate(wstore, failures)
        result.reevaluated = True
        result.notes.append(
            f"Wiki rebuilt under mode={wres.instruction_mode}; reeval={result.reeval.get('ok')}/{result.reeval.get('total')}"
        )

    _write_audit(mr, result, stamp)
    return result


def re_search_mode(text: str) -> bool:
    import re
    return bool(re.search(r"^mode:\s*\w+", text, re.I | re.M))


def _write_audit(mr: MemoryRoot, result: GoalEvolveResult, stamp: str) -> None:
    path = mr.dream_audits / f"d4_audit_{stamp}.json"
    path.write_text(json.dumps(asdict(result), indent=2) + "\n", encoding="utf-8")
    result.audit_path = str(path)
