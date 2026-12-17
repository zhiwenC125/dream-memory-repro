"""Promotion respects injected budget (fail-closed / eviction)."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dream_memory.budget import BudgetLimits, within_budget
from dream_memory.injected import InjectedStore
from dream_memory.notes import NoteStore
from dream_memory.paths import MemoryRoot


class PromoteBudgetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dream-budget-"))
        self.root = MemoryRoot(self.tmp)
        self.root.ensure_layout()
        self.notes = NoteStore(self.root)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_tiny_budget_evicts_to_index(self):
        # Many verified notes; tiny line budget forces demotion.
        for i in range(12):
            n = self.notes.draft(
                title=f"rule-{i}",
                claim=f"Standing rule number {i}: always check memory before acting on topic-{i}",
                sources=[f"transcript:ses_x#evt_{i}"],
                status="verified",
                kind="rule",
                tags=["ops"],
            )
            self.notes.commit(n.id)
            got = self.notes.get(n.id)
            got.promote_score = float(i)
            self.notes.save(got)

        limits = BudgetLimits(max_lines=25, max_bytes=25600)
        inj = InjectedStore(self.root, limits=limits)
        text = inj.rebuild_from_notes(self.notes.list_committed(), goals=["Stay under budget"])
        self.assertTrue(within_budget(text, limits))
        self.assertIn("Memory Index", text)
        self.assertIn("(demoted)", text)
        self.assertLessEqual(text.count("Standing rule number"), 12)


if __name__ == "__main__":
    unittest.main()
