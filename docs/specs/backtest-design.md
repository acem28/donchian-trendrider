# Donchian TrendRider — Backtest Engine Design

## Goal

Backtest the "Donchian TrendRider v2" trend-following strategy on XAUUSD H4 data
using the user's own live MT5 terminal for historical prices, producing the
equity curve / trade log / stats needed to decide whether it's worth ever
running live. **This is Phase 1 only — no live or demo order execution.**
Phase 2 (wiring validated signals into a live/demo execution loop) is a
separate future spec, gated on these backtest results.

## Non-goals

- No live/demo trade execution in this phase.
- No optimization/parameter search beyond what's needed to sanity-check the
  "sensitive" parameters called out in the spec (ADX threshold, initial stop
  multiple, chandelier width).
- No multi-instrument backtest (indices/BTC/ETH from the original spec) —
  XAUUSD only for v1 of this backtest.

## Strategy rules (Donchian TrendRider v2)

Full spec as provided by the user:

- **Regime gate** (all must pass): `close > EMA200` (longs) / `close < EMA200`
  (shorts); EMA200 slope positive/negative vs. 20 bars ago; `ADX(14) > 20`.
- **Entry — System 1 (primary):** close breaks the 20-bar Donchian channel in
  the trend direction, all regime gates pass. Skipped if the previous closed
  trade was a winner (loser-filter).
- **Entry — System 2 (failsafe):** if System 1 was skipped by the loser-filter,
  still enter on a break of the wider 55-bar channel.
- **Sizing:** `N` = ATR(14). One unit risks 1% of equity at a 2N initial stop
  distance. Position size is inversely proportional to N.
- **Pyramiding:** add one unit every 0.5N in favor, up to 4 units total. Each
  add ratchets the stop up by 0.5N.
- **Exits (first to trigger):** chandelier trailing stop (highest-high-since-entry
  − 3N, long / lowest-low-since-entry + 3N, short, ratchets one direction only);
  10-bar opposite-channel close; initial 2N hard stop (active until chandelier
  overtakes it).

Parameter table (defaults, "sensitive" ones flagged for later tuning only on
out-of-sample data): System-1 entry 20 bars, System-2 entry 55 bars, exit
channel 10 bars, EMA 200 (slope lookback 20), min ADX 20 (sensitive), ATR/N
length 14, initial stop 2N (sensitive), risk 1%/unit, max 4 units, add step
0.5N, chandelier 3N (sensitive).

## Data

- **Source:** live MT5 terminal (`MetaTrader5` Python package), symbol
  `XAUUSD.p`, timeframe H4.
- **Range:** 2022-05-27 → now (~6,400 bars) — confirmed via
  `mt5.copy_rates_range`; broker does not have history back to 2018 as the
  original spec assumed.
- **Storage:** fetched once via `fetch_data.py`, cached to a local CSV
  (`data/xauusd_h4.csv`) so repeated backtest runs don't re-hit MT5 and stay
  reproducible.
- **Split:** first 70% of bars = in-sample, last 30% = out-of-sample, per the
  strategy's own validation protocol.

## Cost model

- **Spread:** live spread pulled from `mt5.symbol_info("XAUUSD.p")` — ~22
  points (~$0.22/oz) at design time, applied on entry and exit.
- **Swap:** long -77.92 / short +25.18 (per lot per rollover, from
  `symbol_info`) applied for bars held overnight (H4 holds can span days).
- **Commission:** none — confirmed spread-only account.

## Architecture

Single project folder, four scripts:

1. **`fetch_data.py`** — connects to MT5, pulls XAUUSD.p H4 bars for the
   confirmed range, writes `data/xauusd_h4.csv`.
2. **`indicators.py`** — hand-rolled pandas functions: `ema`, `ema_slope`,
   `atr` (N), `adx`, `donchian` (parametrized period). No new dependency —
   pandas/numpy only.
3. **`strategy.py`** — pure functions implementing the rules above: given a
   bar-indexed DataFrame with indicators already attached, produce entry/exit/
   pyramid signals bar-by-bar. Stateful trade/position tracking lives here
   (current units held, stop levels, last-trade-outcome for the loser-filter).
4. **`backtest.py`** — event loop: walks the CSV bar-by-bar, calls into
   `strategy.py`, applies the cost model, tracks equity, and at the end
   produces:
   - `output/trade_log.csv` (entry/exit time, side, units, price, P/L, reason)
   - `output/equity_curve.png` (matplotlib line chart)
   - printed summary stats (win rate, profit factor, max drawdown, trade
     count) — computed separately for in-sample and out-of-sample slices.

## Testing

- **`test_indicators.py`** — assert-based checks (no framework) verifying
  `ema`, `atr`, `donchian` against a small hand-computed synthetic series
  (~10 bars), plus a smoke test that runs `backtest.py`'s pipeline on a short
  bar slice and asserts it completes without error and produces a non-empty
  trade log.

## Open risks / honest caveats (carried over from the strategy spec)

- Only ~4 years of history (2022–now) vs. the 100+ trades / multi-regime
  ideal the spec calls for — results should be read as a first signal, not
  proof.
- Backtest fills are idealized (no slippage beyond spread, no gap-through-stop
  modeling) — the spec itself flags gap risk (CPI/NFP moves) as unmodeled.
- Pyramiding logic is the most implementation-error-prone part (stop
  ratcheting across up to 4 units) — the smoke test only checks it runs, not
  that the P/L math is correct, so trade log spot-checks against a few manual
  bar-by-bar calculations are worth doing before trusting the results.
