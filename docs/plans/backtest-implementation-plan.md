# Donchian TrendRider Backtest Implementation Plan


**Goal:** Build a backtest engine for the "Donchian TrendRider v2" strategy on XAUUSD H4 data pulled from the user's live MT5 terminal, producing a trade log, equity curve, and in-sample/out-of-sample stats. No live/demo order execution in this plan.

**Architecture:** Four scripts in `~/trading/donchian-trendrider/`: `fetch_data.py` (MT5 → CSV), `indicators.py` (pure indicator math), `strategy.py` (pure decision functions: regime gate, entries, sizing, pyramiding, exits), `backtest.py` (stateful event loop + cost model + reporting). Indicators and strategy decisions are pure functions with no internal state; `backtest.py` owns all mutable position/equity state and calls into them bar-by-bar.

**Tech Stack:** Python 3.14, `MetaTrader5`, `pandas`, `numpy`, `matplotlib`.

## Global Constraints

- Symbol: `XAUUSD.p`, timeframe: H4 (`mt5.TIMEFRAME_H4`).
- Data range: 2022-05-27 → now (broker's actual available history, not the 2018 the original strategy spec assumed).
- Cost model: spread-only, ~22 points ≈ $0.22/oz (from live `symbol_info`), no commission. Swap: long -77.92 / short +25.18 per lot per day held (approximated as calendar days from first entry to exit, not per-unit — a `ponytail:` simplification, upgrade path noted in code).
- Contract size: 100 oz/lot (from `symbol_info`, i.e. $1 price move = $100 P/L per lot).
- Backtest starting equity: $10,000 (arbitrary round number for backtest purposes — not tied to the live account balance).
- Risk per unit: 1% of current equity. Max 4 units per position (pyramiding).
- In-sample/out-of-sample split: first 70% / last 30% of the bar date range.
- No new dependencies beyond `pandas`, `numpy`, `matplotlib`, `MetaTrader5` — all already installed or being installed in Task 1.
- All indicator/strategy functions are pure (no hidden state) so they can be unit-tested without a live MT5 connection. Only `fetch_data.py` touches MT5.

---

### Task 1: Project setup and data fetch

**Files:**
- Create: `requirements.txt`
- Create: `fetch_data.py`

**Interfaces:**
- Produces: `fetch_and_save(path="data/xauusd_h4.csv") -> pd.DataFrame` with columns `time, open, high, low, close, tick_volume`, `time` as a `pandas.Timestamp` column. This CSV is what `backtest.py` (Task 6) reads via `pd.read_csv(path, parse_dates=['time'])`.

- [ ] **Step 1: Write `requirements.txt`**

```
MetaTrader5
pandas
numpy
matplotlib
```

- [ ] **Step 2: Write `fetch_data.py`**

```python
import os
from datetime import datetime

import MetaTrader5 as mt5
import pandas as pd

SYMBOL = "XAUUSD.p"
TIMEFRAME = mt5.TIMEFRAME_H4
START = datetime(2022, 5, 27)


def fetch_and_save(path="data/xauusd_h4.csv"):
    if not mt5.initialize():
        raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}")

    mt5.symbol_select(SYMBOL, True)
    rates = mt5.copy_rates_range(SYMBOL, TIMEFRAME, START, datetime.now())
    mt5.shutdown()

    if rates is None or len(rates) == 0:
        raise RuntimeError("No rates returned from MT5")

    df = pd.DataFrame(rates)
    df["time"] = pd.to_datetime(df["time"], unit="s")
    df = df[["time", "open", "high", "low", "close", "tick_volume"]]

    os.makedirs(os.path.dirname(path), exist_ok=True)
    df.to_csv(path, index=False)
    print(f"Saved {len(df)} bars to {path} ({df['time'].iloc[0]} -> {df['time'].iloc[-1]})")
    return df


if __name__ == "__main__":
    fetch_and_save()
```

- [ ] **Step 3: Install dependencies**

Run: `pip install -r requirements.txt`
Expected: `MetaTrader5`, `pandas`, `numpy`, `matplotlib` report "Requirement already satisfied" or install successfully (MetaTrader5/pandas/numpy already installed from earlier session work).

- [ ] **Step 4: Run the fetch and verify the output**

Run: `python fetch_data.py`
Expected output: `Saved 6400+ bars to data/xauusd_h4.csv (2022-05-27 ... -> <today's date> ...)`

Then verify the CSV directly:

Run: `python -c "import pandas as pd; df = pd.read_csv('data/xauusd_h4.csv'); print(df.shape); print(df.head()); print(df.tail())"`
Expected: shape shows 6 columns and 6000+ rows; `time` column values are ISO-formatted timestamps starting 2022-05-27 and ending near today; no NaN values in `open/high/low/close`.

- [ ] **Step 5: Commit**

```bash
git add requirements.txt fetch_data.py
git commit -m "Add MT5 data fetch script for XAUUSD H4"
```

---

### Task 2: Core indicators — EMA, EMA slope, ATR, Donchian

**Files:**
- Create: `indicators.py`
- Create: `test_indicators.py`

**Interfaces:**
- Produces:
  - `ema(series: pd.Series, span: int) -> pd.Series`
  - `ema_slope(series: pd.Series, span: int, lookback: int) -> pd.Series`
  - `true_range(high: pd.Series, low: pd.Series, close: pd.Series) -> pd.Series`
  - `atr(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series`
  - `donchian(high: pd.Series, low: pd.Series, period: int) -> tuple[pd.Series, pd.Series]` (returns `(upper, lower)`)
- Consumed by: `strategy.py` (Task 4) and `test_indicators.py` (this task, plus ADX tests added in Task 3).

- [ ] **Step 1: Write the failing tests**

Create `test_indicators.py`:

```python
import pandas as pd

from indicators import ema, ema_slope, atr, donchian


def test_ema_matches_hand_calculation():
    prices = pd.Series([10.0, 11.0, 12.0, 13.0, 14.0])
    result = ema(prices, span=3)  # alpha = 2/(3+1) = 0.5
    expected = [10.0, 10.5, 11.25, 12.125, 13.0625]
    for got, want in zip(result, expected):
        assert abs(got - want) < 1e-9


def test_ema_slope_matches_hand_calculation():
    prices = pd.Series([10.0, 11.0, 12.0, 13.0, 14.0])
    result = ema_slope(prices, span=3, lookback=2)
    assert pd.isna(result.iloc[0])
    assert pd.isna(result.iloc[1])
    assert abs(result.iloc[3] - 1.625) < 1e-9
    assert abs(result.iloc[4] - 1.8125) < 1e-9


def test_atr_matches_hand_calculation():
    high = pd.Series([10.0, 12.0, 12.5, 14.0, 15.0])
    low = pd.Series([8.0, 9.0, 11.5, 12.0, 13.0])
    close = pd.Series([9.0, 11.0, 12.0, 13.5, 14.0])
    result = atr(high, low, close, period=3)
    expected = [2.0, 2.3333333, 2.0555556, 2.0370370, 2.0246914]
    for got, want in zip(result, expected):
        assert abs(got - want) < 1e-5


def test_donchian_matches_hand_calculation():
    high = pd.Series([10.0, 12.0, 12.5, 14.0, 15.0])
    low = pd.Series([8.0, 9.0, 11.5, 12.0, 13.0])
    upper, lower = donchian(high, low, period=3)

    assert pd.isna(upper.iloc[0]) and pd.isna(upper.iloc[1])
    assert upper.iloc[2] == 12.5
    assert upper.iloc[3] == 14.0
    assert upper.iloc[4] == 15.0

    assert pd.isna(lower.iloc[0]) and pd.isna(lower.iloc[1])
    assert lower.iloc[2] == 8.0
    assert lower.iloc[3] == 9.0
    assert lower.iloc[4] == 11.5


if __name__ == "__main__":
    test_ema_matches_hand_calculation()
    test_ema_slope_matches_hand_calculation()
    test_atr_matches_hand_calculation()
    test_donchian_matches_hand_calculation()
    print("All indicator tests passed.")
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python test_indicators.py`
Expected: `ModuleNotFoundError: No module named 'indicators'` (file doesn't exist yet).

- [ ] **Step 3: Write `indicators.py`**

```python
import numpy as np
import pandas as pd


def ema(series: pd.Series, span: int) -> pd.Series:
    return series.ewm(span=span, adjust=False).mean()


def ema_slope(series: pd.Series, span: int, lookback: int) -> pd.Series:
    e = ema(series, span)
    return e - e.shift(lookback)


def true_range(high: pd.Series, low: pd.Series, close: pd.Series) -> pd.Series:
    prev_close = close.shift(1)
    tr = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    tr.iloc[0] = high.iloc[0] - low.iloc[0]
    return tr


def atr(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
    tr = true_range(high, low, close)
    return tr.ewm(alpha=1 / period, adjust=False).mean()


def donchian(high: pd.Series, low: pd.Series, period: int):
    upper = high.rolling(period).max()
    lower = low.rolling(period).min()
    return upper, lower


def adx(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
    up_move = high.diff()
    down_move = -low.diff()

    plus_dm = pd.Series(
        np.where((up_move > down_move) & (up_move > 0), up_move, 0.0), index=high.index
    )
    minus_dm = pd.Series(
        np.where((down_move > up_move) & (down_move > 0), down_move, 0.0), index=high.index
    )

    atr_smoothed = atr(high, low, close, period)

    plus_di = 100 * plus_dm.ewm(alpha=1 / period, adjust=False).mean() / atr_smoothed
    minus_di = 100 * minus_dm.ewm(alpha=1 / period, adjust=False).mean() / atr_smoothed

    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di)
    return dx.ewm(alpha=1 / period, adjust=False).mean()
```

(The `adx` function is included now since `true_range`/`atr` are shared — it's tested separately in Task 3.)

- [ ] **Step 4: Run tests to verify they pass**

Run: `python test_indicators.py`
Expected: `All indicator tests passed.`

- [ ] **Step 5: Commit**

```bash
git add indicators.py test_indicators.py
git commit -m "Add EMA, EMA slope, ATR, and Donchian indicators"
```

---

### Task 3: ADX indicator

**Files:**
- Modify: `test_indicators.py`

**Interfaces:**
- Consumes: `indicators.adx` (already written in Task 2, tested here in isolation since it's the most error-prone indicator).

- [ ] **Step 1: Add the failing test**

Add to `test_indicators.py` (above the `if __name__ == "__main__":` block):

```python
from indicators import adx


def test_adx_matches_hand_calculation():
    # Same H/L/C series as the ATR test — a clean, monotonic uptrend so
    # -DM is zero throughout and ADX should trend toward 100.
    high = pd.Series([10.0, 12.0, 12.5, 14.0, 15.0])
    low = pd.Series([8.0, 9.0, 11.5, 12.0, 13.0])
    close = pd.Series([9.0, 11.0, 12.0, 13.5, 14.0])
    result = adx(high, low, close, period=3)

    assert pd.isna(result.iloc[0])
    for i in range(1, 5):
        assert abs(result.iloc[i] - 100.0) < 1e-6
```

Update the `__main__` block to also call `test_adx_matches_hand_calculation()`.

- [ ] **Step 2: Run test to verify it fails**

Run: `python test_indicators.py`
Expected: `ImportError: cannot import name 'adx' from 'indicators'` — wait, `adx` already exists from Task 2, so instead this should already pass. Run it to confirm: if it fails, re-check the `adx` implementation from Task 2 against the hand calc above (plus_dm should be `[0, 2, 0.5, 1.5, 1]`, atr `[2.0, 2.333, 2.056, 2.037, 2.025]`, plus_di trending to ~46%, dx `[NaN, 100, 100, 100, 100]`).

- [ ] **Step 3: Run test to verify it passes**

Run: `python test_indicators.py`
Expected: `All indicator tests passed.`

- [ ] **Step 4: Commit**

```bash
git add test_indicators.py
git commit -m "Add ADX indicator test"
```

---

### Task 4: Strategy — regime gate and entry signals

**Files:**
- Create: `strategy.py`
- Create: `test_strategy.py`

**Interfaces:**
- Produces:
  - `Params` dataclass (fields: `entry_period_1=20, entry_period_2=55, exit_period=10, ema_period=200, ema_slope_lookback=20, adx_period=14, adx_min=20.0, atr_period=14, initial_stop_n=2.0, chandelier_n=3.0, add_step_n=0.5, max_units=4, risk_per_unit=0.01`)
  - `regime_ok(close, ema_val, ema_slope_val, adx_val, params, direction) -> bool`
  - `entry_signal(close, upper1_prev, lower1_prev, upper2_prev, lower2_prev, ema_val, ema_slope_val, adx_val, last_trade_won, params) -> tuple[int, int | None]` — returns `(direction, system)`, `direction` in `{1, -1, 0}`, `system` in `{1, 2, None}`.
- Consumed by: `backtest.py` (Task 6).

- [ ] **Step 1: Write the failing tests**

Create `test_strategy.py`:

```python
from strategy import Params, entry_signal


def test_entry_signal_system1_long():
    params = Params()
    direction, system = entry_signal(
        close=105, upper1_prev=100, lower1_prev=90,
        upper2_prev=110, lower2_prev=80,
        ema_val=95, ema_slope_val=1.0, adx_val=25,
        last_trade_won=False, params=params,
    )
    assert direction == 1
    assert system == 1


def test_entry_signal_loser_filter_blocks_system1():
    params = Params()
    # System-1 condition is true (close=105 breaks upper1=100) but the last
    # trade won, so System 1 is filtered; close=105 does not break the wider
    # upper2=110 either, so System 2's failsafe doesn't trigger.
    direction, system = entry_signal(
        close=105, upper1_prev=100, lower1_prev=90,
        upper2_prev=110, lower2_prev=80,
        ema_val=95, ema_slope_val=1.0, adx_val=25,
        last_trade_won=True, params=params,
    )
    assert direction == 0
    assert system is None


def test_entry_signal_system2_failsafe_triggers():
    params = Params()
    # close=115 breaks both the 20-bar (100) and 55-bar (110) channels, and
    # the last trade won, so System 1 is filtered but System 2 fires.
    direction, system = entry_signal(
        close=115, upper1_prev=100, lower1_prev=90,
        upper2_prev=110, lower2_prev=80,
        ema_val=95, ema_slope_val=1.0, adx_val=25,
        last_trade_won=True, params=params,
    )
    assert direction == 1
    assert system == 2


def test_entry_signal_regime_gate_blocks_low_adx():
    params = Params()
    direction, system = entry_signal(
        close=105, upper1_prev=100, lower1_prev=90,
        upper2_prev=110, lower2_prev=80,
        ema_val=95, ema_slope_val=1.0, adx_val=15,  # below adx_min=20
        last_trade_won=False, params=params,
    )
    assert direction == 0
    assert system is None


def test_entry_signal_short_side():
    params = Params()
    direction, system = entry_signal(
        close=85, upper1_prev=100, lower1_prev=90,
        upper2_prev=110, lower2_prev=80,
        ema_val=95, ema_slope_val=-1.0, adx_val=25,
        last_trade_won=False, params=params,
    )
    assert direction == -1
    assert system == 1


if __name__ == "__main__":
    test_entry_signal_system1_long()
    test_entry_signal_loser_filter_blocks_system1()
    test_entry_signal_system2_failsafe_triggers()
    test_entry_signal_regime_gate_blocks_low_adx()
    test_entry_signal_short_side()
    print("All strategy entry tests passed.")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python test_strategy.py`
Expected: `ModuleNotFoundError: No module named 'strategy'`

- [ ] **Step 3: Write `strategy.py`**

```python
from dataclasses import dataclass

from indicators import ema, ema_slope, atr, adx, donchian


@dataclass
class Params:
    entry_period_1: int = 20
    entry_period_2: int = 55
    exit_period: int = 10
    ema_period: int = 200
    ema_slope_lookback: int = 20
    adx_period: int = 14
    adx_min: float = 20.0
    atr_period: int = 14
    initial_stop_n: float = 2.0
    chandelier_n: float = 3.0
    add_step_n: float = 0.5
    max_units: int = 4
    risk_per_unit: float = 0.01


def regime_ok(close, ema_val, ema_slope_val, adx_val, params: Params, direction: int) -> bool:
    if direction == 1:
        trend_ok = close > ema_val and ema_slope_val > 0
    else:
        trend_ok = close < ema_val and ema_slope_val < 0
    return trend_ok and adx_val > params.adx_min


def entry_signal(
    close, upper1_prev, lower1_prev, upper2_prev, lower2_prev,
    ema_val, ema_slope_val, adx_val, last_trade_won, params: Params,
):
    long_gate = regime_ok(close, ema_val, ema_slope_val, adx_val, params, 1)
    short_gate = regime_ok(close, ema_val, ema_slope_val, adx_val, params, -1)

    sys1_long = long_gate and close > upper1_prev
    sys1_short = short_gate and close < lower1_prev

    if sys1_long or sys1_short:
        if not last_trade_won:
            return (1, 1) if sys1_long else (-1, 1)
        # Loser-filter: System 1 skipped after a winning trade. Try System 2.
        sys2_long = long_gate and close > upper2_prev
        sys2_short = short_gate and close < lower2_prev
        if sys2_long or sys2_short:
            return (1, 2) if sys2_long else (-1, 2)

    return (0, None)


def prepare_features(df, params: Params):
    df = df.copy()
    df["ema"] = ema(df["close"], params.ema_period)
    df["ema_slope"] = ema_slope(df["close"], params.ema_period, params.ema_slope_lookback)
    df["atr"] = atr(df["high"], df["low"], df["close"], params.atr_period)
    df["adx"] = adx(df["high"], df["low"], df["close"], params.adx_period)

    upper1, lower1 = donchian(df["high"], df["low"], params.entry_period_1)
    upper2, lower2 = donchian(df["high"], df["low"], params.entry_period_2)
    upper_exit, lower_exit = donchian(df["high"], df["low"], params.exit_period)

    # .shift(1): a breakout must clear the channel formed by PRIOR bars, not
    # including the current bar, or every bar would trivially "break" its own high/low.
    df["upper1_prev"] = upper1.shift(1)
    df["lower1_prev"] = lower1.shift(1)
    df["upper2_prev"] = upper2.shift(1)
    df["lower2_prev"] = lower2.shift(1)
    df["upper_exit_prev"] = upper_exit.shift(1)
    df["lower_exit_prev"] = lower_exit.shift(1)

    return df
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python test_strategy.py`
Expected: `All strategy entry tests passed.`

- [ ] **Step 5: Commit**

```bash
git add strategy.py test_strategy.py
git commit -m "Add regime gate and entry signal logic"
```

---

### Task 5: Strategy — sizing, pyramiding, and exits

**Files:**
- Modify: `strategy.py`
- Modify: `test_strategy.py`

**Interfaces:**
- Produces:
  - `unit_size(equity, atr_n, risk_per_unit, initial_stop_n, contract_size) -> float` (lots)
  - `pyramid_add_price(entry_price, atr_n, add_step_n, units_held, direction) -> float`
  - `chandelier_stop(extreme_price, atr_n, chandelier_n, direction) -> float`
  - `exit_signal(close, direction, chandelier_stop_price, exit_channel_prev, hard_stop_price) -> tuple[bool, str | None]`
- Consumed by: `backtest.py` (Task 6).

- [ ] **Step 1: Write the failing tests**

Add to `test_strategy.py` (above `__main__`):

```python
from strategy import unit_size, pyramid_add_price, chandelier_stop, exit_signal


def test_unit_size_risks_correct_dollar_amount():
    # equity=10000, risk 1% = $100. atr_n=2.0, initial_stop_n=2.0 -> stop
    # distance = 4.0 price units. contract_size=100 -> $400/lot at stop.
    # lots = 100 / 400 = 0.25
    lots = unit_size(equity=10000, atr_n=2.0, risk_per_unit=0.01,
                      initial_stop_n=2.0, contract_size=100.0)
    assert abs(lots - 0.25) < 1e-9


def test_pyramid_add_price_long():
    price = pyramid_add_price(entry_price=2000, atr_n=2.0, add_step_n=0.5,
                               units_held=1, direction=1)
    assert abs(price - 2001.0) < 1e-9


def test_pyramid_add_price_short():
    price = pyramid_add_price(entry_price=2000, atr_n=2.0, add_step_n=0.5,
                               units_held=2, direction=-1)
    assert abs(price - 1998.0) < 1e-9


def test_chandelier_stop_long():
    stop = chandelier_stop(extreme_price=2050, atr_n=2.0, chandelier_n=3.0, direction=1)
    assert abs(stop - 2044.0) < 1e-9


def test_exit_signal_chandelier_triggers_long():
    should_exit, reason = exit_signal(
        close=2043, direction=1, chandelier_stop_price=2044.0,
        exit_channel_prev=2000.0, hard_stop_price=1990.0,
    )
    assert should_exit is True
    assert reason == "chandelier"


def test_exit_signal_hard_stop_triggers_before_chandelier():
    should_exit, reason = exit_signal(
        close=1989, direction=1, chandelier_stop_price=2044.0,
        exit_channel_prev=2000.0, hard_stop_price=1990.0,
    )
    assert should_exit is True
    assert reason == "initial_stop"


def test_exit_signal_no_exit():
    should_exit, reason = exit_signal(
        close=2060, direction=1, chandelier_stop_price=2044.0,
        exit_channel_prev=2000.0, hard_stop_price=1990.0,
    )
    assert should_exit is False
    assert reason is None
```

Update `__main__` to call these six new tests too.

- [ ] **Step 2: Run test to verify it fails**

Run: `python test_strategy.py`
Expected: `ImportError: cannot import name 'unit_size' from 'strategy'`

- [ ] **Step 3: Add sizing/pyramiding/exit functions to `strategy.py`**

Append to `strategy.py`:

```python
def unit_size(equity, atr_n, risk_per_unit, initial_stop_n, contract_size):
    dollar_risk = equity * risk_per_unit
    stop_distance_price = initial_stop_n * atr_n
    dollar_per_lot_at_stop = stop_distance_price * contract_size
    return dollar_risk / dollar_per_lot_at_stop


def pyramid_add_price(entry_price, atr_n, add_step_n, units_held, direction):
    return entry_price + direction * add_step_n * atr_n * units_held


def chandelier_stop(extreme_price, atr_n, chandelier_n, direction):
    return extreme_price - direction * chandelier_n * atr_n


def exit_signal(close, direction, chandelier_stop_price, exit_channel_prev, hard_stop_price):
    if direction == 1:
        if close <= hard_stop_price:
            return True, "initial_stop"
        if close <= chandelier_stop_price:
            return True, "chandelier"
        if close <= exit_channel_prev:
            return True, "channel_exit"
    else:
        if close >= hard_stop_price:
            return True, "initial_stop"
        if close >= chandelier_stop_price:
            return True, "chandelier"
        if close >= exit_channel_prev:
            return True, "channel_exit"
    return False, None
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python test_strategy.py`
Expected: `All strategy entry tests passed.` (all assertions across both test files ran without an `AssertionError`.)

- [ ] **Step 5: Commit**

```bash
git add strategy.py test_strategy.py
git commit -m "Add position sizing, pyramiding, and exit logic"
```

---

### Task 6: Backtest engine — event loop and cost model

**Files:**
- Create: `backtest.py`
- Create: `test_backtest.py`

**Interfaces:**
- Produces: `run_backtest(df, params=None, initial_equity=10000.0, spread_price=0.22, swap_long=-77.92, swap_short=25.18, contract_size=100.0) -> tuple[pd.DataFrame, pd.DataFrame]` — returns `(trades_df, equity_df)`. `trades_df` columns: `entry_time, exit_time, direction, units, avg_entry, exit_price, pl, reason`. `equity_df` columns: `time, equity`.
- Consumes: everything from `strategy.py` (Tasks 4–5) and `indicators.py` (Tasks 2–3, indirectly via `prepare_features`).
- Consumed by: Task 7 (reporting, same file) and Task 8 (real-data run).

- [ ] **Step 1: Write the failing test**

Create `test_backtest.py`:

```python
import numpy as np
import pandas as pd

from backtest import run_backtest


def test_backtest_runs_on_synthetic_uptrend():
    n = 300
    time = pd.date_range("2023-01-01", periods=n, freq="4h")
    trend = np.linspace(1900, 2100, n)
    noise = np.sin(np.linspace(0, 40, n)) * 5
    close = trend + noise
    high = close + 2
    low = close - 2
    df = pd.DataFrame(
        {"time": time, "open": close, "high": high, "low": low, "close": close}
    )

    trades_df, equity_df = run_backtest(df)

    assert len(equity_df) > 0
    assert not equity_df["equity"].isna().any()
    assert list(trades_df.columns) == [
        "entry_time", "exit_time", "direction", "units",
        "avg_entry", "exit_price", "pl", "reason",
    ] or trades_df.empty


if __name__ == "__main__":
    test_backtest_runs_on_synthetic_uptrend()
    print("Backtest smoke test passed.")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python test_backtest.py`
Expected: `ModuleNotFoundError: No module named 'backtest'`

- [ ] **Step 3: Write `backtest.py`**

```python
from dataclasses import dataclass, field

import pandas as pd

from strategy import (
    Params,
    prepare_features,
    entry_signal,
    unit_size,
    pyramid_add_price,
    chandelier_stop,
    exit_signal,
)


@dataclass
class Position:
    direction: int
    entry_n: float
    entry_time: object
    lots: list = field(default_factory=list)
    entry_prices: list = field(default_factory=list)
    stop_price: float = 0.0
    extreme_price: float = 0.0


def run_backtest(
    df,
    params=None,
    initial_equity=10000.0,
    spread_price=0.22,
    swap_long=-77.92,
    swap_short=25.18,
    contract_size=100.0,
):
    params = params or Params()
    df = prepare_features(df, params)

    equity = initial_equity
    position = None
    last_trade_won = False
    trades = []
    equity_curve = []

    warmup = max(params.ema_period, params.entry_period_2) + 1

    for i in range(warmup, len(df)):
        row = df.iloc[i]
        close = row["close"]
        time = row["time"]

        if position is None:
            direction, _system = entry_signal(
                close, row["upper1_prev"], row["lower1_prev"],
                row["upper2_prev"], row["lower2_prev"],
                row["ema"], row["ema_slope"], row["adx"],
                last_trade_won, params,
            )
            if direction != 0:
                lots = unit_size(
                    equity, row["atr"], params.risk_per_unit,
                    params.initial_stop_n, contract_size,
                )
                position = Position(
                    direction=direction,
                    entry_n=row["atr"],
                    entry_time=time,
                    lots=[lots],
                    entry_prices=[close],
                    stop_price=close - direction * params.initial_stop_n * row["atr"],
                    extreme_price=close,
                )
        else:
            if position.direction == 1:
                position.extreme_price = max(position.extreme_price, row["high"])
            else:
                position.extreme_price = min(position.extreme_price, row["low"])

            chand_stop = chandelier_stop(
                position.extreme_price, row["atr"], params.chandelier_n, position.direction
            )
            exit_channel_prev = (
                row["lower_exit_prev"] if position.direction == 1 else row["upper_exit_prev"]
            )

            should_exit, reason = exit_signal(
                close, position.direction, chand_stop, exit_channel_prev, position.stop_price
            )

            if should_exit:
                total_lots = sum(position.lots)
                avg_entry = (
                    sum(p * l for p, l in zip(position.entry_prices, position.lots)) / total_lots
                )
                gross_pl = (close - avg_entry) * position.direction * contract_size * total_lots
                spread_cost = spread_price * contract_size * total_lots

                holding_days = (time - position.entry_time).days
                # ponytail: swap approximated over the whole position's
                # holding period rather than per-unit; upgrade to per-unit
                # if swap accuracy on heavily-pyramided trades matters later.
                swap_rate = swap_long if position.direction == 1 else swap_short
                swap_cost = swap_rate * total_lots * holding_days

                pl = gross_pl - spread_cost + swap_cost
                equity += pl
                last_trade_won = pl > 0

                trades.append(
                    {
                        "entry_time": position.entry_time,
                        "exit_time": time,
                        "direction": position.direction,
                        "units": len(position.lots),
                        "avg_entry": avg_entry,
                        "exit_price": close,
                        "pl": pl,
                        "reason": reason,
                    }
                )
                position = None
            elif len(position.lots) < params.max_units:
                next_add_price = pyramid_add_price(
                    position.entry_prices[0], position.entry_n,
                    params.add_step_n, len(position.lots), position.direction,
                )
                triggered = (
                    close >= next_add_price
                    if position.direction == 1
                    else close <= next_add_price
                )
                if triggered:
                    add_lots = unit_size(
                        equity, position.entry_n, params.risk_per_unit,
                        params.initial_stop_n, contract_size,
                    )
                    position.lots.append(add_lots)
                    position.entry_prices.append(close)
                    position.stop_price += (
                        position.direction * params.add_step_n * position.entry_n
                    )

        equity_curve.append({"time": time, "equity": equity})

    trades_df = pd.DataFrame(
        trades,
        columns=[
            "entry_time", "exit_time", "direction", "units",
            "avg_entry", "exit_price", "pl", "reason",
        ],
    )
    equity_df = pd.DataFrame(equity_curve, columns=["time", "equity"])
    return trades_df, equity_df
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python test_backtest.py`
Expected: `Backtest smoke test passed.`

- [ ] **Step 5: Commit**

```bash
git add backtest.py test_backtest.py
git commit -m "Add backtest event loop with cost model"
```

---

### Task 7: Reporting — trade log, equity curve, and stats

**Files:**
- Modify: `backtest.py`

**Interfaces:**
- Produces:
  - `compute_stats(trades_df) -> dict` with keys `trades, win_rate, profit_factor, max_drawdown`.
  - `plot_equity_curve(equity_df, path)` — saves a PNG.
  - `if __name__ == "__main__":` block that runs the full pipeline against `data/xauusd_h4.csv` and writes `output/trade_log.csv`, `output/equity_curve.png`, and prints in-sample/out-of-sample/overall stats.
- Consumes: `run_backtest` (Task 6), `data/xauusd_h4.csv` (Task 1).

- [ ] **Step 1: Write the failing test**

Add to `test_backtest.py` (above `__main__`):

```python
from backtest import compute_stats


def test_compute_stats_on_known_trades():
    trades_df = pd.DataFrame(
        {
            "pl": [100.0, -50.0, 200.0, -100.0],
        }
    )
    stats = compute_stats(trades_df)
    assert stats["trades"] == 4
    assert abs(stats["win_rate"] - 0.5) < 1e-9
    assert abs(stats["profit_factor"] - (300.0 / 150.0)) < 1e-9
    assert stats["max_drawdown"] <= 0


def test_compute_stats_on_empty_trades():
    stats = compute_stats(pd.DataFrame(columns=["pl"]))
    assert stats["trades"] == 0
    assert stats["win_rate"] is None
```

Update `__main__` to call both new tests.

- [ ] **Step 2: Run test to verify it fails**

Run: `python test_backtest.py`
Expected: `ImportError: cannot import name 'compute_stats' from 'backtest'`

- [ ] **Step 3: Add reporting code to `backtest.py`**

Add near the top of `backtest.py` (with the other imports):

```python
import os
import matplotlib.pyplot as plt
```

Append to `backtest.py`:

```python
def compute_stats(trades_df):
    if trades_df.empty:
        return {"trades": 0, "win_rate": None, "profit_factor": None, "max_drawdown": None}

    wins = trades_df[trades_df["pl"] > 0]["pl"]
    losses = trades_df[trades_df["pl"] <= 0]["pl"]

    win_rate = len(wins) / len(trades_df)
    profit_factor = wins.sum() / abs(losses.sum()) if losses.sum() != 0 else float("inf")

    cum = trades_df["pl"].cumsum()
    running_max = cum.cummax()
    drawdown = cum - running_max
    max_drawdown = drawdown.min()

    return {
        "trades": len(trades_df),
        "win_rate": win_rate,
        "profit_factor": profit_factor,
        "max_drawdown": max_drawdown,
    }


def plot_equity_curve(equity_df, path):
    plt.figure(figsize=(10, 5))
    plt.plot(equity_df["time"], equity_df["equity"])
    plt.xlabel("Time")
    plt.ylabel("Equity ($)")
    plt.title("Donchian TrendRider — Equity Curve (XAUUSD H4)")
    plt.tight_layout()
    plt.savefig(path)
    plt.close()


if __name__ == "__main__":
    df = pd.read_csv("data/xauusd_h4.csv", parse_dates=["time"])
    trades_df, equity_df = run_backtest(df)

    os.makedirs("output", exist_ok=True)
    trades_df.to_csv("output/trade_log.csv", index=False)
    plot_equity_curve(equity_df, "output/equity_curve.png")

    cutoff_idx = int(len(df) * 0.7)
    cutoff_time = df.iloc[cutoff_idx]["time"]

    in_sample = trades_df[trades_df["exit_time"] <= cutoff_time]
    out_of_sample = trades_df[trades_df["exit_time"] > cutoff_time]

    print("In-sample:", compute_stats(in_sample))
    print("Out-of-sample:", compute_stats(out_of_sample))
    print("Overall:", compute_stats(trades_df))
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python test_backtest.py`
Expected: `Backtest smoke test passed.` (both new stats assertions run as part of the same script — no `AssertionError`.)

- [ ] **Step 5: Commit**

```bash
git add backtest.py test_backtest.py
git commit -m "Add trade log, equity curve, and stats reporting"
```

---

### Task 8: Run end-to-end on real MT5 data

**Files:** none created — this task runs the pipeline built in Tasks 1–7 against real data and sanity-checks the result.

- [ ] **Step 1: Confirm the data file exists (re-run Task 1 if stale)**

Run: `python fetch_data.py`
Expected: refreshed `data/xauusd_h4.csv` with a `time` range ending near today.

- [ ] **Step 2: Run the full backtest**

Run: `python backtest.py`
Expected: prints three dicts (`In-sample:`, `Out-of-sample:`, `Overall:`) each with `trades`, `win_rate`, `profit_factor`, `max_drawdown`; `output/trade_log.csv` and `output/equity_curve.png` are created.

- [ ] **Step 3: Spot-check the trade log by hand**

Run: `python -c "import pandas as pd; df = pd.read_csv('output/trade_log.csv'); print(df.head(10)); print(df.tail(10))"`

Manually verify at least 2 trades against the raw price data in `data/xauusd_h4.csv`: pick a trade's `entry_time`/`avg_entry`, find that bar in the CSV, and confirm the price is plausible (the strategy's own spec flags pyramiding math as the most error-prone part — this step exists specifically to catch stop-ratcheting or sizing bugs that the smoke test wouldn't).

- [ ] **Step 4: Review the equity curve visually**

Open `output/equity_curve.png` and check it looks like a real equity curve (no impossible spikes, no equity going to zero or negative — if it does, that's a bug, not a strategy result).

- [ ] **Step 5: Commit the output for reference**

```bash
git add output/trade_log.csv output/equity_curve.png
git commit -m "Add first end-to-end backtest run output"
```

- [ ] **Step 6: Report results back**

Summarize for the user: total trades, win rate, profit factor, and max drawdown for in-sample, out-of-sample, and overall — this is the "next step" deliverable the original strategy spec asked for, and the gate for whether Phase 2 (live/demo execution) is worth spec'ing at all.
