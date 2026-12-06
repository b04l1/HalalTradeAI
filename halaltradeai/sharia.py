"""Consume verified Sharia classifications; never infer a ruling."""

import csv
import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from halaltradeai.market_data import Market, Stock

logger = logging.getLogger(__name__)


class ShariaStatus(StrEnum):
    COMPLIANT = "COMPLIANT"
    NON_COMPLIANT = "NON_COMPLIANT"
    QUESTIONABLE = "QUESTIONABLE"
    UNRATED = "UNRATED"
    UNKNOWN = "UNKNOWN"

    # Preserve existing callers and explicit legacy status mappings.
    SHARIA_COMPLIANT = COMPLIANT
    HARAM = NON_COMPLIANT
    DOUBTFUL = QUESTIONABLE

    @classmethod
    def _missing_(cls, value: object) -> "ShariaStatus | None":
        return cls.__members__.get(value) if type(value) is str else None


class ShariaMethodology(StrEnum):
    AAOIFI = "AAOIFI"
    UNKNOWN = "UNKNOWN"


class AssessmentProvenance(StrEnum):
    VERIFIED = "VERIFIED"
    INFERRED = "INFERRED"
    SANDBOX = "SANDBOX"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class ScreeningRecord:
    stock: Stock
    status: ShariaStatus
    source: str
    verified_by: str
    verified_on: date
    valid_until: date | None = None
    methodology: ShariaMethodology = field(kw_only=True)
    report_date: date = field(kw_only=True)
    provenance: AssessmentProvenance = field(kw_only=True)
    source_id: str | None = None
    notes: str | None = None

    def __post_init__(self) -> None:
        if type(self.stock) is not Stock or type(self.status) is not ShariaStatus:
            raise ValueError("A Stock and explicit ShariaStatus are required")
        self.stock.__post_init__()
        if (type(self.methodology) is not ShariaMethodology
                or type(self.provenance) is not AssessmentProvenance):
            raise ValueError("Explicit methodology and assessment provenance are required")
        if any(type(value) is not str or not value.strip()
               for value in (self.source, self.verified_by)):
            raise ValueError("Screening source and verifier must be nonempty")
        if any(value is not None and (type(value) is not str or not value.strip())
               for value in (self.source_id, self.notes)):
            raise ValueError("Optional source identifier and notes must be nonempty strings")
        if type(self.verified_on) is not date or type(self.report_date) is not date:
            raise ValueError("Verification and report dates must be date values")
        if self.report_date > self.verified_on:
            raise ValueError("Report date cannot follow verification")
        if self.valid_until is not None and type(self.valid_until) is not date:
            raise ValueError("Screening expiry must be a date or None")
        if self.valid_until is not None and self.valid_until < self.verified_on:
            raise ValueError("Screening expiry precedes verification")


class ScreeningProvider(Protocol):
    max_assessment_age_days: int | None

    def get_record(self, stock: Stock, on_date: date) -> ScreeningRecord | None:
        """Return unambiguous evidence available on this date, or None."""
        ...


class LocalScreeningProvider:
    """Load manually verified records. An empty dataset approves no stocks."""

    def __init__(
        self, records: Iterable[ScreeningRecord] = (), *,
        max_assessment_age_days: int | None = None,
    ) -> None:
        if max_assessment_age_days is not None and (
            type(max_assessment_age_days) is not int or max_assessment_age_days < 0
        ):
            raise ValueError("Maximum assessment age must be nonnegative integer days or None")
        self.max_assessment_age_days = max_assessment_age_days
        self._records: dict[Stock, ScreeningRecord] = {}
        # ponytail: one record per stock; add dated history for multiple review periods.
        for record in records:
            if type(record) is not ScreeningRecord:
                raise ValueError("Expected a ScreeningRecord")
            record.__post_init__()
            if record.stock in self._records:
                raise ValueError(f"Duplicate screening record for {record.stock}")
            self._records[record.stock] = record

    @classmethod
    def from_csv(
        cls, path: str | Path, *, max_assessment_age_days: int | None = None,
    ) -> "LocalScreeningProvider":
        """Read exact columns and YYYY-MM-DD dates from a local UTF-8 CSV."""
        fields = ["symbol", "market", "status", "source", "verified_by",
                  "verified_on", "valid_until", "methodology", "report_date",
                  "provenance", "source_id", "notes"]
        records: list[ScreeningRecord] = []
        with Path(path).open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle, strict=True)
            if reader.fieldnames != fields:
                raise ValueError(f"Screening CSV columns must be: {','.join(fields)}")
            for row in reader:
                if None in row or any(value is None for value in row.values()):
                    raise ValueError(f"Invalid screening CSV row {reader.line_num}")
                records.append(ScreeningRecord(
                    stock=Stock(symbol=row["symbol"], market=Market(row["market"])),
                    status=ShariaStatus(row["status"]), source=row["source"],
                    verified_by=row["verified_by"], verified_on=_csv_date(row["verified_on"]),
                    valid_until=_csv_date(row["valid_until"]) if row["valid_until"] else None,
                    methodology=ShariaMethodology(row["methodology"]),
                    report_date=_csv_date(row["report_date"]),
                    provenance=AssessmentProvenance(row["provenance"]),
                    source_id=row["source_id"] or None, notes=row["notes"] or None,
                ))
        return cls(records, max_assessment_age_days=max_assessment_age_days)

    def get_record(self, stock: Stock, on_date: date) -> ScreeningRecord | None:
        if type(stock) is not Stock or type(on_date) is not date:
            raise ValueError("A Stock and evaluation date are required")
        record = self._records.get(stock)
        if (record is None or record.verified_on > on_date
                or (record.valid_until is not None and on_date > record.valid_until)):
            return None
        return record


def _csv_date(value: str) -> date:
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("Screening dates must use YYYY-MM-DD")
    return parsed


class ZoyaScreeningProvider:
    """Inactive boundary: no API calls or keys; sandbox data can never approve."""

    max_assessment_age_days: int | None = None

    def get_record(self, stock: Stock, on_date: date) -> ScreeningRecord | None:
        return None


def is_eligible(provider: ScreeningProvider, stock: Stock, on_date: date) -> bool:
    """Fail closed unless valid, matching evidence explicitly permits this stock."""
    try:
        if type(stock) is not Stock or type(on_date) is not date:
            return False
        record = provider.get_record(stock, on_date)
        if type(record) is not ScreeningRecord:
            return False
        record.__post_init__()
        max_age = provider.max_assessment_age_days
        if type(max_age) is not int or max_age < 0:
            return False
        allowed = (record.stock == stock
                   and record.status is ShariaStatus.COMPLIANT
                   and record.methodology is ShariaMethodology.AAOIFI
                   and record.provenance is AssessmentProvenance.VERIFIED
                   and record.verified_on <= on_date
                   and (on_date - record.report_date).days <= max_age
                   and (record.valid_until is None or on_date <= record.valid_until))
        if allowed:
            logger.info("Sharia approval for %s: source=%s report_date=%s source_id=%s",
                        stock, record.source, record.report_date, record.source_id)
        else:
            logger.info("Stock excluded by Sharia screening: %s", stock)
        return allowed
    except Exception as error:
        logger.warning("Sharia screening failed closed (%s)", type(error).__name__)
        return False
