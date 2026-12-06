# HalalTradeAI — Phase 2B

> **Development disclaimer:** HalalTradeAI is still under active development. It is an experimental research and simulation scaffold, not production trading software, investment advice, or a guarantee of returns. Do not use it for live trading or rely on its outputs without independent verification.

A Python 3.12 scaffold for Sharia-screened stock research, offline backtesting,
and cash-only paper trading in Saudi and US stocks. Phase 2A adds historical
**daily OHLCV downloads only**. Default simulation capital is **SAR 2,000**.
Phase 2B requires verified AAOIFI assessments and an explicit freshness policy
at the existing Sharia gate. It connects no Sharia API.
There are no live prices, streaming, brokerage connections, live order execution,
web UI, database, or application data cache.

**yfinance is a temporary development/research provider, not a production
market-data source.** Replace it with a licensed provider before production use.
See the [yfinance project and data-use notice](https://pypi.org/project/yfinance/).

## Run the checks

From the repository root, use Python 3.12:

```powershell
python --version
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -q
```

The existing development environment uses Python 3.12.10. On macOS/Linux, use
`python3.12 -m venv .venv`, `.venv/bin/python -m pip install -r requirements.txt`,
and `.venv/bin/python -m pytest -q`.
`requirements.txt` includes yfinance and pytest for development/testing; pip
installs their required dependencies, including pandas. Tests use `unittest`
with pytest discovery and mock external market-data requests, so the suite needs no
internet access. Synthetic prices, FX values and classifications are explicitly
marked as `TEST_ONLY` fixtures under `tests/`. No market data or Sharia rulings
are bundled.

## Architecture

```text
halaltradeai/
  config.py           Simulation defaults, validated limits, logging setup
  market_data/
    __init__.py       Stock, Market, Quote, DailyCandle, MarketDataProvider interface
    saudi.py          Saudi boundary accepting a historical provider
    us.py             US boundary accepting a historical provider
    yahoo.py          Isolated yfinance daily-data adapter (research/development)
    download.py       Manual historical-download CLI
  sharia.py           AAOIFI evidence gate, local CSV provider, inactive Zoya boundary
  strategy.py         Strategy interface and HOLD-only baseline
  risk.py             Whole-share sizing, exposure caps, maximum-loss gate
  portfolio.py        In-memory cash and long-stock position ledger
  paper_trading.py    Screened, risk-checked simulated orders and fills
  backtesting.py      Single-stock replay using the paper-trading account
tests/
  test_market_data.py Mocked daily ingestion, validation, normalization and CLI
  test_sharia.py      Explicit exclusions and evidence validation
  test_risk.py        Sizing, exposure, losses, cash and input controls
  test_simulation.py  Shared execution gates and replay behavior
```

Backtesting and paper trading share one path:

```text
Caller-supplied historical prices + dated FX
  -> verified Sharia eligibility
  -> strategy signal (baseline: HOLD)
  -> Sharia recheck and risk checks
  -> simulated fill -> portfolio ledger
```

Models are typed dataclasses. Interfaces use `typing.Protocol`; no service
framework, database, dependency-injection container, or brokerage abstraction is
needed. `PaperTradingAccount.buy` is the only supported purchase entry point;
it enforces Sharia screening and risk checks before committing the ledger.
`Portfolio` is a low-level accounting component with no public `buy` method.
Its `_apply_buy` operation is internal; direct ledger mutation is not a supported
trading API. Sales remain available after a holding loses Sharia eligibility.

## Historical daily market data

From the repository root with the virtual environment activated:

```powershell
python -m halaltradeai.market_data.download 2222.SR 2025-01-01 2025-12-31
python -m halaltradeai.market_data.download AAPL 2025-01-01 2025-12-31
```

The package is named `halaltradeai`. Without activation, replace `python` with
`.\.venv\Scripts\python.exe` on Windows or `.venv/bin/python` on macOS/Linux.
These manual commands contact Yahoo and print the symbol, candle count, first
and last dates, and first and last closes. Invalid input, empty/malformed data,
or provider failure produces an error and a nonzero exit code.

Saudi symbols use four digits plus `.SR`, including `2222.SR`, `1120.SR`, and
`2010.SR`. US symbols use one to five uppercase letters, optionally followed by
a hyphen and share-class letter, including `AAPL`, `MSFT`, `NVDA`, and `BRK-B`.
Whitespace, lowercase, unsupported syntax, and market/symbol mismatches are
rejected before downloading. Syntax validation does not verify an instrument's
listing or asset type; missing symbols/data still fail the request.

`MarketDataProvider.history(stock, start, end)` accepts a `Stock` and two plain
`datetime.date` values. Both boundaries are **inclusive**; the Yahoo adapter
translates the end to Yahoo's exclusive boundary. The end must precede today's
exchange-local date, so unfinished/current-day bars are never requested.
`YFinanceMarketData` implements this interface for both markets. The existing
`SaudiMarketData` and `USMarketData` boundaries accept any `MarketDataProvider`
through their constructor, including `SaudiMarketData(YFinanceMarketData())`.
Without an explicitly supplied provider, they remain unconnected.

Each immutable `DailyCandle` contains `symbol`, `as_of` (the trading date),
`open`, `high`, `low`, `close`, optional `adjusted_close`, integer `volume`, and
`market`. Prices are finite positive `Decimal` values in SAR or USD, always
constructed from decimal text. For Yahoo floats that round-trip exactly through
binary32, the adapter uses the shortest decimal text preserving that binary32
value (for example, `28.049999237060547` becomes `28.05`). This infers binary32
origin; floats alone cannot establish the original decimal intent. Other floats
use `Decimal(str(value))`; strings and Decimals retain their supplied precision.
The same conversion applies to OHLC and adjusted close, with no fixed number of
decimal places. It reuses NumPy, already required by yfinance.
OHLC bounds and nonnegative whole-share volume are validated. Missing adjusted
close becomes `None`; it is never replaced with close. Missing/invalid OHLCV
rejects the dataset, as do duplicate normalized dates and out-of-range rows.

Aware timestamps are converted to `Asia/Riyadh` for Saudi or `America/New_York`
for US before extracting their calendar date. Naive daily timestamps are treated
as exchange-local labels. The result is sorted chronologically; gaps stay gaps.
No holiday calendar, completeness guarantee, forward fill, or synthetic candles
are added. The adapter requests `interval="1d"`, disables automatic/back
adjustment and repair, and retains NaN rows for validation. It validates the
frame yfinance returns; it cannot recover information already changed or omitted
upstream by Yahoo/yfinance. Provider-adjusted close is kept separate from OHLC.

Only `market_data/yahoo.py` imports yfinance/pandas/NumPy. Replacing that adapter with
a licensed implementation of `MarketDataProvider` does not change strategy,
backtesting, portfolio, or risk modules. The previously unused history contract
now returns candles rather than simulation `Quote` objects. `Quote` is unchanged:
turning candles into simulation quotes still requires an explicit price choice
and dated FX, which this ingestion phase does not supply.

## Sharia evidence is required

The existing `is_eligible(provider, stock, on_date) -> bool` is the shared decision
used by paper trading and backtesting. Approval requires **COMPLIANT**, explicitly
recorded **AAOIFI** methodology, **VERIFIED** provenance, a nonempty source and
verifier, a report date, and a verification date. `NON_COMPLIANT`, `QUESTIONABLE`,
`UNRATED`, `UNKNOWN`, missing/malformed evidence, provider errors, unknown
methodology, and inferred or sandbox evidence all fail closed. Existing enum names
`SHARIA_COMPLIANT`, `HARAM`, and `DOUBTFUL` remain aliases for `COMPLIANT`,
`NON_COMPLIANT`, and `QUESTIONABLE`; their old string values also map explicitly.

Configure `max_assessment_age_days` explicitly on the provider. There is **no
universal or default Sharia validity period**: `None` means unconfigured and
blocks every approval. Nonnegative integer days are accepted; zero permits only
the report date. The shared gate measures age from `report_date`, inclusively,
so a fresh verification cannot renew an old assessment. Both report and
verification dates must be on or before the evaluation date, and verification
cannot precede the report. An optional `valid_until` further limits approval
through that date, inclusively; omitting expiry never bypasses the age policy.

`ScreeningRecord.stock` retains the existing symbol-plus-market identity, so
Saudi and US stocks cannot share assessments merely because tickers match.
The local provider retains each immutable record, including its source and report
date. Approval logs include that source, report date, and optional source ID.
Logging follows the existing opt-in configuration; this is not a persistent audit
store.

The development provider accepts manually verified `ScreeningRecord` objects or
a UTF-8 CSV with these exact columns in this order:

```csv
symbol,market,status,source,verified_by,verified_on,valid_until,methodology,report_date,provenance,source_id,notes
```

Use `SAUDI` or `US`, explicit status/methodology/provenance enum values, and strict
`YYYY-MM-DD` dates. `valid_until`, `source_id`, and `notes` may be blank. Required
evidence fields may not be blank. Old CSV files missing the new metadata columns
are rejected; the loader never invents AAOIFI methodology, report dates, or
verification provenance. The dataclass likewise requires explicit `methodology`,
`report_date`, and `provenance` keyword arguments.

Obtain each assessment from an externally verified report supplied by the
operator. `verified_on` is when that evidence was actually verified and available;
do not backdate today's review to make a historical stock eligible. Set
`review_policy_days` to your explicitly chosen maximum age before loading:

```python
from halaltradeai.sharia import LocalScreeningProvider

screening = LocalScreeningProvider.from_csv(
    "data/sharia_verified.csv", max_assessment_age_days=review_policy_days,
)
```

Duplicate stocks reject the entire dataset, including conflicting assessments;
no last-row or preferred-source selection can turn a conflict into approval.
There is one assessment per stock in this phase. Field validation cannot
authenticate a report or prove that someone verified it. The operator is
responsible for truthful provenance and dates. `VERIFIED` means an externally
verified ruling, never an AI-generated or inferred classification. Mark inferred
assessments `INFERRED` and sandbox data `SANDBOX`; neither may approve a trade,
even with `COMPLIANT` status. No sector guessing or financial-ratio calculations
are performed.

`ZoyaScreeningProvider` is an inactive implementation of the existing
`ScreeningProvider` boundary: it returns no assessment, makes no network calls,
and takes no API key. A future production GraphQL implementation must return
verified evidence under the same identity, methodology, provenance, conflict,
and date rules, with an explicit age policy; consumer modules need not change.
**Zoya sandbox responses are test/randomized integration data, never real
compliance evidence.** No Zoya response parsing or sandbox integration is enabled.

An empty provider approves nothing. If an already-owned stock loses eligibility,
it can only be liquidated; it cannot generate new strategy entries. Exiting an
existing holding is permitted so exclusion cannot trap a position. The next
supplied price update liquidates that holding at the observed price.

## Prices, currencies and replay

Historical ingestion supplies native-currency daily candles only. It does not
connect downloaded candles to the simulation automatically or fetch FX rates.

`Quote.price` is the stock's native currency (SAR for Saudi, USD for US).
Every quote requires an explicit positive `Decimal` `sar_per_unit` conversion
factor. It must be exactly `Decimal("1")` for SAR. For USD, supply the dated rate
from your chosen source; the scaffold does not assume or fetch an FX rate.
Prices, stops, capital and risk calculations use `Decimal`; pass decimal strings,
not floats. Stops and portfolio values are in SAR. Ledger arithmetic retains
Decimal precision without modelling broker or currency settlement rounding.

`run_backtest` accepts one stock with strictly increasing daily quote dates.
Strategy decisions use only prior eligible observations and execute at the next
observed quote, with a fresh eligibility check. This avoids filling a signal at
the same close used to create it. It is a basic replay, not an exchange execution
model. The last observation cannot create a fill beyond the supplied data.

Paper trading is also offline: callers explicitly supply dated quotes. A price
update marks holdings and processes protective exits at observed prices.
All open positions need valuations for the purchase date before new exposure
is allowed. Account dates cannot move backward, including after a position is
closed. There is no background quote polling or automatic live execution.

An empty replay is a safe smoke check that uses no invented market data:

```python
from decimal import Decimal
from halaltradeai.backtesting import run_backtest
from halaltradeai.config import configure_logging
from halaltradeai.sharia import LocalScreeningProvider
from halaltradeai.strategy import BaselineStrategy

configure_logging()
account = run_backtest([], LocalScreeningProvider(), BaselineStrategy())
assert account.portfolio.cash_sar == Decimal("2000")
assert not account.portfolio.positions
```

## Risk controls and safety constraints

Defaults are illustrative engineering settings for simulation, not recommended
allocations or promises about returns:

| Control | Default |
| --- | --- |
| Starting capital | SAR 2,000 |
| Maximum individual position value | 20% of current equity |
| Maximum total stock exposure | 80% of current equity |
| Estimated loss from a new entry to its stop | 1% of current equity |
| Portfolio loss halt | 5% of starting capital |

Position sizing rounds down to whole shares and uses the tightest cash,
position-value, portfolio-exposure and stop-risk allowance. Stops must be positive
and below the purchase price. New entries stop at the portfolio loss boundary,
including realized and unrealized losses. The account latches this halt for the
rest of the simulation. It supports only one open position per stock; close it
before reopening. Exposure caps constrain new orders; market movements can move
existing holdings beyond those percentages without an automatic rebalance.

Stops fill at the next supplied price, which can be worse than the stop. Gaps,
missing quotes and sparse observations can cause losses beyond configured limits;
these controls cannot guarantee a maximum realized loss or a return. No weekly
profit target, return guarantee, or optimization for an unrealistic target exists.

Only cash purchases of whole stock shares and sales of owned shares exist.
Negative/fractional quantities, overspending and selling unowned shares are
rejected. There are no order types or integrations for leverage, margin, short
selling, options, futures, CFDs or other derivatives. A `Stock` and its manually
verified dataset must refer to an actual stock; the scaffold does not independently
authenticate an exchange's instrument directory.

This phase does not model fees, slippage beyond observed gaps, liquidity,
corporate actions, settlement, taxes, trading calendars, or survivorship bias.
These omissions make replay results unsuitable as evidence of attainable returns.
The ledger and fill history live only in memory and reset when the process exits.

## Configuration and secrets

`RiskLimits` holds validated Decimal limits; account capital defaults to SAR 2,000.
Applications call `configure_logging()` explicitly. It reads the optional
`HALALTRADEAI_LOG_LEVEL` environment variable and logs simulated fills and
rejections. Library imports do not configure global logging.

`.env.example` documents the logging variable. The standard library does not
automatically load `.env`; set variables in the shell, for example:

```powershell
$env:HALALTRADEAI_LOG_LEVEL = "INFO"
```

No credentials are required. `.env`, `.env.*` (except `.env.example`), local
`data/`, `logs/`, virtual environments and Python caches are ignored by Git.
Never put secrets in code, screening source fields, logs, or committed files.
