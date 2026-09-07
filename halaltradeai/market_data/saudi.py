"""Saudi stock-data boundary with an explicitly supplied historical provider."""

from datetime import date
from typing import Iterable

from halaltradeai.market_data import DailyCandle, Market, MarketDataProvider, Stock


class SaudiMarketData:
    def __init__(self, provider: MarketDataProvider | None = None) -> None:
        self.provider = provider

    def history(self, stock: Stock, start: date, end: date) -> Iterable[DailyCandle]:
        if (not isinstance(stock, Stock) or stock.market is not Market.SAUDI
                or type(start) is not date or type(end) is not date or start > end):
            raise ValueError("Expected a Saudi stock and an ordered date range")
        if self.provider is None:
            raise NotImplementedError("Supply a Saudi historical stock-data provider")
        return self.provider.history(stock, start, end)
