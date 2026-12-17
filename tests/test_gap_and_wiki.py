"""Wiki upsert + gap-fill alias repair."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dream_memory.dreaming.gap_fill import run_gap_fill
from dream_memory.paths import MemoryRoot
from dream_memory.wiki import WikiPage, WikiStore


class GapTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dream-gap-"))
        self.root = MemoryRoot(self.tmp)
        self.root.ensure_layout()
        self.wiki = WikiStore(self.root)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_repoint_escrow_alias(self):
        self.wiki.upsert(
            WikiPage(
                slug="buyer-form-escrow-agreement",
                title="Buyer Form Escrow Agreement",
                body="# Buyer Form\n\nTerms.\n",
                sources=["file:corpus/buyer.pdf"],
            )
        )
        self.wiki.upsert(
            WikiPage(
                slug="deal-overview",
                title="Deal Overview",
                body="# Deal\n\nSee [[escrow-agreement]] for terms.\n",
                sources=[],
            )
        )
        broken = self.wiki.broken_links()
        self.assertTrue(any(b["to"] == "escrow-agreement" for b in broken))

        result = run_gap_fill(self.wiki, create_stubs=False)
        self.assertIn(("escrow-agreement", "buyer-form-escrow-agreement"), result.repoints)
        page = self.wiki.get("deal-overview")
        self.assertIn("[[buyer-form-escrow-agreement]]", page.body)
        self.assertNotIn("[[escrow-agreement]]", page.body)


if __name__ == "__main__":
    unittest.main()
