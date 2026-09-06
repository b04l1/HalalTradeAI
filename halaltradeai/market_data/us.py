"""US stock-data adapter boundary. No feed or FX source is connected."""

from datetime import date
from typing import Iterable

from halaltradeai.market_data import Market, Quote, Stock


class USMarketData:
    def history(self, stock: Stock, start: date, end: date) -> Iterable[Quote]:
        if stock.market is not Market.US or start > end:
            raise ValueError("Expected a US stock and an ordered date range")
        raise NotImplementedError("Supply verified US historical stock data and dated FX rates")
