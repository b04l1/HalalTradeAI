"""Synthetic TEST_ONLY screening fixtures, never actual financial/Sharia data."""

import csv
import tempfile
import unittest
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock

from halaltradeai.market_data import Market, Stock
from halaltradeai.sharia import (
    AssessmentProvenance, LocalScreeningProvider, ScreeningRecord, ShariaMethodology,
    ShariaStatus, ZoyaScreeningProvider, is_eligible,
)

TEST_ONLY_MAX_AGE_DAYS = 30  # Synthetic test policy, not an AAOIFI freshness rule.


class ShariaTests(unittest.TestCase):
    def setUp(self) -> None:
        self.stock = Stock(symbol="TEST_ONLY_A", market=Market.SAUDI)
        self.start = date(2026, 1, 1)
        self.end = date(2026, 1, 31)
        self.record = ScreeningRecord(
            self.stock, ShariaStatus.COMPLIANT,
            "TEST_ONLY synthetic source", "TEST_ONLY verifier", self.start, self.end,
            methodology=ShariaMethodology.AAOIFI, report_date=self.start,
            provenance=AssessmentProvenance.VERIFIED,
        )

    def test_only_explicit_compliant_status_is_eligible(self) -> None:
        for status in ShariaStatus:
            with self.subTest(status=status):
                provider = LocalScreeningProvider([replace(self.record, status=status)],
                                                  max_assessment_age_days=TEST_ONLY_MAX_AGE_DAYS)
                self.assertEqual(is_eligible(provider, self.stock, self.start),
                                 status is ShariaStatus.COMPLIANT)

    def test_canonical_statuses_and_legacy_aliases(self) -> None:
        self.assertEqual({status.value for status in ShariaStatus},
                         {"COMPLIANT", "NON_COMPLIANT", "QUESTIONABLE", "UNRATED", "UNKNOWN"})
        for old, canonical in (("SHARIA_COMPLIANT", ShariaStatus.COMPLIANT),
                               ("HARAM", ShariaStatus.NON_COMPLIANT),
                               ("DOUBTFUL", ShariaStatus.QUESTIONABLE)):
            with self.subTest(old=old):
                self.assertIs(getattr(ShariaStatus, old), canonical)
                self.assertIs(ShariaStatus(old), canonical)

    def test_missing_stock_and_wrong_market_are_excluded(self) -> None:
        provider = LocalScreeningProvider([self.record], max_assessment_age_days=TEST_ONLY_MAX_AGE_DAYS)
        self.assertFalse(is_eligible(LocalScreeningProvider(), self.stock, self.start))
        for stock in (Stock("TEST_ONLY_MISSING", Market.SAUDI),
                      Stock(self.stock.symbol, Market.US)):
            self.assertFalse(is_eligible(provider, stock, self.start))

    def test_same_symbol_in_different_markets_has_independent_evidence(self) -> None:
        us_stock = Stock(self.stock.symbol, Market.US)
        provider = LocalScreeningProvider([
            self.record, replace(self.record, stock=us_stock, status=ShariaStatus.NON_COMPLIANT),
        ], max_assessment_age_days=TEST_ONLY_MAX_AGE_DAYS)
        self.assertTrue(is_eligible(provider, self.stock, self.start))
        self.assertFalse(is_eligible(provider, us_stock, self.start))

    def test_verification_and_expiry_dates_are_inclusive(self) -> None:
        provider = LocalScreeningProvider([self.record], max_assessment_age_days=TEST_ONLY_MAX_AGE_DAYS)
        self.assertTrue(is_eligible(provider, self.stock, self.start))
        self.assertTrue(is_eligible(provider, self.stock, self.end))
        for when in (date(2025, 12, 31), date(2026, 2, 1)):
            self.assertIsNone(provider.get_record(self.stock, when))
            self.assertFalse(is_eligible(provider, self.stock, when))

    def test_optional_expiry_is_still_bounded_by_assessment_age(self) -> None:
        provider = LocalScreeningProvider([replace(self.record, valid_until=None)],
                                          max_assessment_age_days=TEST_ONLY_MAX_AGE_DAYS)
        self.assertTrue(is_eligible(provider, self.stock, self.end))
        self.assertFalse(is_eligible(provider, self.stock, self.end + timedelta(days=1)))
        same_day = LocalScreeningProvider([self.record], max_assessment_age_days=0)
        self.assertTrue(is_eligible(same_day, self.stock, self.start))
        self.assertFalse(is_eligible(same_day, self.stock, self.start + timedelta(days=1)))

    def test_fresh_verification_cannot_refresh_an_old_report(self) -> None:
        stale = replace(self.record, report_date=self.start - timedelta(days=31))
        provider = LocalScreeningProvider([stale], max_assessment_age_days=TEST_ONLY_MAX_AGE_DAYS)
        self.assertFalse(is_eligible(provider, self.stock, self.start))
        external = Mock(max_assessment_age_days=TEST_ONLY_MAX_AGE_DAYS)
        external.get_record.return_value = stale
        self.assertFalse(is_eligible(external, self.stock, self.start))

    def test_only_verified_aaoifi_evidence_is_eligible(self) -> None:
        for methodology in ShariaMethodology:
            for provenance in AssessmentProvenance:
                with self.subTest(methodology=methodology, provenance=provenance):
                    record = replace(self.record, methodology=methodology, provenance=provenance)
                    provider = Mock(max_assessment_age_days=TEST_ONLY_MAX_AGE_DAYS)
                    provider.get_record.return_value = record
                    self.assertEqual(is_eligible(provider, self.stock, self.start),
                                     methodology is ShariaMethodology.AAOIFI
                                     and provenance is AssessmentProvenance.VERIFIED)

    def test_policy_must_be_explicit_and_valid(self) -> None:
        self.assertFalse(is_eligible(LocalScreeningProvider([self.record]), self.stock, self.start))
        missing_policy = Mock(spec=["get_record"])
        missing_policy.get_record.return_value = self.record
        self.assertFalse(is_eligible(missing_policy, self.stock, self.start))
        for invalid in (True, False, -1, 1.5, "30"):
            with self.subTest(policy=invalid):
                with self.assertRaises(ValueError):
                    LocalScreeningProvider([self.record], max_assessment_age_days=invalid)
                provider = Mock(max_assessment_age_days=invalid)
                provider.get_record.return_value = self.record
                self.assertFalse(is_eligible(provider, self.stock, self.start))

    def test_invalid_records_are_rejected(self) -> None:
        for changes in (
            {"stock": "TEST_ONLY_A"}, {"status": "SHARIA_COMPLIANT"},
            {"source": " "}, {"source": None}, {"verified_by": ""},
            {"verified_by": 42}, {"verified_on": "2026-01-01"},
            {"verified_on": datetime(2026, 1, 1)}, {"valid_until": "2026-01-31"},
            {"valid_until": date(2025, 12, 31)},
            {"report_date": None}, {"report_date": "2026-01-01"},
            {"report_date": datetime(2026, 1, 1)}, {"report_date": date(2026, 1, 2)},
            {"methodology": None}, {"methodology": "AAOIFI"},
            {"provenance": None}, {"provenance": "VERIFIED"},
            {"source_id": " "}, {"source_id": 123}, {"notes": ""}, {"notes": False},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(self.record, **changes)

    def test_legacy_records_cannot_invent_new_evidence_metadata(self) -> None:
        with self.assertRaises(TypeError):
            ScreeningRecord(self.stock, ShariaStatus.SHARIA_COMPLIANT,
                            "TEST_ONLY source", "TEST_ONLY verifier", self.start, self.end)

    def test_duplicate_and_conflicting_stock_records_are_rejected(self) -> None:
        for status in (ShariaStatus.COMPLIANT, ShariaStatus.NON_COMPLIANT):
            with self.subTest(status=status), self.assertRaises(ValueError):
                LocalScreeningProvider([self.record, replace(self.record, status=status)],
                                       max_assessment_age_days=TEST_ONLY_MAX_AGE_DAYS)
        with self.assertRaises(ValueError):
            LocalScreeningProvider([None])

    def test_provider_failure_and_mismatched_records_fail_closed(self) -> None:
        provider = Mock(max_assessment_age_days=TEST_ONLY_MAX_AGE_DAYS)
        provider.get_record.side_effect = RuntimeError("TEST_ONLY failure")
        with self.assertLogs("halaltradeai.sharia", level="WARNING"):
            self.assertFalse(is_eligible(provider, self.stock, self.start))
        provider.get_record.side_effect = None
        for record, when in (
            (None, self.start), ("SHARIA_COMPLIANT", self.start),
            (replace(self.record, stock=Stock("TEST_ONLY_OTHER", Market.SAUDI)), self.start),
            (replace(self.record, verified_on=date(2026, 1, 2)), self.start),
            (replace(self.record, report_date=date(2026, 1, 2),
                     verified_on=date(2026, 1, 2)), self.start),
            (replace(self.record, valid_until=self.start), date(2026, 1, 2)),
        ):
            provider.get_record.return_value = record
            self.assertFalse(is_eligible(provider, self.stock, when))

    def test_provider_metadata_is_revalidated(self) -> None:
        for field, invalid in (("source", ""), ("verified_by", ""), ("methodology", None),
                               ("report_date", None), ("provenance", None),
                               ("methodology", "AAOIFI"), ("provenance", "VERIFIED")):
            with self.subTest(field=field, invalid=invalid):
                record = replace(self.record)
                object.__setattr__(record, field, invalid)
                provider = Mock(max_assessment_age_days=TEST_ONLY_MAX_AGE_DAYS)
                provider.get_record.return_value = record
                with self.assertLogs("halaltradeai.sharia", level="WARNING"):
                    self.assertFalse(is_eligible(provider, self.stock, self.start))

    def test_invalid_evaluation_inputs_are_excluded(self) -> None:
        provider = LocalScreeningProvider([self.record], max_assessment_age_days=TEST_ONLY_MAX_AGE_DAYS)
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
            self.assertTrue(is_eligible(LocalScreeningProvider.from_csv(
                path, max_assessment_age_days=TEST_ONLY_MAX_AGE_DAYS),
                                        self.stock, self.start))
            self.assertFalse(is_eligible(LocalScreeningProvider.from_csv(path), self.stock, self.start))
            path.write_text(",".join(self.csv_header()) + "\n", encoding="utf-8")
            self.assertFalse(is_eligible(LocalScreeningProvider.from_csv(
                path, max_assessment_age_days=TEST_ONLY_MAX_AGE_DAYS),
                                         self.stock, self.start))

    def test_csv_optional_fields_and_legacy_status_mapping(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "TEST_ONLY_optional.csv"
            for expiry, source_id, notes in (("", "", ""),
                                             ("2026-01-31", "TEST_ONLY_42", "TEST_ONLY reviewed")):
                with self.subTest(expiry=expiry):
                    row = self.csv_row()
                    row[2], row[6], row[10], row[11] = "SHARIA_COMPLIANT", expiry, source_id, notes
                    with path.open("w", encoding="utf-8", newline="") as handle:
                        writer = csv.writer(handle)
                        writer.writerow(self.csv_header())
                        writer.writerow(row)
                    provider = LocalScreeningProvider.from_csv(
                        path, max_assessment_age_days=TEST_ONLY_MAX_AGE_DAYS)
                    record = provider.get_record(self.stock, self.start)
                    self.assertIs(record.status, ShariaStatus.COMPLIANT)
                    self.assertEqual(record.valid_until, self.end if expiry else None)
                    self.assertEqual(record.source_id, source_id or None)
                    self.assertEqual(record.notes, notes or None)
                    self.assertTrue(is_eligible(provider, self.stock, self.start))

    def test_malformed_csv_is_rejected(self) -> None:
        header = ",".join(self.csv_header()) + "\n"
        row = ",".join(self.csv_row()) + "\n"
        malformed = ["", "wrong,header\n", header + row + row,
                     header + row.rstrip() + ",extra\n",
                     header + "TEST_ONLY_A,SAUDI\n",
                     ",".join(self.csv_header()[:7]) + "\n" + ",".join(self.csv_row()[:7]) + "\n"]
        for field, value in ((0, ""), (1, "OTHER"), (2, "APPROVED"),
                             (3, " "), (4, ""), (5, "20260101"),
                             (5, "2026-02-30"), (6, "2025-12-31"),
                             (7, ""), (7, "OTHER"), (8, ""), (8, "20260101"),
                             (8, "2026-01-02"), (9, ""), (9, "AI"), (10, " "), (11, " ")):
            fields = self.csv_row()
            fields[field] = value
            malformed.append(header + ",".join(fields) + "\n")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "TEST_ONLY_invalid.csv"
            for content in malformed:
                with self.subTest(content=content), self.assertRaises(ValueError):
                    path.write_text(content, encoding="utf-8")
                    LocalScreeningProvider.from_csv(path, max_assessment_age_days=TEST_ONLY_MAX_AGE_DAYS)

    def test_zoya_boundary_is_inactive_and_approves_nothing(self) -> None:
        provider = ZoyaScreeningProvider()
        self.assertIsNone(provider.max_assessment_age_days)
        for market in Market:
            stock = Stock("TEST_ONLY_A", market)
            self.assertIsNone(provider.get_record(stock, self.start))
            self.assertFalse(is_eligible(provider, stock, self.start))

    @staticmethod
    def csv_header() -> list[str]:
        return ["symbol", "market", "status", "source", "verified_by",
                "verified_on", "valid_until", "methodology", "report_date", "provenance",
                "source_id", "notes"]

    @staticmethod
    def csv_row() -> list[str]:
        return ["TEST_ONLY_A", "SAUDI", "COMPLIANT", "TEST_ONLY source",
                "TEST_ONLY verifier", "2026-01-01", "2026-01-31", "AAOIFI", "2026-01-01",
                "VERIFIED", "", ""]


if __name__ == "__main__":
    unittest.main()
