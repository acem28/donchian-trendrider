# Donchian TrendRider: a trend-following research and execution engine

**A test-driven study of a Donchian-breakout trend strategy on XAUUSD H4: one pure strategy core, a backtester with
in-sample / out-of-sample stats, and a guarded live-execution engine for a MetaTrader 5 demo account.**

![Python](https://img.shields.io/badge/Python-3-3776AB) ![Tests](https://img.shields.io/badge/tests-33%20passing-brightgreen) ![Status](https://img.shields.io/badge/status-research%20%2F%20demo%20only-orange) ![License](https://img.shields.io/badge/license-All%20rights%20reserved-lightgrey)

> **Research project, not investment advice.** It runs on a demo account only. The backtest edge is thin and
> unproven (see [Results and limitations](#results-and-limitations)). Nothing here suggests the strategy is
> profitable.

## The problem

Retail strategy code usually has two separate implementations: one for the backtest and one for live trading. They
drift apart, so live results can't be compared with the test. Live bots also tend to lack hard safety rails. This
project is an engineering exercise in avoiding both problems:

- One set of **pure, unit-tested strategy primitives** is shared by the backtester and the live engine.
- The **live engine is safe by default**: dry-run mode, orders isolated by magic number, a real-money guard, and a
  daily kill-switch.
- An **honest version log** records known limitations next to every result.

## Key features

- **Strategy core** (`strategy.py`, `indicators.py`):
  - Regime gate: EMA200 plus its slope, and ADX > 20
  - Dual Donchian breakout entries (20 / 55 bars)
  - ATR-based position sizing per unit, pyramiding up to 4 units
  - Chandelier, channel and hard-stop exits
  - All parameters live in a `Params` dataclass
- **Backtester** (`backtest.py`):
  - Bar-by-bar event loop with intrabar stop fills (the fill happens at the stop level, not at the close)
  - Spread costs
  - Trade log and equity curve
  - 70/30 in-sample / out-of-sample statistics
- **Live engine** (`live_runner.py` + `mt5_broker.py`):
  - The same primitives run on the live MT5 feed, one decision per closed H4 bar
  - `dry` mode logs the orders it *would* send; `trade` mode sends them
  - `--once` runs a single step
  - Broker calls sit behind a thin wrapper, so the runner is tested against a fake broker
- **Safety rails:**
  - Only positions with the bot's own magic number are ever touched
  - `CONFIRM_REAL_MONEY = False` refuses to trade on a real account
  - A daily loss kill-switch
  - A read-only terminal probe (`mt5_live_check.py`)
- **Tests:** 33 pytest tests cover indicators, signals, sizing and rounding, the real-money guard, and proof that a
  dry run sends nothing.

## Architecture

![Architecture](docs/images/architecture.svg)

```mermaid
flowchart LR
    F[fetch_data.py<br/>MT5 history to CSV] --> I[indicators.py]
    I --> S[strategy.py<br/>pure primitives]
    L[Live MT5 feed<br/>closed H4 bars] --> S
    S --> B[backtest.py<br/>IS / OOS stats]
    S -->|same primitives| R[live_runner.py<br/>dry / trade + safety rails]
    B --> O[(trade log + equity curve)]
    R -->|orders, trade mode only| K[mt5_broker.py<br/>magic-number isolation]
```

## Tech stack

Python · pandas · NumPy · Matplotlib · MetaTrader5 Python API · pytest.

## Setup

Requires Windows with a MetaTrader 5 terminal installed and logged in to a **demo** account. The bot never handles
credentials; it attaches to the running terminal.

```bash
pip install -r requirements.txt pytest
pytest -q                      # 33 passed
python mt5_live_check.py       # read-only probe: account type, symbol specs, sizing inputs
python fetch_data.py           # XAUUSD.p H4 history -> data/xauusd_h4.csv
python backtest.py             # output/trade_log.csv, output/equity_curve.png, IS/OOS stats
python live_runner.py --once   # one dry-run step (MODE = "dry" by default)
```

The symbol, magic number, risk per unit, kill-switch level and mode are constants at the top of `live_runner.py` and
`mt5_broker.py`. No environment variables or secrets are needed.

## Results and limitations

Backtest of XAUUSD H4, 2022–2026, spread-only costs (from [VERSION_LOG.md](VERSION_LOG.md)):

| Metric | Value |
|---|---|
| Trades | 109 |
| Win rate | 27.5% |
| Profit factor | 1.19 |
| Average winner / loser | ~3.1× |
| Max drawdown | ~35% of starting equity |

![Backtest equity curve](docs/images/equity_curve.png)

*Backtest output from `backtest.py`. It is not live performance.*

Known limitations, documented in the version log:

- The edge is thin. PF 1.19 models spread only, and slippage or weekend gaps could erase it.
- The test covers one instrument, one ~4-year regime and fewer than 110 trades.
- A drawdown of ~35% is far above typical prop-account limits.
- The v1 kill-switch uses the wrong baseline for a peak-based daily limit.

## Roadmap

From the version log, by priority:

1. **v1.1, risk:** a kill-switch measured from the day's peak, a total-drawdown guard, and lower risk per unit.
2. **v1.2, validate the edge:** add slippage and gaps through stops to the backtest, then check whether PF > 1 still
   holds.
3. **v1.3, breadth:** longer history and other trend markets. A real edge should show on more than one market.
4. **v2:** out-of-sample parameter-robustness checks and a news blackout.

Design docs: [docs/specs/backtest-design.md](docs/specs/backtest-design.md) ·
[docs/plans/backtest-implementation-plan.md](docs/plans/backtest-implementation-plan.md)

## License

Copyright (c) 2026 Fabion Minaj. All rights reserved. See [LICENSE](LICENSE).
