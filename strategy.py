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


def unit_size(equity, atr_n, risk_per_unit, initial_stop_n, contract_size):
    dollar_risk = equity * risk_per_unit
    stop_distance_price = initial_stop_n * atr_n
    dollar_per_lot_at_stop = stop_distance_price * contract_size
    return dollar_risk / dollar_per_lot_at_stop


def pyramid_add_price(entry_price, atr_n, add_step_n, units_held, direction):
    return entry_price + direction * add_step_n * atr_n * units_held


def chandelier_stop(extreme_price, atr_n, chandelier_n, direction):
    return extreme_price - direction * chandelier_n * atr_n


def exit_signal(high, low, close, direction, chandelier_stop_price, exit_channel_prev, hard_stop_price):
    """Decide whether an open position exits this bar, and at what price.

    Hard stop and chandelier are STOP ORDERS: they trigger intrabar when the
    bar's low (long) / high (short) pierces the operative stop, and fill AT the
    stop level. The operative protective stop is whichever of the hard stop and
    chandelier is tighter — for a long, the higher of the two ("hard stop active
    until the trailing stop overtakes it"); for a short, the lower. The 10-bar
    channel exit is a genuine close-based signal and fills at the close.

    Returns (should_exit: bool, reason: str|None, fill_price: float|None).

    ponytail: gap-through-stop not modelled — a bar that opens beyond the stop
    still fills at the stop level, not the (worse) open. Upgrade to fill at
    min(stop, open)/max(stop, open) if gap realism matters. Matches the design
    doc's documented "no gap-through-stop modeling" simplification.
    """
    if direction == 1:
        stop = max(hard_stop_price, chandelier_stop_price)
        if low <= stop:
            reason = "chandelier" if chandelier_stop_price >= hard_stop_price else "initial_stop"
            return True, reason, stop
        if close <= exit_channel_prev:
            return True, "channel_exit", close
    else:
        stop = min(hard_stop_price, chandelier_stop_price)
        if high >= stop:
            reason = "chandelier" if chandelier_stop_price <= hard_stop_price else "initial_stop"
            return True, reason, stop
        if close >= exit_channel_prev:
            return True, "channel_exit", close
    return False, None, None
