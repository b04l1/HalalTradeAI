"""Synthetic TEST_ONLY screening fixtures, never actual financial/Sharia data."""

import csv
import tempfile
import unittest
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path
from unittest.mock import Mock

from halaltradeai.market_data import Market, Stock
from halaltradeai.sharia import (
    LocalScreeningProvider, ScreeningRecord, ShariaStatus, is_eligible,
)


class ShariaTests(unittest.TestCase):
    def setUp(self) -> None:
        self.stock = Stock(symbol="TEST_ONLY_A", market=Market.SAUDI)
        self.start = date(2026, 1, 1)
        self.end = date(2026, 1, 31)
        self.record = ScreeningRecord(
            self.stock, ShariaStatus.SHARIA_COMPLIANT,
            "TEST_ONLY synthetic source", "TEST_ONLY verifier", self.start, self.end,
        )

    def test_only_explicit_compliant_status_is_eligible(self) -> None:
        for status in ShariaStatus:
            with self.subTest(status=status):
                provider = LocalScreeningProvider([replace(self.record, status=status)])
                self.assertEqual(is_eligible(provider, self.stock, self.start),
                                 status is ShariaStatus.SHARIA_COMPLIANT)

    def test_missing_stock_and_wrong_market_are_excluded(self) -> None:
        provider = LocalScreeningProvider([self.record])
        self.assertFalse(is_eligible(LocalScreeningProvider(), self.stock, self.start))
        for stock in (Stock("TEST_ONLY_MISSING", Market.SAUDI),
                      Stock(self.stock.symbol, Market.US)):
            self.assertFalse(is_eligible(provider, stock, self.start))

    def test_verification_and_expiry_dates_are_inclusive(self) -> None:
        provider = LocalScreeningProvider([self.record])
        self.assertTrue(is_eligible(provider, self.stock, self.start))
        self.assertTrue(is_eligible(provider, self.stock, self.end))
        for when in (date(2025, 12, 31), date(2026, 2, 1)):
            self.assertIsNone(provider.get_record(self.stock, when))
            self.assertFalse(is_eligible(provider, self.stock, when))

    def test_invalid_records_are_rejected(self) -> None:
        for changes in (
            {"stock": "TEST_ONLY_A"}, {"status": "SHARIA_COMPLIANT"},
            {"source": " "}, {"source": None}, {"verified_by": ""},
            {"verified_by": 42}, {"verified_on": "2026-01-01"},
            {"verified_on": datetime(2026, 1, 1)}, {"valid_until": None},
            {"valid_until": date(2025, 12, 31)},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(self.record, **changes)

    def test_duplicate_stock_records_are_rejected(self) -> None:
        with self.assertRaises(ValueError):
            LocalScreeningProvider([self.record, self.record])
        with self.assertRaises(ValueError):
            LocalScreeningProvider([None])

    def test_provider_failure_and_mismatched_records_fail_closed(self) -> None:
        provider = Mock()
        provider.get_record.side_effect = RuntimeError("TEST_ONLY failure")
        with self.assertLogs("halaltradeai.sharia", level="WARNING"):
            self.assertFalse(is_eligible(provider, self.stock, self.start))
        provider.get_record.side_effect = None
        for record, when in (
            (None, self.start), ("SHARIA_COMPLIANT", self.start),
            (replace(self.record, stock=Stock("TEST_ONLY_OTHER", Market.SAUDI)), self.start),
            (replace(self.record, verified_on=date(2026, 1, 2)), self.start),
            (replace(self.record, valid_until=self.start), date(2026, 1, 2)),
        ):
            provider.get_record.return_value = record
            self.assertFalse(is_eligible(provider, self.stock, when))

    def test_provider_metadata_is_revalidated(self) -> None:
        record = replace(self.record)
        object.__setattr__(record, "source", "")
        provider = Mock()
        provider.get_record.return_value = record
        with self.assertLogs("halaltradeai.sharia", level="WARNING"):
            self.assertFalse(is_eligible(provider, self.stock, self.start))

    def test_invalid_evaluation_inputs_are_excluded(self) -> None:
        provider = LocalScreeningProvider([self.record])
        self.assertFalse(is_eligible(provider, self.stock, datetime(2026, 1, 1)))
        self.assertFalse(is_eligible(provider, "TEST_ONLY_A", self.start))
        with self.assertRaises(ValueError):
            provider.get_record(self.stock, "2026-01-01")

    def test_local_csv_accepts_verified_record_and_empty_dataset(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "TEST_ONLY_screening.csv"
            with path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(self.csv_header())
                writer.writerow(self.csv_row())
            self.assertTrue(is_eligible(LocalScreeningProvider.from_csv(path),
                                        self.stock, self.start))
            path.write_text(",".join(self.csv_header()) + "\n", encoding="utf-8")
            self.assertFalse(is_eligible(LocalScreeningProvider.from_csv(path),
                                         self.stock, self.start))

    def test_malformed_csv_is_rejected(self) -> None:
        header = ",".join(self.csv_header()) + "\n"
        row = ",".join(self.csv_row()) + "\n"
        malformed = ["", "wrong,header\n", header + row + row,
                     header + row.rstrip() + ",extra\n",
                     header + "TEST_ONLY_A,SAUDI\n"]
        for field, value in ((0, ""), (1, "OTHER"), (2, "COMPLIANT"),
                             (3, " "), (4, ""), (5, "20260101"),
                             (5, "2026-02-30"), (6, "2025-12-31")):
            fields = self.csv_row()
            fields[field] = value
            malformed.append(header + ",".join(fields) + "\n")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "TEST_ONLY_invalid.csv"
            for content in malformed:
                with self.subTest(content=content), self.assertRaises(ValueError):
                    path.write_text(content, encoding="utf-8")
                    LocalScreeningProvider.from_csv(path)

    @staticmethod
    def csv_header() -> list[str]:
        return ["symbol", "market", "status", "source", "verified_by",
                "verified_on", "valid_until"]

    @staticmethod
    def csv_row() -> list[str]:
        return ["TEST_ONLY_A", "SAUDI", "SHARIA_COMPLIANT", "TEST_ONLY source",
                "TEST_ONLY verifier", "2026-01-01", "2026-01-31"]


if __name__ == "__main__":
    unittest.main()
