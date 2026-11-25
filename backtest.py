from dataclasses import dataclass, field
import os

import pandas as pd
import matplotlib.pyplot as plt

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
            chand_stop = chandelier_stop(
                position.extreme_price, row["atr"], params.chandelier_n, position.direction
            )
            exit_channel_prev = (
                row["lower_exit_prev"] if position.direction == 1 else row["upper_exit_prev"]
            )

            should_exit, reason, fill_price = exit_signal(
                row["high"], row["low"], close, position.direction,
                chand_stop, exit_channel_prev, position.stop_price
            )

            if should_exit:
                total_lots = sum(position.lots)
                avg_entry = (
                    sum(p * l for p, l in zip(position.entry_prices, position.lots)) / total_lots
                )
                gross_pl = (fill_price - avg_entry) * position.direction * contract_size * total_lots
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
                        "exit_price": fill_price,
                        "pl": pl,
                        "reason": reason,
                    }
                )
                position = None
            else:
                if position.direction == 1:
                    position.extreme_price = max(position.extreme_price, row["high"])
                else:
                    position.extreme_price = min(position.extreme_price, row["low"])

                if len(position.lots) < params.max_units:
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
