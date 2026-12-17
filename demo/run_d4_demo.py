#!/usr/bin/env python3
"""Runnable D4 demo: eval failure -> gated proposal -> apply -> rebuild under new instructions.

Does NOT claim LAB 41/57 or 57/57 as scores from this project.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dream_memory.dreaming.goal_evolve import append_failure, run_goal_evolve
from dream_memory.dreaming.instructions import load_policy, save_instructions
from dream_memory.dreaming.wiki_upsert import run_wiki_upsert
from dream_memory.notes import NoteStore
from dream_memory.paths import MemoryRoot
from dream_memory.session import Session
from dream_memory.wiki import WikiStore


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="dream-d4-demo-"))
    try:
        mr = MemoryRoot(tmp)
        mr.ensure_layout()
        save_instructions(mr, "# Wiki\n\nMode: shared_summary\n", reason="seed", gate="demo")

        s = Session.start(mr, "demo")
        for name, fee in [("alpha-co", 100), ("beta-co", 200), ("gamma-co", 300)]:
            ev = s.log(actor="tool", type="message", content={"text": f"Contract {name} fee is {fee} USD"})
            n = s.note_draft(
                title=name,
                claim=f"Contract {name} fee is {fee} USD",
                sources=[ev.pointer()],
                tags=[f"entity:{name}", "contract"],
                status="verified",
            )
            s.note_commit(n.id)
        s.close()

        before = run_wiki_upsert(NoteStore(mr), WikiStore(mr))
        print("before mode", before.instruction_mode, "pages", before.slugs)

        append_failure(
            mr,
            {
                "id": "demo-shared-overwrite",
                "kind": "concurrent_overwrite",
                "detail": (
                    "Multiple agents wrote one shared provisions page; "
                    "contract clauses not kept verbatim; coverage incomplete."
                ),
            },
        )
        gated = run_goal_evolve(mr, auto_apply=False)
        assert gated.gated and gated.proposed, gated
        applied = run_goal_evolve(mr, auto_apply=True, rebuild=True)
        assert applied.applied and applied.rebuilt, applied
        pol = load_policy(mr)
        assert pol.mode == "per_entity", pol
        assert applied.wiki_upsert.get("instruction_mode") == "per_entity"
        print("after mode", pol.mode, "pages", applied.wiki_upsert.get("slugs"))
        print("D4 DEMO OK")
        print("note: article reports Harvey LAB 41/57 then 57/57; not produced here")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
