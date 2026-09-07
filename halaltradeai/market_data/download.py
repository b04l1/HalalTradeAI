"""Manually inspect historical daily candles from the development provider."""

import argparse
from datetime import date
import sys

from halaltradeai.market_data import Market, MarketDataProvider, Stock
from halaltradeai.market_data.yahoo import YFinanceMarketData


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("symbol", help="Yahoo stock symbol, e.g. 2222.SR or AAPL")
    parser.add_argument("start", type=date.fromisoformat, help="Inclusive start date (YYYY-MM-DD)")
    parser.add_argument("end", type=date.fromisoformat, help="Inclusive end date (YYYY-MM-DD), before today")
    args = parser.parse_args(argv)
    try:
        stock = Stock(args.symbol, Market.SAUDI if args.symbol.endswith(".SR") else Market.US)
        provider: MarketDataProvider = YFinanceMarketData()
        candles = list(provider.history(stock, args.start, args.end))
    except (ValueError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(f"Symbol: {stock.symbol}")
    print(f"Candles: {len(candles)}")
    print(f"First date: {candles[0].as_of}")
    print(f"Last date: {candles[-1].as_of}")
    print(f"First close: {candles[0].close}")
    print(f"Last close: {candles[-1].close}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
