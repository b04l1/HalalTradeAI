"""Simulation defaults, numeric validation, and opt-in application logging."""

import logging
import os
from dataclasses import dataclass
from decimal import Decimal

INITIAL_CAPITAL_SAR = Decimal("2000")


def require_positive_decimal(value: Decimal, name: str) -> None:
    if not isinstance(value, Decimal) or not value.is_finite() or value <= 0:
        raise ValueError(f"{name} must be a finite positive Decimal")


@dataclass(frozen=True)
class RiskLimits:
    """Illustrative simulation limits, not investment recommendations."""

    max_position_fraction: Decimal = Decimal("0.20")
    max_portfolio_exposure_fraction: Decimal = Decimal("0.80")
    max_loss_fraction: Decimal = Decimal("0.05")
    risk_per_trade_fraction: Decimal = Decimal("0.01")

    def __post_init__(self) -> None:
        for name, value in vars(self).items():
            require_positive_decimal(value, name)
            if value > 1:
                raise ValueError(f"{name} must be at most 1")
        if self.max_position_fraction > self.max_portfolio_exposure_fraction:
            raise ValueError("Position limit cannot exceed portfolio exposure limit")
        if self.risk_per_trade_fraction > self.max_loss_fraction:
            raise ValueError("Per-trade risk cannot exceed portfolio loss limit")


def configure_logging() -> None:
    logging.basicConfig(
        level=os.environ.get("HALALTRADEAI_LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
