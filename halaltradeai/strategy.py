"""Strategy contract. The baseline intentionally makes no trading decisions."""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Protocol

from halaltradeai.config import require_positive_decimal
from halaltradeai.market_data import Quote


class Action(StrEnum):
    HOLD = "HOLD"
    BUY = "BUY"
    SELL = "SELL"


@dataclass(frozen=True)
class Signal:
    action: Action = Action.HOLD
    stop_loss_sar: Decimal | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.action, Action):
            raise ValueError("Signal action must be an Action")
        if self.action is Action.BUY:
            try:
                require_positive_decimal(self.stop_loss_sar, "stop_loss_sar")
            except ValueError:
                raise ValueError("BUY signals require a positive Decimal stop_loss_sar") from None


class Strategy(Protocol):
    def evaluate(self, history: Sequence[Quote]) -> Signal:
        """Use only the historical observations supplied by the backtester."""
        ...


class BaselineStrategy:
    def evaluate(self, history: Sequence[Quote]) -> Signal:
        return Signal()
