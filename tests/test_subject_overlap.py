"""Regression: correction requires overlap of the subject (place/entity described)."""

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


class SubjectOverlapTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dream-subject-"))
        self.root = MemoryRoot(self.tmp)
        self.root.ensure_layout()
        self._n = 0

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, claim, text, *, kind="fact", src=True):
        self._n += 1
        s = Session.start(self.root, f"ss{self._n}")
        ev = s.log(actor="tool", type="message", content={"text": text})
        n = s.note_draft(
            title="t", claim=claim, kind=kind,
            sources=[ev.pointer()] if src else [], tags=["waterfront"],
        )
        s.note_commit(n.id)
        s.close()
        run_dreaming(self.root)
        return s.notes.get(n.id).claim

    def _both(self, claim, text, *, kind="fact"):
        return [self._run(claim, text, kind=kind, src=s) for s in (True, False)]

    def test_different_places_sharing_generic_words_unchanged(self):
        cases = [
            ("The salt store faces the east end of Amber Lane.", "The ferry office faces the west end of Alder Quay."),
            ("The salt store faces the east side of Amber Lane and is closed.", "The ferry office faces the west side of Alder Quay and is closed."),
            ("The salt store, facing the east end of Amber Lane, has been restored.", "The ferry office faces the west end of Alder Quay."),
            ("The salt store facing the east side of Amber Lane.", "The ferry office facing the west side of Alder Quay."),
            ("The cooperage entrance faces the west side of Tanner Wharf.", "The chandlery entrance faces the east side of Beacon Steps."),
            ("The tannery is on the west side of Oak Avenue.", "The pharmacy is on the east side of Oak Avenue."),
            ("The tannery faces the south side of Sable Yard.", "The observatory faces the north side of Heron Slip."),
            ("The granary sits on the west side of Mill Pond.", "The chapel sits on the east side of Orchard Lane."),
            ("The windmill stands north of Barley Field.", "The lighthouse stands south of Gull Rock."),
        ]
        for claim, text in cases:
            for out in self._both(claim, text):
                with self.subTest(claim=claim):
                    self.assertEqual(out, claim)

    def test_same_place_still_corrected(self):
        cases = [
            ("The lighthouse, facing the west end of Umber Docks, has been restored.", "The lighthouse, facing the east end of Umber Docks, has been restored.", "east"),
            ("Mt. Moon entrance is west of the PokéCenter", "Mt. Moon entrance is east of the PokéCenter", "east"),
            ("The salt store faces the east end of Amber Lane.", "The salt store faces the west end of Amber Lane.", "west"),
            ("The pharmacy is on the west side of Oak Avenue", "The pharmacy is on the east side of Oak Avenue.", "east"),
            ("The granary sits on the west side of Mill Pond.", "The granary sits on the east side of Mill Pond.", "east"),
            ("The windmill stands north of Barley Field.", "The windmill stands south of Barley Field.", "south"),
            ("The atelier faces the south side of Cobalt Quay.", "The atelier faces the north side of Cobalt Quay.", "north"),
        ]
        for claim, text, want in cases:
            for out in self._both(claim, text):
                with self.subTest(claim=claim):
                    self.assertIn(want, out.lower())

    def test_routes_plans_correct_notes_unchanged(self):
        route = "Go through the west side of Lantern Wharf to reach the boathouse."
        for out in self._both(route, "The boathouse is on the east side of Lantern Wharf."):
            self.assertEqual(out, route)
        plan = "Reach the pharmacy by going through Oak Avenue from the west."
        for out in self._both(plan, "The pharmacy is on the east side of Oak Avenue.", kind="plan"):
            self.assertEqual(out, plan)
        ok = "The salt store faces the east end of Amber Lane."
        for out in self._both(ok, ok):
            self.assertEqual(out, ok)


if __name__ == "__main__":
    unittest.main()
