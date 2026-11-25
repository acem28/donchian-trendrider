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
