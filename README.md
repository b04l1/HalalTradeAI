# HalalTradeAI — Phase 1

An offline Python 3.12 scaffold for Sharia-screened stock research, backtesting,
and cash-only paper trading in Saudi and US stocks. Default simulation capital
is **SAR 2,000**. There are no brokerage connections, live orders, network feeds,
web UI, or third-party dependencies.

## Run the checks

From the repository root, use Python 3.12:

```powershell
python --version
python -m venv .venv
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The existing development environment uses Python 3.12.10. On macOS/Linux, use
`python3.12 -m venv .venv` and `.venv/bin/python -m unittest discover -s tests -v`.
`requirements.txt` deliberately has no packages to install. Tests use `unittest`;
all synthetic prices, FX values and classifications are explicitly marked as
`TEST_ONLY` fixtures under `tests/`. No market data or Sharia rulings are bundled.

## Architecture

```text
halaltradeai/
  config.py           Simulation defaults, validated limits, logging setup
  market_data/
    __init__.py       Stock, Market, Quote, MarketDataProvider interface
    saudi.py          Unconnected Saudi stock-data adapter
    us.py             Unconnected US stock-data adapter
  sharia.py           Status/evidence models, screening interface, local CSV provider
  strategy.py         Strategy interface and HOLD-only baseline
  risk.py             Whole-share sizing, exposure caps, maximum-loss gate
  portfolio.py        In-memory cash and long-stock position ledger
  paper_trading.py    Screened, risk-checked simulated orders and fills
  backtesting.py      Single-stock replay using the paper-trading account
tests/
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
needed. Use `PaperTradingAccount` for orders. `Portfolio` is a low-level accounting
component: its cash/ownership checks do not replace screening and risk checks.

## Sharia evidence is required

Only the exact `SHARIA_COMPLIANT` status is eligible. `HARAM`, `DOUBTFUL`,
`UNKNOWN`, absent records, provider failures, and records outside their validity
window are excluded. The AI and the strategy never infer or manufacture a ruling.
Stock identity includes its market, so identical symbols in different markets
cannot share a screening record accidentally.

The development provider accepts manually verified `ScreeningRecord` objects or
a UTF-8 CSV with these exact columns in this order:

```csv
symbol,market,status,source,verified_by,verified_on,valid_until
```

Use `SAUDI` or `US` for the market, an exact `ShariaStatus` value for status,
nonempty source/reference and verifier fields, and `YYYY-MM-DD` dates. Obtain
each record from a trusted external screening source or a human-verified
dataset. `verified_on` must be the date that evidence was actually available;
do not backdate today's review to make a historical stock eligible.

```python
from halaltradeai.sharia import LocalScreeningProvider

screening = LocalScreeningProvider.from_csv("data/sharia_verified.csv")
```

Both date boundaries are inclusive. Duplicate stocks, missing columns, invalid
statuses, and malformed records reject the dataset. There is one review interval
per stock in this scaffold; historical reclassifications require a future provider
with dated evidence history. Field validation cannot authenticate a source or
prove that a human performed the review; the operator is responsible for that
verification and for supplying accurate effective dates.

An empty provider approves nothing. If an already-owned stock loses eligibility,
it can only be liquidated; it cannot generate new strategy entries. Exiting an
existing holding is permitted so exclusion cannot trap a position. The next
supplied price update liquidates that holding at the observed price.

## Prices, currencies and replay

The Saudi and US adapters intentionally raise `NotImplementedError`: they must
be supplied with an appropriate verified historical data source in a later phase.
They do not fabricate prices, request credentials, or contact any service.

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
