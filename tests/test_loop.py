"""Full loop: session notes -> dreaming -> next session injection."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dream_memory.budget import within_budget
from dream_memory.dreaming import run_dreaming
from dream_memory.paths import MemoryRoot
from dream_memory.session import Session
from dream_memory.wiki import WikiPage


class LoopTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dream-memory-"))
        self.root = MemoryRoot(self.tmp)
        self.root.ensure_layout()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_session_dream_session(self):
        s1 = Session.start(self.root, "ses_t1")
        gt = s1.log(
            actor="tool",
            type="state_obs",
            content={
                "ground_truth": "Mt. Moon entrance is east of the PokéCenter",
                "correct_claim": "Mt. Moon entrance is east of the PokéCenter",
            },
        )
        wrong = s1.note_draft(
            title="dir",
            claim="Mt. Moon entrance is west of the PokéCenter",
            sources=[gt.pointer()],
            tags=["navigation"],
            status="hypothesis",
        )
        s1.note_commit(wrong.id)

        plan = s1.log(actor="agent", type="message", content={"text": "Go to Cerulean"})
        good = s1.note_draft(
            title="goal",
            claim="Reach Cerulean City via Mt. Moon",
            kind="plan",
            status="verified",
            sources=[plan.pointer()],
            tags=["navigation"],
        )
        s1.note_commit(good.id)
        g = s1.notes.get(good.id)
        g.promote_score = 5
        s1.notes.save(g)

        s1.wiki.upsert(
            WikiPage(
                slug="mt-moon",
                title="Mt. Moon",
                body="# Mt. Moon\n\nCanonical.\n",
                sources=[gt.pointer()],
            )
        )
        s1.close()

        report = run_dreaming(self.root, goals=["Reach Cerulean City"])
        self.assertGreaterEqual(report.correct["corrected"], 1)
        self.assertTrue(report.promote["within_budget"])

        fixed = s1.notes.get(wrong.id)
        self.assertIsNotNone(fixed)
        self.assertIn("east", fixed.claim.lower())
        self.assertEqual(fixed.status, "verified")

        mem = self.root.memory_md.read_text(encoding="utf-8")
        self.assertTrue(within_budget(mem))
        self.assertIn("Standing Rules", mem)

        s2 = Session.start(self.root, "ses_t2")
        text = s2.injected_load.text
        self.assertTrue(
            "east" in text.lower() or "Cerulean" in text or "Mt. Moon" in text
        )
        hits = s2.search("Cerulean", layers=["notes", "wiki"])
        self.assertTrue(hits["notes"] or hits["wiki"])
        s2.close()

    def test_verified_requires_source(self):
        s = Session.start(self.root, "ses_gate")
        with self.assertRaises(ValueError):
            s.note_draft(
                title="x",
                claim="no source",
                status="verified",
                sources=[],
            )


if __name__ == "__main__":
    unittest.main()
