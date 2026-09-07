"""TEST_ONLY synthetic candles; real-format symbols exercise offline validation."""

import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from unittest.mock import Mock, patch

import pandas as pd

from halaltradeai.market_data import DailyCandle, Market, Stock
from halaltradeai.market_data.download import main
from halaltradeai.market_data.saudi import SaudiMarketData
from halaltradeai.market_data.us import USMarketData
from halaltradeai.market_data.yahoo import YFinanceMarketData

D = Decimal
START = date(2025, 1, 1)
END = date(2025, 1, 10)


def candle() -> DailyCandle:
    return DailyCandle("AAPL", date(2025, 1, 2), D("10"), D("12"),
                       D("9"), D("11"), 100, Market.US, D("10.5"))


def frame(timezone: str | None = "America/New_York") -> pd.DataFrame:
    return pd.DataFrame(
        {"Open": [10.0, 11.0], "High": [12.0, 13.0], "Low": [9.0, 10.0],
         "Close": [11.0, 12.0], "Adj Close": [10.5, 11.5], "Volume": [100, 200]},
        index=pd.DatetimeIndex(["2025-01-02", "2025-01-05"], tz=timezone),
    )


class DailyCandleTests(unittest.TestCase):
    def test_model_preserves_decimal_prices_and_optional_adjustment(self) -> None:
        row = candle()
        self.assertEqual(row.close, D("11"))
        self.assertIsInstance(row.close, Decimal)
        self.assertIsNone(replace(row, adjusted_close=None).adjusted_close)
        self.assertEqual(replace(row, volume=0).volume, 0)

    def test_model_rejects_invalid_identity_and_dates(self) -> None:
        for field, bad in (("symbol", ""), ("symbol", " AAPL"), ("symbol", None),
                           ("market", "US"), ("as_of", "2025-01-02"),
                           ("as_of", datetime(2025, 1, 2))):
            with self.subTest(field=field, bad=bad), self.assertRaises(ValueError):
                replace(candle(), **{field: bad})

    def test_model_rejects_invalid_prices_and_volume(self) -> None:
        for field in ("open", "high", "low", "close", "adjusted_close"):
            for bad in (D("0"), D("-1"), D("NaN"), D("Infinity"), 10.0, True):
                with self.subTest(field=field, bad=bad), self.assertRaises(ValueError):
                    replace(candle(), **{field: bad})
        for bad in (-1, 1.5, True, D("100"), None):
            with self.subTest(volume=bad), self.assertRaises(ValueError):
                replace(candle(), volume=bad)

    def test_model_rejects_inconsistent_ohlc_bounds(self) -> None:
        for changes in ({"high": D("10")}, {"low": D("11")},
                        {"open": D("13")}, {"close": D("8")},
                        {"low": D("13")}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(candle(), **changes)


class YFinanceMarketDataTests(unittest.TestCase):
    def setUp(self) -> None:
        patcher = patch("halaltradeai.market_data.yahoo.yf.Ticker")
        self.ticker = patcher.start()
        self.addCleanup(patcher.stop)
        self.history = self.ticker.return_value.history
        self.history.return_value = frame()
        self.provider = YFinanceMarketData()

    def fetch(self, stock: Stock | None = None) -> list[DailyCandle]:
        return list(self.provider.history(stock or Stock("AAPL", Market.US), START, END))

    def test_supported_markets_use_daily_unadjusted_data_and_inclusive_end(self) -> None:
        for symbol, market in (("2222.SR", Market.SAUDI), ("1120.SR", Market.SAUDI),
                               ("2010.SR", Market.SAUDI), ("AAPL", Market.US),
                               ("MSFT", Market.US), ("NVDA", Market.US),
                               ("BRK-B", Market.US)):
            with self.subTest(symbol=symbol):
                timezone = "Asia/Riyadh" if market is Market.SAUDI else "America/New_York"
                self.history.return_value = frame(timezone)
                rows = self.fetch(Stock(symbol, market))
                self.assertEqual([row.symbol for row in rows], [symbol, symbol])
                self.assertTrue(all(row.market is market for row in rows))
                self.assertEqual(rows[0].close, D("11.0"))
                self.assertEqual(rows[0].adjusted_close, D("10.5"))
                self.assertIs(type(rows[0].volume), int)
                self.assertIs(type(rows[0].as_of), date)
                self.ticker.assert_called_with(symbol)
                self.history.assert_called_with(
                    interval="1d", start="2025-01-01", end="2025-01-11",
                    auto_adjust=False, back_adjust=False, actions=False, repair=False,
                    keepna=True, rounding=False, prepost=False, raise_errors=True,
                )

    def test_binary32_expansion_is_removed_from_every_price_field(self) -> None:
        for symbol, market, value, expected in (
            ("2222.SR", Market.SAUDI, 28.049999237060547, "28.05"),
            ("AAPL", Market.US, 243.85000610351562, "243.85"),
            ("AAPL", Market.US, 12.345600128173828, "12.3456"),
            ("AAPL", Market.US, 0.12345670163631439, "0.1234567"),
        ):
            with self.subTest(symbol=symbol, value=value):
                data = frame().iloc[:1].astype(object)
                for column in ("Open", "High", "Low", "Close", "Adj Close"):
                    data[column] = value
                self.history.return_value = data
                row = self.fetch(Stock(symbol, market))[0]
                for field in ("open", "high", "low", "close", "adjusted_close"):
                    self.assertEqual(getattr(row, field), D(expected), field)

    def test_conversion_preserves_higher_precision_and_integer_volume(self) -> None:
        for value in (0.1, 12.345678901234567, 1e100, 1e-100,
                      "1.2345678901234567890123456789",
                      D("1.2345678901234567890123456789")):
            with self.subTest(value=value):
                data = frame().iloc[:1].astype(object)
                for column in ("Open", "High", "Low", "Close", "Adj Close"):
                    data[column] = value
                data["Volume"] = 2**53 + 1
                self.history.return_value = data
                row = self.fetch()[0]
                for field in ("open", "high", "low", "close", "adjusted_close"):
                    self.assertEqual(getattr(row, field), D(str(value)), field)
                self.assertEqual(row.volume, 2**53 + 1)
                self.assertIs(type(row.volume), int)

    def test_invalid_requests_are_rejected_before_network_access(self) -> None:
        for symbol, market in (("aapl", Market.US), ("^GSPC", Market.US),
                               ("BTC-USD", Market.US), ("AAPL.US", Market.US),
                               ("2222.SR", Market.US), ("AAPL", Market.SAUDI),
                               ("222.SR", Market.SAUDI), ("2222.sr", Market.SAUDI)):
            with self.subTest(symbol=symbol, market=market), self.assertRaises(ValueError):
                self.fetch(Stock(symbol, market))
        for start, end in ((END, START), ("2025-01-01", END),
                           (START, datetime(2025, 1, 10)), (START, date.max)):
            with self.subTest(start=start, end=end), self.assertRaises(ValueError):
                list(self.provider.history(Stock("AAPL", Market.US), start, end))
        self.ticker.assert_not_called()

    def test_today_is_rejected_for_each_exchange(self) -> None:
        for market, symbol, timezone in ((Market.US, "AAPL", "America/New_York"),
                                          (Market.SAUDI, "2222.SR", "Asia/Riyadh")):
            today = pd.Timestamp.now(tz=timezone).date()
            with self.subTest(market=market), self.assertRaises(ValueError):
                list(self.provider.history(Stock(symbol, market), START, today))
        self.ticker.assert_not_called()

    def test_same_day_request_includes_that_daily_candle(self) -> None:
        self.history.return_value = frame().iloc[:1]
        day = date(2025, 1, 2)
        rows = list(self.provider.history(Stock("AAPL", Market.US), day, day))
        self.assertEqual([row.as_of for row in rows], [day])
        self.assertEqual(self.history.call_args.kwargs["end"], "2025-01-03")

    def test_sorts_dates_without_filling_missing_days(self) -> None:
        self.history.return_value = frame().iloc[::-1]
        rows = self.fetch()
        self.assertEqual([row.as_of for row in rows], [date(2025, 1, 2), date(2025, 1, 5)])
        self.assertEqual([row.close for row in rows], [D("11.0"), D("12.0")])

    def test_dates_are_normalized_to_the_exchange_timezone(self) -> None:
        for market, symbol, timezone in ((Market.US, "AAPL", "America/New_York"),
                                          (Market.SAUDI, "2222.SR", "Asia/Riyadh")):
            for source_timezone in (None, timezone, "UTC"):
                with self.subTest(market=market, timezone=source_timezone):
                    data = frame(timezone if source_timezone else None)
                    if source_timezone == "UTC":
                        data.index = data.index.tz_convert("UTC")
                    self.history.return_value = data
                    rows = self.fetch(Stock(symbol, market))
                    self.assertEqual([row.as_of for row in rows],
                                     [date(2025, 1, 2), date(2025, 1, 5)])

    def test_duplicate_normalized_dates_are_rejected(self) -> None:
        for times in (["2025-01-02", "2025-01-02"],
                      ["2025-01-02 00:00", "2025-01-02 12:00"]):
            with self.subTest(times=times), self.assertRaises(ValueError):
                data = frame()
                data.index = pd.DatetimeIndex(times, tz="America/New_York")
                self.history.return_value = data
                self.fetch()

    def test_empty_and_invalid_dataset_structure_is_rejected(self) -> None:
        cases = [pd.DataFrame(), frame().iloc[:0], frame().drop(columns="Open")]
        duplicate = frame()
        duplicate.columns = ["Open", "Open", "Low", "Close", "Adj Close", "Volume"]
        cases.append(duplicate)
        for index in (pd.Index(["2025-01-02", "2025-01-05"]), pd.RangeIndex(2),
                      pd.DatetimeIndex([pd.NaT, "2025-01-05"]),
                      pd.DatetimeIndex(["2024-12-31", "2025-01-05"]),
                      pd.DatetimeIndex(["2025-01-02", "2025-01-11"])):
            data = frame()
            data.index = index
            cases.append(data)
        for data in cases:
            with self.subTest(index=data.index, columns=data.columns), self.assertRaises(ValueError):
                self.history.return_value = data
                self.fetch()

    def test_malformed_price_rows_are_rejected_instead_of_dropped(self) -> None:
        for field in ("Open", "High", "Low", "Close", "Adj Close"):
            for bad in (0, -1, float("inf"), "garbage", True):
                with self.subTest(field=field, bad=bad), self.assertRaises(ValueError):
                    data = frame().astype(object)
                    data.loc[data.index[0], field] = bad
                    self.history.return_value = data
                    self.fetch()
        for field in ("Open", "High", "Low", "Close"):
            for bad in (None, float("nan")):
                with self.subTest(field=field, bad=bad), self.assertRaises(ValueError):
                    data = frame().astype(object)
                    data.loc[data.index[0], field] = bad
                    self.history.return_value = data
                    self.fetch()

    def test_provider_ohlc_bounds_are_validated(self) -> None:
        for field, bad in (("High", 10), ("Low", 11), ("Open", 13), ("Close", 8)):
            with self.subTest(field=field, bad=bad), self.assertRaises(ValueError):
                data = frame()
                data.loc[data.index[0], field] = bad
                self.history.return_value = data
                self.fetch()

    def test_missing_adjusted_close_is_optional(self) -> None:
        cases = [frame().drop(columns="Adj Close")]
        for missing in (None, float("nan")):
            data = frame().astype(object)
            data["Adj Close"] = missing
            cases.append(data)
        for data in cases:
            with self.subTest(columns=data.columns):
                self.history.return_value = data
                self.assertTrue(all(row.adjusted_close is None for row in self.fetch()))

    def test_invalid_volume_is_rejected_and_zero_is_preserved(self) -> None:
        for bad in (-1, 1.5, float("nan"), float("inf"), None, "bad", True):
            with self.subTest(volume=bad), self.assertRaises(ValueError):
                data = frame().astype(object)
                data.loc[data.index[0], "Volume"] = bad
                self.history.return_value = data
                self.fetch()
        data = frame()
        data.loc[data.index[0], "Volume"] = 0
        self.history.return_value = data
        self.assertEqual(self.fetch()[0].volume, 0)

    def test_provider_failure_identifies_the_requested_symbol(self) -> None:
        self.history.side_effect = OSError("TEST_ONLY provider unavailable")
        with self.assertRaisesRegex(RuntimeError, "AAPL"):
            self.fetch()


class MarketDataAdapterAndCLITests(unittest.TestCase):
    def test_market_adapters_delegate_to_the_selected_provider(self) -> None:
        for adapter_class, stock in ((SaudiMarketData, Stock("2222.SR", Market.SAUDI)),
                                     (USMarketData, Stock("AAPL", Market.US))):
            with self.subTest(market=stock.market):
                provider = Mock()
                rows = [replace(candle(), symbol=stock.symbol, market=stock.market)]
                provider.history.return_value = rows
                self.assertEqual(list(adapter_class(provider).history(stock, START, END)), rows)
                provider.history.assert_called_once_with(stock, START, END)

    def test_cli_prints_the_requested_summary_for_both_markets(self) -> None:
        for symbol, market in (("2222.SR", Market.SAUDI), ("AAPL", Market.US)):
            with self.subTest(symbol=symbol), patch(
                "halaltradeai.market_data.download.YFinanceMarketData"
            ) as provider:
                first = replace(candle(), symbol=symbol, market=market)
                provider.return_value.history.return_value = [
                    first, replace(first, as_of=date(2025, 1, 5), close=D("12"))]
                stdout = io.StringIO()
                with redirect_stdout(stdout):
                    self.assertEqual(main([symbol, START.isoformat(), END.isoformat()]), 0)
                for expected in (f"Symbol: {symbol}", "Candles: 2", "First date: 2025-01-02",
                                 "Last date: 2025-01-05", "First close: 11", "Last close: 12"):
                    self.assertIn(expected, stdout.getvalue())
                provider.return_value.history.assert_called_once_with(Stock(symbol, market), START, END)

    def test_cli_reports_provider_errors_with_a_failure_exit_code(self) -> None:
        with patch("halaltradeai.market_data.download.YFinanceMarketData") as provider:
            provider.return_value.history.side_effect = RuntimeError("TEST_ONLY unavailable")
            stderr = io.StringIO()
            with redirect_stderr(stderr):
                self.assertEqual(main(["AAPL", START.isoformat(), END.isoformat()]), 1)
            self.assertIn("TEST_ONLY unavailable", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
