"""Single-stock, next-observation backtesting with shared paper risk gates."""

from collections.abc import Iterable
import logging

from halaltradeai.market_data import Quote
from halaltradeai.paper_trading import PaperTradingAccount
from halaltradeai.risk import RiskLimits
from halaltradeai.sharia import ScreeningProvider, is_eligible
from halaltradeai.strategy import Action, BaselineStrategy, Signal, Strategy

logger = logging.getLogger(__name__)


def run_backtest(
    quotes: Iterable[Quote],
    screening: ScreeningProvider,
    strategy: Strategy | None = None,
    limits: RiskLimits | None = None,
) -> PaperTradingAccount:
    """Evaluate prior history and fill on the next observed quote.

    Input prices and dated screening evidence must come from the caller. The
    final observation never produces a same-observation strategy fill.
    """
    account = PaperTradingAccount(screening, limits)
    selected_strategy = strategy if strategy is not None else BaselineStrategy()
    history: list[Quote] = []
    previous: Quote | None = None
    # ponytail: one stock per run; add synchronized bars for multi-stock research.
    for quote in quotes:
        if previous is not None:
            if quote.stock != previous.stock:
                raise ValueError("Phase 1 backtests accept only one stock per run")
            if quote.as_of <= previous.as_of:
                raise ValueError("Backtest quote dates must be strictly increasing")
        account.update_prices([quote])
        if is_eligible(screening, quote.stock, quote.as_of):
            if history:
                signal = selected_strategy.evaluate(tuple(history))
                if not isinstance(signal, Signal):
                    raise ValueError("Strategy must return a Signal")
                try:
                    if signal.action is Action.BUY:
                        # Signal validates this value before the shared risk gate.
                        assert signal.stop_loss_sar is not None
                        account.buy(quote, signal.stop_loss_sar)
                    elif signal.action is Action.SELL:
                        position = account.portfolio.positions.get(quote.stock)
                        if position:
                            account.sell(quote, position.quantity)
                except ValueError as exc:
                    logger.info("Backtest order skipped: %s", exc)
            history.append(quote)
        else:
            history.clear()
        previous = quote
    return account
