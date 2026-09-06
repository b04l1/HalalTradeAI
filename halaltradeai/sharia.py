"""Consume verified Sharia classifications; never infer a ruling."""

import csv
import logging
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from halaltradeai.market_data import Market, Stock

logger = logging.getLogger(__name__)


class ShariaStatus(StrEnum):
    SHARIA_COMPLIANT = "SHARIA_COMPLIANT"
    HARAM = "HARAM"
    DOUBTFUL = "DOUBTFUL"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class ScreeningRecord:
    stock: Stock
    status: ShariaStatus
    source: str
    verified_by: str
    verified_on: date
    valid_until: date

    def __post_init__(self) -> None:
        if type(self.stock) is not Stock or type(self.status) is not ShariaStatus:
            raise ValueError("A Stock and explicit ShariaStatus are required")
        if any(type(value) is not str or not value.strip()
               for value in (self.source, self.verified_by)):
            raise ValueError("Screening source and verifier must be nonempty")
        if type(self.verified_on) is not date or type(self.valid_until) is not date:
            raise ValueError("Screening dates must be date values")
        if self.valid_until < self.verified_on:
            raise ValueError("Screening expiry precedes verification")


class ScreeningProvider(Protocol):
    def get_record(self, stock: Stock, on_date: date) -> ScreeningRecord | None:
        """Return evidence available on this date, or None."""
        ...


class LocalScreeningProvider:
    """Load manually verified records. An empty dataset approves no stocks."""

    def __init__(self, records: Iterable[ScreeningRecord] = ()) -> None:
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
    def from_csv(cls, path: str | Path) -> "LocalScreeningProvider":
        """Read exact columns and YYYY-MM-DD dates from a local UTF-8 CSV."""
        fields = ["symbol", "market", "status", "source", "verified_by",
                  "verified_on", "valid_until"]
        records: list[ScreeningRecord] = []
        with Path(path).open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle, strict=True)
            if reader.fieldnames != fields:
                raise ValueError(f"Screening CSV columns must be: {','.join(fields)}")
            for row in reader:
                if None in row or any(value is None for value in row.values()):
                    raise ValueError(f"Invalid screening CSV row {reader.line_num}")
                verified_on = date.fromisoformat(row["verified_on"])
                valid_until = date.fromisoformat(row["valid_until"])
                if (verified_on.isoformat() != row["verified_on"]
                        or valid_until.isoformat() != row["valid_until"]):
                    raise ValueError("Screening dates must use YYYY-MM-DD")
                records.append(ScreeningRecord(
                    stock=Stock(symbol=row["symbol"], market=Market(row["market"])),
                    status=ShariaStatus(row["status"]), source=row["source"],
                    verified_by=row["verified_by"], verified_on=verified_on,
                    valid_until=valid_until,
                ))
        return cls(records)

    def get_record(self, stock: Stock, on_date: date) -> ScreeningRecord | None:
        if type(stock) is not Stock or type(on_date) is not date:
            raise ValueError("A Stock and evaluation date are required")
        record = self._records.get(stock)
        if record is None or not record.verified_on <= on_date <= record.valid_until:
            return None
        return record


def is_eligible(provider: ScreeningProvider, stock: Stock, on_date: date) -> bool:
    """Fail closed unless valid, matching evidence explicitly permits this stock."""
    try:
        if type(stock) is not Stock or type(on_date) is not date:
            return False
        record = provider.get_record(stock, on_date)
        if type(record) is not ScreeningRecord:
            return False
        record.__post_init__()
        allowed = (record.stock == stock
                   and record.status is ShariaStatus.SHARIA_COMPLIANT
                   and record.verified_on <= on_date <= record.valid_until)
        if not allowed:
            logger.info("Stock excluded by Sharia screening: %s", stock)
        return allowed
    except Exception as error:
        logger.warning("Sharia screening failed closed (%s)", type(error).__name__)
        return False
