"""Explicitly synthetic TEST_ONLY stock/price fixtures; no financial data."""

import unittest
from datetime import date, timedelta
from decimal import Decimal

from halaltradeai.config import RiskLimits
from halaltradeai.market_data import Market, Quote, Stock
from halaltradeai.market_data.saudi import SaudiMarketData
from halaltradeai.market_data.us import USMarketData
from halaltradeai.portfolio import Portfolio
from halaltradeai.risk import check_buy, loss_limit_reached, position_size

D = Decimal
DAY = date(2025, 1, 1)


def quote(symbol: str = "TEST_ONLY", price: str = "100", day: date = DAY) -> Quote:
    return Quote(Stock(symbol, Market.SAUDI), day, D(price), D("1"))


class RiskTests(unittest.TestCase):
    def test_market_adapters_return_no_invented_prices(self) -> None:
        for adapter, market in ((SaudiMarketData(), Market.SAUDI), (USMarketData(), Market.US)):
            with self.subTest(market=market):
                stock = Stock("TEST_ONLY", market)
                with self.assertRaises(NotImplementedError):
                    adapter.history(stock, DAY, DAY)
                with self.assertRaises(ValueError):
                    adapter.history(stock, DAY + timedelta(days=1), DAY)
                other_market = Market.US if market is Market.SAUDI else Market.SAUDI
                with self.assertRaises(ValueError):
                    adapter.history(Stock("TEST_ONLY", other_market), DAY, DAY)

    def test_initial_capital_and_position_size(self) -> None:
        portfolio = Portfolio()
        self.assertEqual(portfolio.equity_sar, D("2000"))
        self.assertEqual(position_size(portfolio, quote(), D("95")), 4)
        self.assertTrue(check_buy(portfolio, quote(), 4, D("95")).approved)
        self.assertFalse(check_buy(portfolio, quote(), 5, D("95")).approved)
        self.assertEqual(position_size(portfolio, quote(), D("80")), 1)

    def test_total_exposure_limit(self) -> None:
        portfolio = Portfolio()
        for index in range(4):
            current = quote(f"TEST_ONLY_{index}")
            self.assertTrue(check_buy(portfolio, current, 4, D("95")).approved)
            portfolio._apply_buy(current, 4, D("95"))
        self.assertEqual(portfolio.exposure_sar, D("1600"))
        self.assertEqual(portfolio.cash_sar, D("400"))
        self.assertFalse(check_buy(portfolio, quote("TEST_ONLY_EXTRA"), 1, D("95")).approved)

    def test_realized_and_unrealized_loss_halt_at_boundary(self) -> None:
        portfolio = Portfolio()
        portfolio._apply_buy(quote(), 4, D("95"))
        portfolio.mark(quote(price="75"))
        self.assertEqual(portfolio.equity_sar, D("1900"))
        self.assertTrue(loss_limit_reached(portfolio))
        self.assertFalse(check_buy(portfolio, quote("TEST_ONLY_NEW"), 1, D("95")).approved)
        portfolio.sell(quote(price="75"), 4)
        self.assertTrue(loss_limit_reached(portfolio))

    def test_invalid_order_inputs_fail_closed(self) -> None:
        portfolio = Portfolio()
        for quantity in (0, -1, True, D("1"), 1.5):
            with self.subTest(quantity=quantity):
                self.assertFalse(check_buy(portfolio, quote(), quantity, D("95")).approved)
        for stop in (D("0"), D("-1"), D("100"), D("101"), D("NaN"), D("Infinity"), 95.0):
            with self.subTest(stop=stop):
                self.assertEqual(position_size(portfolio, quote(), stop), 0)
                self.assertFalse(check_buy(portfolio, quote(), 1, stop).approved)

    def test_no_stale_prices_or_scale_in(self) -> None:
        portfolio = Portfolio()
        portfolio._apply_buy(quote(), 1, D("95"))
        self.assertFalse(check_buy(portfolio, quote(), 1, D("95")).approved)
        next_day = DAY + timedelta(days=1)
        new_quote = quote("TEST_ONLY_NEW", day=next_day)
        self.assertFalse(check_buy(portfolio, new_quote, 1, D("95")).approved)
        portfolio.mark(quote(day=next_day))
        self.assertTrue(check_buy(portfolio, new_quote, 1, D("95")).approved)
        with self.assertRaises(ValueError):
            portfolio.mark(quote())

    def test_ledger_prevents_margin_shorting_and_fractional_shares(self) -> None:
        portfolio = Portfolio()
        for quantity in (21, 0, -1, True, D("1.5")):
            with self.subTest(quantity=quantity), self.assertRaises(ValueError):
                portfolio._apply_buy(quote(), quantity, D("95"))
        with self.assertRaises(ValueError):
            portfolio.sell(quote(), 1)
        self.assertEqual(portfolio.cash_sar, D("2000"))
        self.assertFalse(portfolio.positions)
        portfolio._apply_buy(quote(), 4, D("95"))
        with self.assertRaises(ValueError):
            portfolio.sell(quote(), 5)
        portfolio.sell(quote(price="101"), 2)
        self.assertEqual(portfolio.positions[quote().stock].quantity, 2)
        self.assertEqual(portfolio.cash_sar, D("1802"))

    def test_configuration_and_quotes_reject_invalid_money(self) -> None:
        for bad in (D("NaN"), D("Infinity"), D("0"), D("-1"), 2.0):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    RiskLimits(max_position_fraction=bad)
                with self.assertRaises(ValueError):
                    Portfolio(bad)
                with self.assertRaises(ValueError):
                    Quote(Stock("TEST_ONLY", Market.US), DAY, bad, D("1"))
        with self.assertRaises(ValueError):
            RiskLimits(max_position_fraction=D("0.9"))
        with self.assertRaises(ValueError):
            RiskLimits(risk_per_trade_fraction=D("0.1"))
        with self.assertRaises(ValueError):
            Quote(Stock("TEST_ONLY", Market.SAUDI), DAY, D("100"), D("2"))

    def test_us_quote_uses_explicit_fx_for_sar_sizing(self) -> None:
        current = Quote(Stock("TEST_ONLY_US", Market.US), DAY, D("25"), D("4"))
        self.assertEqual(current.price_sar, D("100"))
        self.assertEqual(position_size(Portfolio(), current, D("95")), 4)


if __name__ == "__main__":
    unittest.main()
