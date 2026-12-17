"""Budget gate: 200 lines / 25 KB."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dream_memory.budget import (
    MAX_BYTES,
    MAX_LINES,
    BudgetLimits,
    assert_within_budget,
    measure,
    trim_to_budget,
    within_budget,
)


class BudgetTests(unittest.TestCase):
    def test_limits_match_article(self):
        self.assertEqual(MAX_LINES, 200)
        self.assertEqual(MAX_BYTES, 25_600)

    def test_trim_by_lines(self):
        text = "\n".join(f"line-{i}" for i in range(250)) + "\n"
        r = trim_to_budget(text, BudgetLimits(max_lines=200, max_bytes=10_000_000))
        self.assertTrue(r.truncated)
        self.assertEqual(r.hit_limit, "lines")
        self.assertEqual(r.lines_kept, 200)

    def test_trim_by_bytes(self):
        # One long line exceeds bytes before line count.
        text = "x" * 3000 + "\n" + "y" * 100
        r = trim_to_budget(text, BudgetLimits(max_lines=50, max_bytes=2500))
        self.assertTrue(r.truncated)
        self.assertEqual(r.hit_limit, "bytes")
        self.assertLessEqual(r.bytes_kept, 2500)

    def test_assert_fail_closed(self):
        huge = "\n".join(["rule"] * 201)
        with self.assertRaises(ValueError):
            assert_within_budget(huge, BudgetLimits(max_lines=200, max_bytes=10_000_000))

    def test_within_budget_ok(self):
        text = "# hi\n- a\n"
        self.assertTrue(within_budget(text))
        n_lines, n_bytes = measure(text)
        self.assertGreater(n_lines, 0)
        self.assertGreater(n_bytes, 0)


if __name__ == "__main__":
    unittest.main()
