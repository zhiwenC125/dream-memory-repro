#!/usr/bin/env python3
"""End-to-end local demo (no API keys / no network model calls).

Loop:
  1) Session A writes transcript + notes (one note deliberately wrong)
  2) Dreaming corrects / builds wiki / promotes into MEMORY.md
  3) Session B starts and reads injected memory

Inspired by the article Mt. Moon / PokéCenter correction example, but
implemented with a deterministic stand-in judge.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dream_memory.dreaming import run_dreaming
from dream_memory.paths import MemoryRoot
from dream_memory.session import Session
from dream_memory.wiki import WikiPage


def main() -> int:
    memory_dir = ROOT / "demo" / "memory-root"
    if memory_dir.exists():
        shutil.rmtree(memory_dir)
    mr = MemoryRoot(memory_dir)
    mr.ensure_layout()

    print("=== Session A: explore + write notes ===")
    s1 = Session.start(mr, "ses_demo_a")
    print(f"Injected at start A: {s1.injected_load.lines} lines / {s1.injected_load.bytes} bytes")

    # Ground-truth observation in transcript (Dreaming will trust this).
    gt = s1.log(
        actor="tool",
        type="state_obs",
        content={
            "fact": "Mt. Moon entrance is east of the PokéCenter",
            "ground_truth": "Mt. Moon entrance is east of the PokéCenter",
            "correct_claim": "Mt. Moon entrance is east of the PokéCenter",
            "location": "Cerulean route",
        },
    )
    s1.log(
        actor="user",
        type="message",
        content={"text": "Remember where Mt. Moon is relative to the PokéCenter."},
    )

    # Deliberately wrong note (west instead of east) — mirrors article failure mode.
    wrong = s1.note_draft(
        title="Mt. Moon vs PokéCenter",
        claim="Mt. Moon entrance is west of the PokéCenter",
        kind="fact",
        status="hypothesis",
        sources=[gt.pointer()],
        evidence=f"- source {gt.pointer()} (agent misread)",
        tags=["navigation", "pokemon", "mt-moon"],
        scope="task",
    )
    s1.note_commit(wrong.id)

    # A second verified-ready note that is already correct.
    plan_evt = s1.log(
        actor="agent",
        type="message",
        content={"text": "Next goal: reach Cerulean City via Mt. Moon."},
    )
    good = s1.note_draft(
        title="Next navigation goal",
        claim="Reach Cerulean City by going through Mt. Moon",
        kind="plan",
        status="verified",
        sources=[plan_evt.pointer()],
        evidence=f"- {plan_evt.pointer()}",
        rule="Prefer Mt. Moon route when heading to Cerulean from Pewter.",
        tags=["navigation", "pokemon"],
        scope="task",
    )
    # bump promote score for ranking
    committed = s1.notes.get(good.id)
    # still staging until commit
    s1.note_commit(good.id)
    note_good = s1.notes.get(good.id)
    assert note_good is not None
    note_good.promote_score = 2.0
    note_good.access_count = 3
    s1.notes.save(note_good)

    # Seed a canonical wiki page so gap-fill can repoint mt-moon-entrance -> mt-moon
    s1.wiki.upsert(
        WikiPage(
            slug="mt-moon",
            title="Mt. Moon",
            body="# Mt. Moon\n\nCanonical location page.\n\n## Related\n- [[navigation]]\n",
            sources=[gt.pointer()],
            entity_type="concept",
            owners=["session:ses_demo_a"],
        )
    )

    s1.close()
    print(f"Session A wrote notes; wrong note id={wrong.id}")

    print("\n=== Dreaming (offline) ===")
    report = run_dreaming(mr, goals=["Reach Cerulean City"])
    print(json.dumps({
        "run_id": report.run_id,
        "correct": report.correct,
        "wiki_upsert": report.wiki_upsert,
        "gap_fill_post": {
            "broken_before": report.gap_fill_post.get("broken_before"),
            "broken_after": report.gap_fill_post.get("broken_after"),
            "repoints": report.gap_fill_post.get("repoints"),
            "stubs_created": report.gap_fill_post.get("stubs_created"),
        },
        "promote": report.promote,
        "audit_path": report.audit_path,
    }, indent=2))

    # Show corrected note
    fixed = s1.notes.get(wrong.id)
    print(f"\nCorrected note claim: {fixed.claim if fixed else None}")
    print(f"Corrected note status: {fixed.status if fixed else None}")

    mem = mr.memory_md.read_text(encoding="utf-8")
    print("\n=== MEMORY.md (L3) ===")
    print(mem)

    print("=== Session B: new session reads injected memory ===")
    s2 = Session.start(mr, "ses_demo_b")
    inj = s2.injected_load
    assert inj is not None
    print(f"Injected at start B: {inj.lines} lines / {inj.bytes} bytes (truncated={inj.truncated})")
    assert "east of the PokéCenter" in inj.text or "east of the Pokecenter" in inj.text.lower() or "east" in inj.text.lower()
    assert "Cerulean" in inj.text or "Reach Cerulean" in inj.text
    hits = s2.search("Mt. Moon", layers=["notes", "wiki", "transcripts"], k=5)
    print(f"Search hits: notes={len(hits['notes'])} wiki={len(hits['wiki'])} transcripts={len(hits['transcripts'])}")
    s2.close()

    print("\nDEMO OK")
    print(f"memory-root: {memory_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
