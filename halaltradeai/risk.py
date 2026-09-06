"""Cash-only sizing, aggregate exposure, and loss controls in SAR."""

import logging
from dataclasses import dataclass
from decimal import Decimal

from halaltradeai.config import RiskLimits
from halaltradeai.market_data import Quote
from halaltradeai.portfolio import Portfolio

logger = logging.getLogger(__name__)
DEFAULT_LIMITS = RiskLimits()


@dataclass(frozen=True)
class RiskDecision:
    approved: bool
    reason: str


def loss_limit_reached(portfolio: Portfolio, limits: RiskLimits = DEFAULT_LIMITS) -> bool:
    return portfolio.equity_sar <= portfolio.initial_capital_sar * (1 - limits.max_loss_fraction)


def position_size(
    portfolio: Portfolio, quote: Quote, stop_loss_sar: Decimal, limits: RiskLimits = DEFAULT_LIMITS
) -> int:
    """Whole shares bounded by cash, exposure, and estimated loss to the stop."""
    if (
        not isinstance(stop_loss_sar, Decimal)
        or not stop_loss_sar.is_finite()
        or not 0 < stop_loss_sar < quote.price_sar
        or quote.stock in portfolio.positions
        or any(p.as_of != quote.as_of for p in portfolio.positions.values())
        or loss_limit_reached(portfolio, limits)
    ):
        return 0
    equity = portfolio.equity_sar
    available = min(
        portfolio.cash_sar,
        equity * limits.max_position_fraction,
        equity * limits.max_portfolio_exposure_fraction - portfolio.exposure_sar,
    )
    risk_budget = equity * limits.risk_per_trade_fraction
    return max(0, int(min(available / quote.price_sar, risk_budget / (quote.price_sar - stop_loss_sar))))


def check_buy(
    portfolio: Portfolio, quote: Quote, quantity: int, stop_loss_sar: Decimal,
    limits: RiskLimits = DEFAULT_LIMITS,
) -> RiskDecision:
    if type(quantity) is not int or quantity <= 0:
        reason = "Quantity must be a positive whole number of shares"
    elif loss_limit_reached(portfolio, limits):
        reason = "Maximum portfolio loss reached; new purchases are halted"
    elif quote.stock in portfolio.positions:
        reason = "An existing position must be closed before another purchase"
    elif any(p.as_of != quote.as_of for p in portfolio.positions.values()):
        reason = "All held stocks require prices for the decision date"
    elif quantity > position_size(portfolio, quote, stop_loss_sar, limits):
        reason = "Purchase exceeds cash, position, exposure, or stop-risk limits"
    else:
        return RiskDecision(True, "Within simulation risk limits")
    logger.info("SIMULATED BUY rejected for %s: %s", quote.stock.symbol, reason)
    return RiskDecision(False, reason)
