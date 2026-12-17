"""Regression: duplicate merge keeps distinct claims sharing one notes: pointer."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dream_memory.dreaming.wiki_upsert import (
    WikiUpsertResult,
    _merge_duplicates,
    discover_duplicate_pairs,
)
from dream_memory.paths import MemoryRoot
from dream_memory.wiki import WikiPage, WikiStore


def _page(slug, title, claims, outside):
    body = (
        f"# {title}\n\n{outside}\n\n## Claims\n<!-- dream:claims -->\n"
        + "\n".join(claims)
        + "\n<!-- /dream:claims -->\n"
    )
    return WikiPage(slug=slug, title=title, body=body, sources=["notes:n9"])


class SharedPointerMergeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dream-sharedptr-"))
        self.root = MemoryRoot(self.tmp)
        self.root.ensure_layout()
        self.w = WikiStore(self.root)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_distinct_claims_same_pointer_both_survive(self):
        self.w.upsert(_page("harbor-lease", "Harbor Lease", ["- (verified) rent 12 → notes:n9"], "人工备注甲"))
        self.w.upsert(
            _page(
                "dock-rental-copy",
                "Dock Rental Copy",
                ["- (verified) deposit 3 → notes:n9"],
                "REVIEWED BY OPS",
            )
        )
        res = WikiUpsertResult()
        _merge_duplicates(self.w, res)
        self.assertEqual(res.merged_duplicates, [("dock-rental-copy", "harbor-lease")])
        body = self.w.get("harbor-lease").body
        self.assertIn("rent 12", body)
        self.assertIn("deposit 3", body)
        self.assertIn("人工备注甲", body)
        self.assertIn("REVIEWED BY OPS", body)
        self.assertNotIn("MANUAL", body)
        self.assertIsNone(self.w.get("dock-rental-copy"))

        # Second merge: alias reappears with same claims -> nothing duplicated.
        self.w.upsert(
            _page(
                "dock-rental-copy",
                "Dock Rental Copy",
                ["- (verified) deposit 3 → notes:n9", "- (verified) rent 12 → notes:n9"],
                "REVIEWED BY OPS",
            )
        )
        res2 = WikiUpsertResult()
        _merge_duplicates(self.w, res2)
        body2 = self.w.get("harbor-lease").body
        self.assertEqual(body2.count("deposit 3"), 1)
        self.assertEqual(body2.count("rent 12"), 1)
        self.assertEqual(body2.count("REVIEWED BY OPS"), 1)
        self.assertEqual(body2.count("人工备注甲"), 1)

    def test_similar_slugs_different_entities_not_merged(self):
        self.w.upsert(WikiPage(slug="contract", title="Contract Index", body="# Contract Index\n\nLinks only.\n"))
        self.w.upsert(WikiPage(slug="contract-a", title="Contract A", body="# Contract A\n\nFee 10.\n"))
        pairs = discover_duplicate_pairs(self.w)
        self.assertEqual([x for x in pairs if set(x[:2]) == {"contract", "contract-a"}], [])


if __name__ == "__main__":
    unittest.main()
