"""Temporary research/development provider; not a licensed production feed."""

from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
import re

import numpy as np
import pandas as pd
import yfinance as yf

from halaltradeai.market_data import DailyCandle, Market, Stock


def _price_decimal(value: object) -> Decimal:
    """Remove exact binary32 expansion without rounding higher-precision values."""
    if isinstance(value, (float, np.floating)):
        with np.errstate(over="ignore", under="ignore"):
            binary32 = np.float32(value)
        # ponytail: infer binary32 origin only on exact round-trip; explicit source precision
        # is needed to recover original decimal intent from a future licensed provider.
        if float(binary32) == value:
            return Decimal(np.format_float_positional(binary32, unique=True, trim="-"))
    return Decimal(str(value))


class YFinanceMarketData:
    """Fetch historical daily OHLCV only, in native SAR or USD, without FX."""

    def history(self, stock: Stock, start: date, end: date) -> list[DailyCandle]:
        if not isinstance(stock, Stock):
            raise ValueError("Expected a Stock")
        pattern = r"[0-9]{4}\.SR" if stock.market is Market.SAUDI else r"[A-Z]{1,5}(?:-[A-Z])?"
        if not re.fullmatch(pattern, stock.symbol):
            raise ValueError(f"Invalid {stock.market} symbol: {stock.symbol!r}")
        if type(start) is not date or type(end) is not date or start > end:
            raise ValueError("Expected start and end dates with start <= end")
        timezone = "Asia/Riyadh" if stock.market is Market.SAUDI else "America/New_York"
        if end >= pd.Timestamp.now(tz=timezone).date():
            raise ValueError("Historical end date must be before today's exchange-local date")

        try:
            frame = yf.Ticker(stock.symbol).history(
                start=start.isoformat(), end=(end + timedelta(days=1)).isoformat(),
                interval="1d", auto_adjust=False, back_adjust=False,
                actions=False, repair=False, keepna=True, rounding=False,
                prepost=False, raise_errors=True,
            )
        except Exception as exc:
            raise RuntimeError(f"Historical data request failed for {stock.symbol}: {exc}") from exc

        if not isinstance(frame, pd.DataFrame):
            raise ValueError(f"Malformed historical dataset for {stock.symbol}")
        if frame.empty:
            raise ValueError(f"Empty historical dataset for {stock.symbol}")
        required = {"Open", "High", "Low", "Close", "Volume"}
        if not frame.columns.is_unique or not required.issubset(frame.columns):
            raise ValueError(f"Malformed OHLCV columns for {stock.symbol}")
        if not isinstance(frame.index, pd.DatetimeIndex) or frame.index.hasnans:
            raise ValueError(f"Invalid daily timestamps for {stock.symbol}")

        # Naive daily labels are exchange-local; aware timestamps convert before truncation.
        dates = (frame.index if frame.index.tz is None
                 else frame.index.tz_convert(timezone)).date
        if len(set(dates)) != len(dates):
            raise ValueError(f"Duplicate daily dates for {stock.symbol}")
        if any(day < start or day > end for day in dates):
            raise ValueError(f"Daily dates outside requested range for {stock.symbol}")

        candles = []
        for day, row in zip(dates, frame.to_dict("records")):
            try:
                volume = Decimal(str(row["Volume"]))
                if not volume.is_finite() or volume < 0 or volume != volume.to_integral_value():
                    raise ValueError("volume must be a nonnegative integer")
                adjusted = row.get("Adj Close")
                candle = DailyCandle(
                    symbol=stock.symbol, as_of=day, market=stock.market,
                    open=_price_decimal(row["Open"]), high=_price_decimal(row["High"]),
                    low=_price_decimal(row["Low"]), close=_price_decimal(row["Close"]),
                    adjusted_close=None if pd.isna(adjusted) else _price_decimal(adjusted),
                    volume=int(volume),
                )
            except (ValueError, InvalidOperation, TypeError) as exc:
                raise ValueError(f"Malformed candle for {stock.symbol} on {day}: {exc}") from exc
            candles.append(candle)
        return sorted(candles, key=lambda candle: candle.as_of)
