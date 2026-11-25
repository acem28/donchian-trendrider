import numpy as np
import pandas as pd

from backtest import run_backtest, compute_stats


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


if __name__ == "__main__":
    test_backtest_runs_on_synthetic_uptrend()
    test_compute_stats_on_known_trades()
    test_compute_stats_on_empty_trades()
    print("Backtest smoke test passed.")
