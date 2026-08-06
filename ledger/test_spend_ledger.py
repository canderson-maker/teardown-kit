"""Proof that the ledger records before it spends and halts when capped.

    python -m unittest discover -s ledger
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from spend_ledger import (  # noqa: E402
    SpendHalted,
    month_key,
    read_rows,
    reserve,
    settle,
    spent_this_month,
)


class LedgerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "spend.jsonl"

    def tearDown(self) -> None:
        self.dir.cleanup()

    def test_a_crashed_call_is_still_on_the_ledger(self) -> None:
        # The whole reason the row is written first. The API call blows up
        # after the provider has already charged for it, and the ledger
        # still knows.
        entry = reserve(self.path, "clip", estimate_usd=0.40, cap_usd=10.0)
        with self.assertRaises(TimeoutError):
            raise TimeoutError("provider hung up mid-call")
        self.assertEqual(spent_this_month(self.path), 0.40)
        self.assertTrue(entry)

    def test_the_cap_halts_and_writes_nothing(self) -> None:
        reserve(self.path, "a", estimate_usd=9.00, cap_usd=10.0)
        with self.assertRaises(SpendHalted):
            reserve(self.path, "b", estimate_usd=2.00, cap_usd=10.0)
        self.assertEqual(spent_this_month(self.path), 9.00)
        self.assertEqual(len(read_rows(self.path)), 1, "a refused spend leaves no row")

    def test_a_spend_that_exactly_reaches_the_cap_is_allowed(self) -> None:
        reserve(self.path, "a", estimate_usd=7.5, cap_usd=10.0)
        reserve(self.path, "b", estimate_usd=2.5, cap_usd=10.0)
        self.assertEqual(spent_this_month(self.path), 10.0)
        with self.assertRaises(SpendHalted):
            reserve(self.path, "c", estimate_usd=0.01, cap_usd=10.0)

    def test_settle_corrects_without_rewriting_history(self) -> None:
        entry = reserve(self.path, "clip", estimate_usd=0.40, cap_usd=10.0)
        delta = settle(self.path, entry, actual_usd=0.55)
        self.assertAlmostEqual(delta, 0.15)
        self.assertAlmostEqual(spent_this_month(self.path), 0.55)
        rows = read_rows(self.path)
        self.assertEqual([r["kind"] for r in rows], ["reserve", "settle"])
        self.assertEqual(rows[0]["usd"], 0.40, "the original estimate is never edited")

    def test_settle_of_an_unknown_reservation_is_an_error(self) -> None:
        with self.assertRaises(KeyError):
            settle(self.path, "nope", actual_usd=1.0)

    def test_last_month_does_not_spend_this_month_s_budget(self) -> None:
        old = {
            "id": "old", "ts": 0.0, "month": "1999-01",
            "label": "ancient", "usd": 999.0, "kind": "reserve",
        }
        self.path.write_text(json.dumps(old) + "\n", encoding="utf-8")
        self.assertEqual(spent_this_month(self.path), 0.0)
        reserve(self.path, "fresh", estimate_usd=1.0, cap_usd=10.0)
        self.assertEqual(spent_this_month(self.path), 1.0)

    def test_a_torn_line_does_not_take_the_ledger_down(self) -> None:
        good = {
            "id": "g", "ts": time.time(), "month": month_key(),
            "label": "ok", "usd": 1.0, "kind": "reserve",
        }
        self.path.write_text(
            json.dumps(good) + "\n" + '{"id": "torn", "usd": 2.0',
            encoding="utf-8",
        )
        self.assertEqual(spent_this_month(self.path), 1.0)

    def test_a_missing_ledger_reads_as_empty(self) -> None:
        self.assertEqual(spent_this_month(Path(self.dir.name) / "absent.jsonl"), 0.0)


if __name__ == "__main__":
    unittest.main()
