#!/usr/bin/env python3
"""Offline regression tests for airdrop_tracker (no network).

Run: python3 -m unittest test_airdrop_tracker -v
"""

import unittest

import airdrop_tracker as at

ADDR = "0x" + "a" * 40
OTHER = "0x" + "b" * 40


class TestMalformedTimestamps(unittest.TestCase):
    """v0.1.16: malformed explorer timestamps must not crash the run."""

    def analyze(self, tx):
        return at.analyze_txs([{"txs": [tx]}], {}, ADDR)

    def test_int_timestamp_counts_active_day(self):
        # Previously: AttributeError ('int' object has no 'isdigit').
        result = self.analyze(
            {"from": ADDR, "to": OTHER, "timeStamp": 1700000000})
        self.assertEqual(result["active_days"], 1)

    def test_huge_timestamp_is_ignored_not_fatal(self):
        # Previously: OSError from datetime.fromtimestamp.
        result = self.analyze(
            {"from": ADDR, "to": OTHER, "timeStamp": "99999999999999999"})
        self.assertEqual(result["active_days"], 0)
        self.assertEqual(result["distinct_counterparties"], 1)

    def test_garbage_timestamps_are_ignored(self):
        for bad in ("", "not-a-date", None, True, -5, 0, ["1700000000"]):
            result = self.analyze(
                {"from": ADDR, "to": OTHER, "timeStamp": bad})
            self.assertEqual(result["active_days"], 0, repr(bad))

    def test_digit_string_timestamp_still_counts(self):
        result = self.analyze(
            {"from": ADDR, "to": OTHER, "timeStamp": "1700000000"})
        self.assertEqual(result["active_days"], 1)

    def test_fmt_date(self):
        self.assertEqual(at.fmt_date(1700000000), "2023-11-14")
        self.assertEqual(at.fmt_date("1700000000"), "2023-11-14")
        self.assertEqual(at.fmt_date(99999999999999999), "-")
        self.assertEqual(at.fmt_date(None), "-")
        self.assertEqual(at.fmt_date("garbage"), "-")

    def test_first_tx_skips_malformed_rows(self):
        result = [
            {"from": ADDR, "timeStamp": "99999999999999999"},
            {"from": ADDR, "timeStamp": 1700000000},
        ]
        self.assertEqual(at._first_tx_from_result(result, ADDR), 1700000000)


if __name__ == "__main__":
    unittest.main()
