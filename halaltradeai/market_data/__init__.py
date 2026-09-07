"""Provider-independent stock, daily candle and simulation quote contracts."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Iterable, Protocol

from halaltradeai.config import require_positive_decimal


class Market(StrEnum):
    SAUDI = "SAUDI"
    US = "US"


@dataclass(frozen=True)
class Stock:
    symbol: str
    market: Market

    def __post_init__(self) -> None:
        if not isinstance(self.market, Market):
            raise ValueError("Unsupported market")
        if not isinstance(self.symbol, str) or not self.symbol.strip():
            raise ValueError("Stock symbol is required")
        if self.symbol != self.symbol.strip() or any(c.isspace() for c in self.symbol):
            raise ValueError("Stock symbols cannot contain whitespace")

    @property
    def currency(self) -> str:
        return "SAR" if self.market is Market.SAUDI else "USD"


@dataclass(frozen=True)
class Quote:
    stock: Stock
    as_of: date
    price: Decimal
    sar_per_unit: Decimal

    def __post_init__(self) -> None:
        if not isinstance(self.stock, Stock) or type(self.as_of) is not date:
            raise ValueError("Quote requires a Stock and a date")
        require_positive_decimal(self.price, "price")
        require_positive_decimal(self.sar_per_unit, "sar_per_unit")
        if self.stock.currency == "SAR" and self.sar_per_unit != 1:
            raise ValueError("SAR quotes must use sar_per_unit=Decimal('1')")

    @property
    def price_sar(self) -> Decimal:
        return self.price * self.sar_per_unit


@dataclass(frozen=True)
class DailyCandle:
    """One exchange-local trading date; prices are in the market's currency."""

    symbol: str
    as_of: date
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int
    market: Market
    adjusted_close: Decimal | None = None

    def __post_init__(self) -> None:
        Stock(self.symbol, self.market)
        if type(self.as_of) is not date:
            raise ValueError("Daily candle requires a date")
        for name in ("open", "high", "low", "close"):
            require_positive_decimal(getattr(self, name), name)
        if self.adjusted_close is not None:
            require_positive_decimal(self.adjusted_close, "adjusted_close")
        if self.high < max(self.open, self.close, self.low):
            raise ValueError("high must be >= open, close and low")
        if self.low > min(self.open, self.close, self.high):
            raise ValueError("low must be <= open, close and high")
        if type(self.volume) is not int or self.volume < 0:
            raise ValueError("volume must be a nonnegative integer")


class MarketDataProvider(Protocol):
    def history(self, stock: Stock, start: date, end: date) -> Iterable[DailyCandle]:
        """Return nonempty, unique daily candles in order; inclusive local dates.

        Invalid inputs/data raise ValueError; provider failures raise RuntimeError.
        """
        ...
