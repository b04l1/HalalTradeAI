"""Synthetic TEST_ONLY quotes and rulings; these are not financial market data."""

from dataclasses import replace
from datetime import date
from decimal import Decimal
import unittest

from halaltradeai.backtesting import run_backtest
from halaltradeai.market_data import Market, Quote, Stock
from halaltradeai.paper_trading import PaperTradingAccount
from halaltradeai.portfolio import Portfolio
from halaltradeai.sharia import (
    AssessmentProvenance, LocalScreeningProvider, ScreeningRecord, ShariaMethodology, ShariaStatus,
)
from halaltradeai.strategy import Action, Signal

TEST_ONLY_MAX_AGE_DAYS = 30  # Synthetic test policy, not an AAOIFI freshness rule.


class SimulationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.stock = Stock("TEST_ONLY_STOCK", Market.SAUDI)
        self.record = ScreeningRecord(
            self.stock, ShariaStatus.COMPLIANT,
            "TEST_ONLY synthetic classification", "TEST_ONLY verifier",
            date(2026, 1, 1), date(2026, 1, 31),
            methodology=ShariaMethodology.AAOIFI, report_date=date(2026, 1, 1),
            provenance=AssessmentProvenance.VERIFIED,
        )
        self.provider = LocalScreeningProvider([self.record], max_assessment_age_days=TEST_ONLY_MAX_AGE_DAYS)

    def quote(self, day: int, price: str = "100") -> Quote:
        return Quote(self.stock, date(2026, 1, day), Decimal(price), Decimal("1"))

    def test_baseline_holds_without_trades(self) -> None:
        account = run_backtest([self.quote(1), self.quote(2, "120")], self.provider)
        self.assertEqual(account.fills, [])
        self.assertEqual(account.portfolio.positions, {})
        self.assertEqual(account.portfolio.cash_sar, Decimal("2000"))

    def test_empty_backtest_smoke_check(self) -> None:
        account = run_backtest([], LocalScreeningProvider())
        self.assertEqual(account.portfolio.cash_sar, Decimal("2000"))
        self.assertEqual(account.fills, [])
        self.assertEqual(account.portfolio.positions, {})

    def test_portfolio_has_no_public_purchase_entry_point(self) -> None:
        self.assertFalse(hasattr(Portfolio(), "buy"))

    def test_paper_buy_blocks_all_excluded_and_missing_statuses(self) -> None:
        providers = [LocalScreeningProvider(), LocalScreeningProvider([self.record])]
        providers.extend(LocalScreeningProvider([replace(self.record, status=status)],
                                                max_assessment_age_days=TEST_ONLY_MAX_AGE_DAYS)
                         for status in ShariaStatus
                         if status is not ShariaStatus.COMPLIANT)
        for provider in providers:
            account = PaperTradingAccount(provider)
            with self.assertRaises(ValueError):
                account.buy(self.quote(1), Decimal("95"), 1)
            self.assertEqual(account.portfolio.cash_sar, Decimal("2000"))
            self.assertEqual(account.portfolio.positions, {})
            self.assertEqual(account.fills, [])
            self.assertIsNone(account.as_of)

    def test_paper_buy_blocks_stale_unverified_and_unknown_methodology(self) -> None:
        for changes in (
            {"report_date": date(2025, 12, 1)},
            {"provenance": AssessmentProvenance.INFERRED},
            {"provenance": AssessmentProvenance.SANDBOX},
            {"provenance": AssessmentProvenance.UNKNOWN},
            {"methodology": ShariaMethodology.UNKNOWN},
        ):
            with self.subTest(changes=changes):
                provider = LocalScreeningProvider([replace(self.record, **changes)],
                                                  max_assessment_age_days=TEST_ONLY_MAX_AGE_DAYS)
                account = PaperTradingAccount(provider)
                with self.assertRaises(ValueError):
                    account.buy(self.quote(1), Decimal("95"), 1)
                self.assertEqual(account.portfolio.cash_sar, Decimal("2000"))
                self.assertEqual(account.portfolio.positions, {})
                self.assertEqual(account.fills, [])
                self.assertIsNone(account.as_of)

    def test_revoked_compliance_blocks_purchase_but_allows_sale(self) -> None:
        account = PaperTradingAccount(self.provider)
        self.assertEqual(account.buy(self.quote(1), Decimal("95"), 1), 1)
        account.screening = LocalScreeningProvider(
            [replace(self.record, status=ShariaStatus.NON_COMPLIANT)],
            max_assessment_age_days=TEST_ONLY_MAX_AGE_DAYS,
        )
        before = (account.portfolio.cash_sar, account.portfolio.positions.copy(),
                  account.fills.copy(), account.as_of)
        with self.assertRaisesRegex(ValueError, "not explicitly SHARIA_COMPLIANT"):
            account.buy(self.quote(2, "110"), Decimal("95"), 1)
        self.assertEqual(before, (account.portfolio.cash_sar, account.portfolio.positions,
                                 account.fills, account.as_of))
        account.sell(self.quote(2, "110"), 1)
        self.assertEqual(account.portfolio.positions, {})
        self.assertEqual(account.portfolio.cash_sar, Decimal("2010"))
        self.assertEqual([fill.action for fill in account.fills], [Action.BUY, Action.SELL])
        self.assertEqual(account.as_of, self.quote(2).as_of)

    def test_no_shorts_overspending_or_invalid_quantities(self) -> None:
        account = PaperTradingAccount(self.provider)
        with self.assertRaises(ValueError):
            account.sell(self.quote(1), 1)
        for quantity in (21, 0, -1, True, Decimal("1")):
            with self.subTest(quantity=quantity), self.assertRaises(ValueError):
                account.buy(self.quote(1), Decimal("95"), quantity)
        self.assertEqual(account.portfolio.cash_sar, Decimal("2000"))
        self.assertEqual(account.portfolio.positions, {})

    def test_rejected_order_preserves_existing_marks_and_ledger(self) -> None:
        account = PaperTradingAccount(self.provider)
        account.buy(self.quote(1), Decimal("95"), 2)
        before = (account.portfolio.cash_sar, account.portfolio.positions.copy(),
                  account.fills.copy(), account.as_of)
        with self.assertRaises(ValueError):
            account.buy(self.quote(2, "99"), Decimal("95"), 1)
        with self.assertRaises(ValueError):
            account.sell(self.quote(2, "99"), 3)
        self.assertEqual(before, (account.portfolio.cash_sar,
                                 account.portfolio.positions, account.fills, account.as_of))

    def test_default_sizing_and_sale_use_cash_only(self) -> None:
        account = PaperTradingAccount(self.provider)
        self.assertEqual(account.buy(self.quote(1), Decimal("95")), 4)
        self.assertEqual(account.portfolio.cash_sar, Decimal("1600"))
        account.sell(self.quote(2, "110"), 2)
        self.assertEqual(account.portfolio.positions[self.stock].quantity, 2)
        self.assertEqual(account.portfolio.cash_sar, Decimal("1820"))

    def test_signals_fill_on_next_observation_without_future_history(self) -> None:
        seen: list[tuple[date, ...]] = []

        class TestOnlyStrategy:
            def evaluate(self, history):
                seen.append(tuple(quote.as_of for quote in history))
                return (Signal(Action.BUY, Decimal("90")) if len(history) == 1
                        else Signal(Action.SELL))

        account = run_backtest(
            [self.quote(1), self.quote(2, "110"), self.quote(3, "120")],
            self.provider, TestOnlyStrategy(),
        )
        self.assertEqual(seen, [(date(2026, 1, 1),),
                                (date(2026, 1, 1), date(2026, 1, 2))])
        self.assertEqual([(fill.action, fill.price_sar, fill.as_of) for fill in account.fills],
                         [(Action.BUY, Decimal("110"), date(2026, 1, 2)),
                          (Action.SELL, Decimal("120"), date(2026, 1, 3))])
        self.assertEqual(account.portfolio.cash_sar, Decimal("2010"))

    def test_strategy_is_not_called_for_excluded_stock(self) -> None:
        class NeverCalledStrategy:
            def evaluate(self, history):
                raise AssertionError("Excluded stocks must not reach the strategy")

        providers = [LocalScreeningProvider()]
        for record in (replace(self.record, report_date=date(2025, 12, 1)),
                       replace(self.record, provenance=AssessmentProvenance.INFERRED)):
            providers.append(LocalScreeningProvider([record],
                                                     max_assessment_age_days=TEST_ONLY_MAX_AGE_DAYS))
        for provider in providers:
            account = run_backtest([self.quote(1), self.quote(2)], provider, NeverCalledStrategy())
            self.assertEqual(account.fills, [])

    def test_compliance_is_checked_again_on_execution_date(self) -> None:
        class BuyStrategy:
            def evaluate(self, history):
                return Signal(Action.BUY, Decimal("95"))

        provider = LocalScreeningProvider([
            replace(self.record, valid_until=date(2026, 1, 1)),
        ], max_assessment_age_days=TEST_ONLY_MAX_AGE_DAYS)
        account = run_backtest([self.quote(1), self.quote(2)], provider, BuyStrategy())
        self.assertEqual(account.fills, [])

    def test_backtest_rejects_mixed_stocks_and_unordered_dates(self) -> None:
        other = replace(self.quote(2), stock=Stock("TEST_ONLY_OTHER", Market.SAUDI))
        for quotes in ([self.quote(1), self.quote(1)],
                       [self.quote(2), self.quote(1)], [self.quote(1), other]):
            with self.subTest(quotes=quotes), self.assertRaises(ValueError):
                run_backtest(quotes, self.provider)

    def test_stop_fills_at_observed_gap_price(self) -> None:
        account = PaperTradingAccount(self.provider)
        account.buy(self.quote(1), Decimal("95"), 4)
        account.update_prices([self.quote(2, "90")])
        self.assertEqual(account.portfolio.positions, {})
        self.assertEqual(account.portfolio.cash_sar, Decimal("1960"))
        self.assertEqual(account.fills[-1].price_sar, Decimal("90"))

    def test_loss_halt_latches_after_gap_and_rejects_new_buy(self) -> None:
        account = PaperTradingAccount(self.provider)
        account.buy(self.quote(1), Decimal("95"), 4)
        account.update_prices([self.quote(2, "50")])
        self.assertTrue(account.loss_halted)
        self.assertEqual(account.portfolio.cash_sar, Decimal("1800"))
        account.update_prices([self.quote(3, "100")])
        with self.assertRaises(ValueError):
            account.buy(self.quote(3), Decimal("95"), 1)
        self.assertEqual(account.portfolio.positions, {})

    def test_non_compliant_holding_liquidates_at_next_supplied_quote(self) -> None:
        account = PaperTradingAccount(self.provider)
        account.buy(self.quote(1), Decimal("95"), 1)
        account.screening = LocalScreeningProvider(
            [replace(self.record, status=ShariaStatus.NON_COMPLIANT)],
            max_assessment_age_days=TEST_ONLY_MAX_AGE_DAYS,
        )
        account.update_prices([self.quote(2, "110")])
        self.assertEqual(account.portfolio.positions, {})
        self.assertEqual([fill.action for fill in account.fills], [Action.BUY, Action.SELL])
        self.assertEqual(account.portfolio.cash_sar, Decimal("2010"))

    def test_expired_screening_liquidates_at_next_supplied_quote(self) -> None:
        provider = LocalScreeningProvider([
            replace(self.record, valid_until=date(2026, 1, 1)),
        ], max_assessment_age_days=TEST_ONLY_MAX_AGE_DAYS)
        account = PaperTradingAccount(provider)
        account.buy(self.quote(1), Decimal("95"), 1)
        account.update_prices([self.quote(2, "110")])
        self.assertEqual(account.portfolio.positions, {})
        self.assertEqual(account.fills[-1].action, Action.SELL)
        self.assertEqual(account.portfolio.cash_sar, Decimal("2010"))

    def test_stale_assessment_liquidates_even_without_explicit_expiry(self) -> None:
        provider = LocalScreeningProvider([replace(self.record, valid_until=None)],
                                          max_assessment_age_days=0)
        account = PaperTradingAccount(provider)
        account.buy(self.quote(1), Decimal("95"), 1)
        account.update_prices([self.quote(2, "110")])
        self.assertEqual(account.portfolio.positions, {})
        self.assertEqual(account.fills[-1].action, Action.SELL)
        self.assertEqual(account.portfolio.cash_sar, Decimal("2010"))

    def test_price_update_rejects_stale_and_duplicate_quotes_atomically(self) -> None:
        account = PaperTradingAccount(self.provider)
        account.buy(self.quote(2), Decimal("95"), 1)
        before = account.portfolio.positions.copy()
        for quotes in ([self.quote(1)], [self.quote(3), self.quote(3)]):
            with self.assertRaises(ValueError):
                account.update_prices(quotes)
            self.assertEqual(account.portfolio.positions, before)

    def test_buy_signal_requires_valid_stop(self) -> None:
        for stop in (None, 95, Decimal("0"), Decimal("NaN"), Decimal("Infinity")):
            with self.subTest(stop=stop), self.assertRaises(ValueError):
                Signal(Action.BUY, stop)
        with self.assertRaises(ValueError):
            Signal("BUY", Decimal("95"))

    def test_account_clock_prevents_reusing_future_sale_proceeds_in_the_past(self) -> None:
        account = PaperTradingAccount(self.provider)
        account.buy(self.quote(1), Decimal("95"), 1)
        account.sell(self.quote(2, "110"), 1)
        with self.assertRaises(ValueError):
            account.buy(self.quote(1), Decimal("95"), 1)
        self.assertEqual(account.portfolio.cash_sar, Decimal("2010"))
        self.assertEqual(account.portfolio.positions, {})
        self.assertEqual(account.as_of, date(2026, 1, 2))
        with self.assertRaises(ValueError):
            account.buy(self.quote(5), Decimal("95"), 100)
        self.assertEqual(account.as_of, date(2026, 1, 2))
        account.update_prices([self.quote(3)])
        with self.assertRaises(ValueError):
            account.buy(self.quote(2), Decimal("95"), 1)

    def test_price_update_requires_one_decision_date(self) -> None:
        other = replace(self.quote(2), stock=Stock("TEST_ONLY_OTHER", Market.SAUDI))
        account = PaperTradingAccount(self.provider)
        with self.assertRaises(ValueError):
            account.update_prices([self.quote(1), other])
        self.assertIsNone(account.as_of)


if __name__ == "__main__":
    unittest.main()
