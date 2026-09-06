"""Saudi stock-data adapter boundary. No feed is connected in Phase 1."""

from datetime import date
from typing import Iterable

from halaltradeai.market_data import Market, Quote, Stock


class SaudiMarketData:
    def history(self, stock: Stock, start: date, end: date) -> Iterable[Quote]:
        if stock.market is not Market.SAUDI or start > end:
            raise ValueError("Expected a Saudi stock and an ordered date range")
        raise NotImplementedError("Supply a verified Saudi historical stock-data source")
