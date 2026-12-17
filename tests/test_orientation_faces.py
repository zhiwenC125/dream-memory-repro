"""Regression: orientation verbs (faces) count as location statements."""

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


class OrientationFacesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dream-faces-"))
        self.root = MemoryRoot(self.tmp)
        self.root.ensure_layout()
        self._n = 0

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, claim, text, *, kind="fact", src=True):
        self._n += 1
        s = Session.start(self.root, f"sf{self._n}")
        ev = s.log(actor="tool", type="message", content={"text": text})
        n = s.note_draft(
            title="t", claim=claim, kind=kind,
            sources=[ev.pointer()] if src else [], tags=["district"],
        )
        s.note_commit(n.id)
        s.close()
        run_dreaming(self.root)
        return s.notes.get(n.id)

    def test_classify_faces_is_location_not_plan(self):
        self.assertEqual(classify_statement("The atelier faces the south side of Cobalt Quay."), "location")
        self.assertEqual(classify_statement("The museum entrance faces the east side of Cedar Lane."), "location")
        self.assertEqual(classify_statement("The observatory overlooks the west side of Juniper Rise."), "location")

    def test_atelier_faces_with_source(self):
        f = self._run(
            "The atelier faces the south side of Cobalt Quay.",
            "The atelier faces the north side of Cobalt Quay.",
        )
        self.assertIn("north", f.claim.lower())

    def test_atelier_faces_without_source(self):
        f = self._run(
            "The atelier faces the south side of Cobalt Quay.",
            "Notes. The atelier faces the north side of Cobalt Quay. End.",
            src=False,
        )
        self.assertIn("north", f.claim.lower())
        self.assertTrue(f.sources)

    def test_museum_entrance_faces_with_and_without_source(self):
        f1 = self._run(
            "The museum entrance faces the west side of Cedar Lane.",
            "The museum entrance faces the east side of Cedar Lane.",
        )
        self.assertIn("east", f1.claim.lower())
        f2 = self._run(
            "The museum entrance faces the west side of Cedar Lane.",
            "The museum entrance faces the east side of Cedar Lane.",
            src=False,
        )
        self.assertIn("east", f2.claim.lower())

    def test_plan_and_pharmacy_still_behave(self):
        plan = "Reach the pharmacy by going through Oak Avenue from the west."
        f = self._run(plan, "The pharmacy is on the east side of Oak Avenue.", kind="plan")
        self.assertEqual(f.claim, plan)
        g = self._run("The pharmacy is on the west side of Oak Avenue", "The pharmacy is on the east side of Oak Avenue.")
        self.assertIn("east", g.claim.lower())
        h = self._run(
            "The pharmacy is on the west side of Oak Avenue",
            "The pharmacy is on the east side of Oak Avenue.",
            src=False,
        )
        self.assertIn("east", h.claim.lower())


if __name__ == "__main__":
    unittest.main()
