"""Round 4: no hardcoded demo related link; plans not rewritten into locations."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dream_memory.dreaming import run_dreaming
from dream_memory.dreaming.standin import classify_statement
from dream_memory.paths import MemoryRoot
from dream_memory.session import Session
from dream_memory.wiki import WikiStore


class Round4Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dream-r4-"))
        self.root = MemoryRoot(self.tmp)
        self.root.ensure_layout()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _note(self, claim, text, *, kind="fact", src=True, tags=None, verified=False):
        s = Session.start(self.root, "s_" + str(len(list(self.tmp.rglob("*.jsonl")))))
        ev = s.log(actor="tool", type="message", content={"text": text})
        n = s.note_draft(
            title="t",
            claim=claim,
            kind=kind,
            sources=[ev.pointer()] if src else [],
            tags=tags or ["misc"],
            status="hypothesis",
        )
        s.note_commit(n.id)
        s.close()
        return s, n

    def test_navigation_topic_gets_no_demo_link(self):
        self._note(
            "Trail maps are stored at the ranger desk.",
            "Trail maps are stored at the ranger desk.",
            tags=["navigation"],
        )
        self._note(
            "Ferry schedules change on holidays.",
            "Ferry schedules change on holidays.",
            tags=["navigation-ferry"],
        )
        run_dreaming(self.root)
        pages = WikiStore(self.root).list_pages()
        self.assertTrue(any(p.slug == "navigation" for p in pages))
        for p in pages:
            self.assertNotIn("mt-moon-entrance", p.body, p.slug)
            self.assertNotIn("mt-moon", p.body, p.slug)

    def test_related_link_comes_from_notes_only(self):
        self._note(
            "See the trailhead board [[trailhead-board]] for updates.",
            "See the trailhead board for updates.",
            tags=["navigation"],
        )
        run_dreaming(self.root)
        nav = WikiStore(self.root).get("navigation")
        self.assertIsNotNone(nav)
        self.assertIn("[[trailhead-board]]", nav.body)
        self.assertNotIn("mt-moon-entrance", nav.body)

    def test_plan_note_not_rewritten(self):
        s, n = self._note(
            "Reach the pharmacy by going through Oak Avenue from the west.",
            "The pharmacy is on the east side of Oak Avenue.",
            kind="plan",
            tags=["errands"],
        )
        run_dreaming(self.root)
        self.assertEqual(
            s.notes.get(n.id).claim,
            "Reach the pharmacy by going through Oak Avenue from the west.",
        )

    def test_route_sentence_without_plan_kind_not_rewritten(self):
        s, n = self._note(
            "Head north along Birch Lane to reach the bakery.",
            "The bakery is south of Birch Lane.",
            kind="fact",
            src=False,
            tags=["errands"],
        )
        run_dreaming(self.root)
        self.assertEqual(s.notes.get(n.id).claim, "Head north along Birch Lane to reach the bakery.")

    def test_pharmacy_oak_avenue_with_source(self):
        s, n = self._note(
            "The pharmacy is on the west side of Oak Avenue",
            "The pharmacy is on the east side of Oak Avenue.",
            tags=["shops"],
        )
        r = run_dreaming(self.root)
        self.assertGreaterEqual(r.correct["corrected"], 1)
        self.assertIn("east", s.notes.get(n.id).claim.lower())

    def test_pharmacy_oak_avenue_without_source(self):
        s, n = self._note(
            "The pharmacy is on the west side of Oak Avenue",
            "Weather was mild. The pharmacy is on the east side of Oak Avenue. Thanks.",
            src=False,
            tags=["shops"],
        )
        run_dreaming(self.root)
        fixed = s.notes.get(n.id)
        self.assertIn("east", fixed.claim.lower())
        self.assertTrue(fixed.sources)

    def test_classify_statement(self):
        self.assertEqual(classify_statement("Reach the library via Pine Road from the east"), "plan")
        self.assertEqual(classify_statement("The library is west of Pine Road"), "location")
        self.assertEqual(classify_statement("anything", kind="plan"), "plan")


if __name__ == "__main__":
    unittest.main()
