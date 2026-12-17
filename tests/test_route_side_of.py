"""Regression: route sentences containing 'side of' stay plans; faces stays location."""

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


class RouteSideOfTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dream-route-"))
        self.root = MemoryRoot(self.tmp)
        self.root.ensure_layout()
        self._n = 0

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, claim, text, *, kind="fact", src=True):
        self._n += 1
        s = Session.start(self.root, f"sr{self._n}")
        ev = s.log(actor="tool", type="message", content={"text": text})
        n = s.note_draft(
            title="t", claim=claim, kind=kind,
            sources=[ev.pointer()] if src else [], tags=["harbour"],
        )
        s.note_commit(n.id)
        s.close()
        run_dreaming(self.root)
        return s.notes.get(n.id)

    def test_route_with_side_of_classified_plan(self):
        self.assertEqual(
            classify_statement("Go through the west side of Lantern Wharf to reach the boathouse."),
            "plan",
        )
        self.assertEqual(
            classify_statement("Head past the south side of Rowan Gate toward the chapel."),
            "plan",
        )
        self.assertEqual(classify_statement("Walk along the north side of Tidal Causeway."), "plan")

    def test_lantern_route_unchanged_with_source(self):
        route = "Go through the west side of Lantern Wharf to reach the boathouse."
        f = self._run(route, "The boathouse is on the east side of Lantern Wharf.")
        self.assertEqual(f.claim, route)

    def test_rowan_route_unchanged_without_source(self):
        route = "Head past the south side of Rowan Gate toward the chapel."
        f = self._run(route, "The chapel is on the north side of Rowan Gate.", src=False)
        self.assertEqual(f.claim, route)

    def test_unsourced_lantern_route_unchanged(self):
        route = "Go through the west side of Lantern Wharf to reach the boathouse."
        f = self._run(route, "The boathouse is on the east side of Lantern Wharf.", src=False)
        self.assertEqual(f.claim, route)

    def test_kind_plan_always_skips(self):
        claim = "The boathouse is on the west side of Lantern Wharf."
        f = self._run(claim, "The boathouse is on the east side of Lantern Wharf.", kind="plan")
        self.assertEqual(f.claim, claim)

    def test_orientation_not_stolen_by_route_word(self):
        s = "The ferry terminal faces the south side of Mariner Point along the quay."
        self.assertEqual(classify_statement(s), "location")
        f = self._run(
            "The ferry terminal faces the south side of Mariner Point.",
            "The ferry terminal faces the north side of Mariner Point.",
            src=False,
        )
        self.assertIn("north", f.claim.lower())

    def test_faces_cases_still_corrected(self):
        f = self._run(
            "The atelier faces the south side of Cobalt Quay.",
            "The atelier faces the north side of Cobalt Quay.",
        )
        self.assertIn("north", f.claim.lower())
        g = self._run(
            "The museum entrance faces the west side of Cedar Lane.",
            "The museum entrance faces the east side of Cedar Lane.",
            src=False,
        )
        self.assertIn("east", g.claim.lower())
        self.assertEqual(classify_statement("The atelier faces the south side of Cobalt Quay."), "location")

    def test_existing_plan_and_copular_cases(self):
        plan = "Reach the pharmacy by going through Oak Avenue from the west."
        self.assertEqual(self._run(plan, "The pharmacy is on the east side of Oak Avenue.", kind="plan").claim, plan)
        a = self._run("The pharmacy is on the west side of Oak Avenue", "The pharmacy is on the east side of Oak Avenue.")
        self.assertIn("east", a.claim.lower())
        b = self._run(
            "The pharmacy is on the west side of Oak Avenue",
            "The pharmacy is on the east side of Oak Avenue.",
            src=False,
        )
        self.assertIn("east", b.claim.lower())


if __name__ == "__main__":
    unittest.main()
