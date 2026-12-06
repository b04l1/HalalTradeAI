"""In-memory, cash-only simulation. There is no brokerage integration."""

from collections.abc import Iterable
from copy import copy
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
import logging

from halaltradeai.config import INITIAL_CAPITAL_SAR
from halaltradeai.market_data import Quote, Stock
from halaltradeai.portfolio import Portfolio
from halaltradeai.risk import RiskLimits, check_buy, loss_limit_reached, position_size
from halaltradeai.sharia import ScreeningProvider, is_eligible
from halaltradeai.strategy import Action

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Fill:
    stock: Stock
    action: Action
    quantity: int
    price_sar: Decimal
    as_of: date


class PaperTradingAccount:
    def __init__(
        self,
        screening: ScreeningProvider,
        limits: RiskLimits | None = None,
        initial_capital_sar: Decimal = INITIAL_CAPITAL_SAR,
    ) -> None:
        self.screening = screening
        self.limits = limits if limits is not None else RiskLimits()
        self.portfolio = Portfolio(initial_capital_sar)
        self.fills: list[Fill] = []
        self.loss_halted = False
        self.as_of: date | None = None

    def buy(
        self, quote: Quote, stop_loss_sar: Decimal, quantity: int | None = None
    ) -> int:
        """Screen and size a simulated cash purchase; reject atomically."""
        self._validate_date(quote)
        try:
            if not is_eligible(self.screening, quote.stock, quote.as_of):
                raise ValueError("Stock is not explicitly SHARIA_COMPLIANT")
            candidate = copy(self.portfolio)
            candidate.positions = self.portfolio.positions.copy()
            candidate.mark(quote)
            if self.loss_halted or loss_limit_reached(candidate, self.limits):
                self.loss_halted = True
                raise ValueError("Portfolio maximum loss halt is active")
            if quantity is None:
                quantity = position_size(candidate, quote, stop_loss_sar, self.limits)
            decision = check_buy(candidate, quote, quantity, stop_loss_sar, self.limits)
            if not decision.approved:
                raise ValueError(decision.reason)
            candidate._apply_buy(quote, quantity, stop_loss_sar)
        except ValueError as exc:
            logger.warning("Paper BUY rejected for %s: %s", quote.stock, exc)
            raise
        self.portfolio.cash_sar = candidate.cash_sar
        self.portfolio.positions = candidate.positions
        self._record(quote, Action.BUY, quantity)
        return quantity

    def sell(self, quote: Quote, quantity: int) -> None:
        """Sell owned shares only; liquidation is allowed after revocation."""
        self._validate_date(quote)
        try:
            candidate = copy(self.portfolio)
            candidate.positions = self.portfolio.positions.copy()
            candidate.sell(quote, quantity)
        except ValueError as exc:
            logger.warning("Paper SELL rejected for %s: %s", quote.stock, exc)
            raise
        self.portfolio.cash_sar = candidate.cash_sar
        self.portfolio.positions = candidate.positions
        self._record(quote, Action.SELL, quantity)
        if loss_limit_reached(self.portfolio, self.limits):
            self.loss_halted = True

    def update_prices(self, quotes: Iterable[Quote]) -> None:
        """Mark holdings and close stopped or excluded stocks at observed prices.

        A portfolio loss halt remains active for this account's lifetime. Only
        holdings with a supplied quote can be liquidated. Gaps can exceed limits.
        """
        observations = list(quotes)
        if len({quote.stock for quote in observations}) != len(observations):
            raise ValueError("Supply at most one quote per stock per update")
        if len({quote.as_of for quote in observations}) > 1:
            raise ValueError("All quotes in a price update must have the same date")
        for quote in observations:
            self._validate_date(quote)
        candidate = copy(self.portfolio)
        candidate.positions = self.portfolio.positions.copy()
        for quote in observations:
            candidate.mark(quote)
        self.portfolio.positions = candidate.positions
        if observations:
            self.as_of = observations[0].as_of
        if loss_limit_reached(self.portfolio, self.limits):
            self.loss_halted = True
            logger.warning("Paper portfolio maximum loss halt activated")
        for quote in observations:
            position = self.portfolio.positions.get(quote.stock)
            if position and (
                self.loss_halted or quote.price_sar <= position.stop_loss_sar
                or not is_eligible(self.screening, quote.stock, quote.as_of)
            ):
                self.sell(quote, position.quantity)

    def _record(self, quote: Quote, action: Action, quantity: int) -> None:
        self.as_of = quote.as_of
        self.fills.append(Fill(quote.stock, action, quantity, quote.price_sar, quote.as_of))
        logger.info("Paper %s %s shares of %s at SAR %s", action.value, quantity,
                    quote.stock, quote.price_sar)

    def _validate_date(self, quote: Quote) -> None:
        if not isinstance(quote, Quote):
            raise ValueError("Expected a Quote")
        if self.as_of is not None and quote.as_of < self.as_of:
            raise ValueError("Cannot trade or update prices before the account date")
