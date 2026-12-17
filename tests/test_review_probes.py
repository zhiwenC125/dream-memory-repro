"""Regression tests for Blorky review probes P1/P3/P4/P5/P6."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dream_memory.budget import within_budget
from dream_memory.dreaming import run_dreaming
from dream_memory.dreaming.gap_fill import run_gap_fill
from dream_memory.dreaming.wiki_upsert import WikiUpsertResult, _merge_duplicates
from dream_memory.paths import MemoryRoot
from dream_memory.session import Session
from dream_memory.wiki import WikiPage, WikiStore


class ReviewProbeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dream-probe-"))
        self.root = MemoryRoot(self.tmp)
        self.root.ensure_layout()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_p1_correct_from_plain_transcript_text(self):
        s = Session.start(self.root, "s1")
        ev = s.log(
            actor="tool",
            type="message",
            content={
                "text": "The PokéCenter is on the west side of Mt. Moon."
            },
        )
        n = s.note_draft(
            title="d",
            claim="The PokéCenter is on the east side of Mt. Moon",
            sources=[ev.pointer()],
            tags=["nav"],
        )
        s.note_commit(n.id)
        s.close()
        r = run_dreaming(self.root)
        self.assertGreaterEqual(r.correct["corrected"], 1)
        fixed = s.notes.get(n.id)
        self.assertIsNotNone(fixed)
        self.assertIn("west", fixed.claim.lower())

    def test_p3_correct_note_without_sources_via_search(self):
        s = Session.start(self.root, "s1")
        s.log(
            actor="tool",
            type="message",
            content={
                "text": "The PokéCenter is on the west side of Mt. Moon."
            },
        )
        n = s.note_draft(
            title="d",
            claim="The PokéCenter is on the east side of Mt. Moon",
            sources=[],
            tags=["nav"],
        )
        s.note_commit(n.id)
        s.close()
        r = run_dreaming(self.root)
        self.assertGreaterEqual(r.correct["corrected"], 1)
        fixed = s.notes.get(n.id)
        self.assertIn("west", fixed.claim.lower())
        self.assertTrue(fixed.sources)

    def test_p4_wiki_incremental_preserves_manual_edit(self):
        s = Session.start(self.root, "s1")
        n = s.note_draft(
            title="a",
            claim="Alpha claim",
            sources=[],
            tags=["topic"],
        )
        s.note_commit(n.id)
        s.close()
        run_dreaming(self.root)
        w = WikiStore(self.root)
        p = w.get("topic")
        self.assertIsNotNone(p)
        p.body += "\nMANUAL EDIT BY HUMAN\n"
        w.upsert(p, writer="dream:wiki_upsert")
        run_dreaming(self.root)
        body = w.get("topic").body
        self.assertIn("MANUAL EDIT BY HUMAN", body)
        self.assertIn("Alpha claim", body)

    def test_p5_no_false_repoint_and_no_unsourced_stubs(self):
        w = WikiStore(self.root)
        w.upsert(
            WikiPage(
                slug="contract-a",
                title="A",
                body="# A\n\nSee [[contract]] and [[totally-unknown-page]].\n",
            )
        )
        res = run_gap_fill(w, create_stubs=True)
        body = w.get("contract-a").body
        self.assertIn("[[contract]]", body)
        self.assertNotIn("See [[contract-a]]", body)
        self.assertEqual(res.repoints, [])
        self.assertEqual(res.stubs_created, [])
        self.assertIn("totally-unknown-page", res.unresolved)
        self.assertIsNone(w.get("totally-unknown-page"))
        self.assertIsNone(w.get("contract"))

    def test_p5_confirmed_alias_still_repoints(self):
        w = WikiStore(self.root)
        w.upsert(
            WikiPage(
                slug="buyer-form-escrow-agreement",
                title="Buyer Form Escrow Agreement",
                body="# Buyer\n",
            )
        )
        w.upsert(
            WikiPage(
                slug="deal",
                title="Deal",
                body="# Deal\n\nSee [[escrow-agreement]].\n",
            )
        )
        res = run_gap_fill(w)
        self.assertIn(
            ("escrow-agreement", "buyer-form-escrow-agreement"),
            res.repoints,
        )
        self.assertIn("[[buyer-form-escrow-agreement]]", w.get("deal").body)

    def test_p6_overflow_keeps_rules_and_usable_index(self):
        s = Session.start(self.root, "s1")
        ev = s.log(actor="agent", type="message", content={"text": "x"})
        for i in range(250):
            n = s.note_draft(
                title=f"n{i}",
                claim=f"Rule number {i} " + "detail " * 10,
                status="verified",
                sources=[ev.pointer()],
            )
            s.note_commit(n.id)
        s.close()
        r = run_dreaming(self.root)
        mem = self.root.memory_md.read_text(encoding="utf-8")
        self.assertTrue(r.promote["within_budget"])
        self.assertTrue(within_budget(mem))
        self.assertIn("# Standing Rules (verified only)", mem)
        self.assertIn("# Memory Index", mem)
        rules_part = mem.split(
            "# Standing Rules (verified only)", 1
        )[1].split("# Memory Index", 1)[0]
        self.assertTrue(
            any(ln.strip().startswith("- [") for ln in rules_part.splitlines())
        )
        usable = (
            "(demoted)" in mem
            or "(more)" in mem
            or "search notes" in mem.lower()
        )
        self.assertTrue(usable)

    def test_p6_overflow_400(self):
        s = Session.start(self.root, "s1")
        ev = s.log(actor="agent", type="message", content={"text": "x"})
        for i in range(400):
            n = s.note_draft(
                title=f"n{i}",
                claim=f"Rule number {i} " + "detail " * 10,
                status="verified",
                sources=[ev.pointer()],
            )
            s.note_commit(n.id)
        s.close()
        run_dreaming(self.root)
        mem = self.root.memory_md.read_text(encoding="utf-8")
        self.assertTrue(within_budget(mem))
        rules_part = mem.split(
            "# Standing Rules (verified only)", 1
        )[1].split("# Memory Index", 1)[0]
        self.assertTrue(
            any(ln.strip().startswith("- [") for ln in rules_part.splitlines())
        )
        self.assertTrue("(more)" in mem or "(demoted)" in mem)


    def test_p5c_alias_merge_keeps_outside_claims_without_manual(self):
        """P5c: alias body outside claims survives merge even without MANUAL."""
        w = WikiStore(self.root)
        w.upsert(
            WikiPage(
                slug="mt-moon",
                title="Mt Moon",
                body=(
                    "# Mt Moon\n\n## Claims\n<!-- dream:claims -->\n"
                    "- (verified) canon claim → notes:n1\n<!-- /dream:claims -->\n"
                ),
            )
        )
        w.upsert(
            WikiPage(
                slug="mt-moon-entrance",
                title="Entrance",
                body=(
                    "# Entrance\n\nHUMAN ONLY CONTENT ON ALIAS\n\n## Claims\n"
                    "<!-- dream:claims -->\n- (verified) alias claim → notes:n2\n"
                    "<!-- /dream:claims -->\n"
                ),
            )
        )
        self.assertNotIn("MANUAL", w.get("mt-moon-entrance").body)
        res = WikiUpsertResult()
        _merge_duplicates(w, res)
        self.assertIn(("mt-moon-entrance", "mt-moon"), res.merged_duplicates)
        body = w.get("mt-moon").body
        self.assertIn("HUMAN ONLY CONTENT ON ALIAS", body)
        self.assertIn("alias claim", body)
        self.assertIn("canon claim", body)
        self.assertIsNone(w.get("mt-moon-entrance"))

        # Second merge must not duplicate text already on the canonical page.
        w.upsert(
            WikiPage(
                slug="mt-moon-entrance",
                title="Entrance",
                body="# Entrance\n\nHUMAN ONLY CONTENT ON ALIAS\n",
            )
        )
        res2 = WikiUpsertResult()
        _merge_duplicates(w, res2)
        body2 = w.get("mt-moon").body
        self.assertEqual(body2.count("HUMAN ONLY CONTENT ON ALIAS"), 1)



if __name__ == "__main__":
    unittest.main()
