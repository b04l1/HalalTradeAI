# Contributing to HalalTradeAI

Thank you for helping improve HalalTradeAI. The project is still under active development and is intended for research, offline backtesting, and cash-only paper-trading simulation.

## Development setup

Use Python 3.12 from the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -q
```

Before opening a pull request, run the full test suite and keep changes focused. Do not add credentials, private screening data, live brokerage integrations, or generated local files to the repository.

## Pull requests

Describe the problem, summarize the change, and include relevant test results. Changes to risk controls, Sharia evidence handling, market-data boundaries, or trading behavior should include regression tests.

This project does not provide investment advice or guarantee returns. Contributions should preserve its fail-closed screening behavior and its offline, simulated-trading boundaries.
