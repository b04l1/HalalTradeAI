"""In-memory SAR ledger. Purchases must go through PaperTradingAccount.buy."""

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal

from halaltradeai.config import INITIAL_CAPITAL_SAR, require_positive_decimal
from halaltradeai.market_data import Quote, Stock


@dataclass(frozen=True)
class Position:
    stock: Stock
    quantity: int
    cost_per_share_sar: Decimal
    last_price_sar: Decimal
    stop_loss_sar: Decimal
    as_of: date


@dataclass
class Portfolio:
    initial_capital_sar: Decimal = INITIAL_CAPITAL_SAR
    cash_sar: Decimal = field(init=False)
    positions: dict[Stock, Position] = field(default_factory=dict, init=False)

    def __post_init__(self) -> None:
        require_positive_decimal(self.initial_capital_sar, "initial_capital_sar")
        self.cash_sar = self.initial_capital_sar

    @property
    def exposure_sar(self) -> Decimal:
        return sum((p.last_price_sar * p.quantity for p in self.positions.values()), Decimal("0"))

    @property
    def equity_sar(self) -> Decimal:
        return self.cash_sar + self.exposure_sar

    def mark(self, quote: Quote) -> None:
        position = self.positions.get(quote.stock)
        if position is not None:
            if quote.as_of < position.as_of:
                raise ValueError("Cannot mark a position with an older quote")
            self.positions[quote.stock] = replace(
                position, last_price_sar=quote.price_sar, as_of=quote.as_of
            )

    def _apply_buy(self, quote: Quote, quantity: int, stop_loss_sar: Decimal) -> None:
        """Internal ledger operation for screened, risk-approved account purchases."""
        self._validate_quantity(quantity)
        require_positive_decimal(stop_loss_sar, "stop_loss_sar")
        if stop_loss_sar >= quote.price_sar:
            raise ValueError("Stop loss must be below the purchase price")
        if quote.stock in self.positions:
            raise ValueError("Close the existing position before opening another")
        cost = quote.price_sar * quantity
        if cost > self.cash_sar:
            raise ValueError("Insufficient cash; borrowing and margin are prohibited")
        self.positions[quote.stock] = Position(
            quote.stock, quantity, quote.price_sar, quote.price_sar, stop_loss_sar, quote.as_of
        )
        self.cash_sar -= cost

    def sell(self, quote: Quote, quantity: int) -> None:
        self._validate_quantity(quantity)
        position = self.positions.get(quote.stock)
        if position is None or quantity > position.quantity:
            raise ValueError("Cannot sell unowned shares; short selling is prohibited")
        if quote.as_of < position.as_of:
            raise ValueError("Cannot sell using an older quote")
        remaining = position.quantity - quantity
        if remaining:
            self.positions[quote.stock] = replace(
                position, quantity=remaining, last_price_sar=quote.price_sar, as_of=quote.as_of
            )
        else:
            del self.positions[quote.stock]
        self.cash_sar += quote.price_sar * quantity

    @staticmethod
    def _validate_quantity(quantity: int) -> None:
        if type(quantity) is not int or quantity <= 0:
            raise ValueError("Quantity must be a positive whole number of shares")
