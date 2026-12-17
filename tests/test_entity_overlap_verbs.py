"""Regression: shared location/orientation verbs are not shared entities."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dream_memory.dreaming import run_dreaming
from dream_memory.paths import MemoryRoot
from dream_memory.session import Session


class EntityOverlapVerbTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dream-verbs-"))
        self.root = MemoryRoot(self.tmp)
        self.root.ensure_layout()
        self._n = 0

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, claim, text, *, kind="fact", src=True):
        self._n += 1
        s = Session.start(self.root, f"sv{self._n}")
        ev = s.log(actor="tool", type="message", content={"text": text})
        n = s.note_draft(
            title="t", claim=claim, kind=kind,
            sources=[ev.pointer()] if src else [], tags=["quarter"],
        )
        s.note_commit(n.id)
        s.close()
        run_dreaming(self.root)
        return s.notes.get(n.id).claim

    def test_different_places_not_rewritten(self):
        cases = [
            ("The tannery faces the south side of Sable Yard.", "The observatory faces the north side of Heron Slip."),
            ("The granary sits on the west side of Mill Pond.", "The chapel sits on the east side of Orchard Lane."),
            ("The windmill stands north of Barley Field.", "The lighthouse stands south of Gull Rock."),
        ]
        for claim, text in cases:
            for src in (True, False):
                with self.subTest(claim=claim, src=src):
                    self.assertEqual(self._run(claim, text, src=src), claim)

    def test_same_place_still_corrected(self):
        cases = [
            ("The pharmacy is on the west side of Oak Avenue", "The pharmacy is on the east side of Oak Avenue.", "east"),
            ("The granary sits on the west side of Mill Pond.", "The granary sits on the east side of Mill Pond.", "east"),
            ("The windmill stands north of Barley Field.", "The windmill stands south of Barley Field.", "south"),
            ("The atelier faces the south side of Cobalt Quay.", "The atelier faces the north side of Cobalt Quay.", "north"),
        ]
        for claim, text, want in cases:
            for src in (True, False):
                with self.subTest(claim=claim, src=src):
                    self.assertIn(want, self._run(claim, text, src=src).lower())

    def test_routes_plans_and_correct_notes_unchanged(self):
        route = "Go through the west side of Lantern Wharf to reach the boathouse."
        self.assertEqual(self._run(route, "The boathouse is on the east side of Lantern Wharf."), route)
        route2 = "Head past the south side of Rowan Gate toward the chapel."
        self.assertEqual(self._run(route2, "The chapel is on the north side of Rowan Gate.", src=False), route2)
        plan = "Reach the pharmacy by going through Oak Avenue from the west."
        self.assertEqual(self._run(plan, "The pharmacy is on the east side of Oak Avenue.", kind="plan"), plan)
        ok = "The granary sits on the east side of Mill Pond."
        self.assertEqual(self._run(ok, ok), ok)
        ok2 = "The tannery faces the south side of Sable Yard."
        self.assertEqual(self._run(ok2, ok2, src=False), ok2)


if __name__ == "__main__":
    unittest.main()
