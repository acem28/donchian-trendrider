from strategy import Params, entry_signal, unit_size, pyramid_add_price, chandelier_stop, exit_signal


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


def test_chandelier_stop_short():
    # short: stop sits ABOVE the extreme low. extreme=2000, 3*2.0=6 -> 2006
    stop = chandelier_stop(extreme_price=2000, atr_n=2.0, chandelier_n=3.0, direction=-1)
    assert abs(stop - 2006.0) < 1e-9


def test_exit_signal_long_chandelier_fills_at_stop():
    # chand 2044 > hard 1990 -> operative stop 2044, reason chandelier. low pierces it.
    should_exit, reason, fill = exit_signal(
        high=2050, low=2043, close=2060, direction=1,
        chandelier_stop_price=2044.0, exit_channel_prev=2000.0, hard_stop_price=1990.0,
    )
    assert should_exit is True and reason == "chandelier" and abs(fill - 2044.0) < 1e-9


def test_exit_signal_long_hard_stop_wins_and_fills_at_stop():
    # hard 2000 > chand 1990 -> operative 2000, reason initial_stop. low pierces it.
    should_exit, reason, fill = exit_signal(
        high=2010, low=1999, close=2005, direction=1,
        chandelier_stop_price=1990.0, exit_channel_prev=1980.0, hard_stop_price=2000.0,
    )
    assert should_exit is True and reason == "initial_stop" and abs(fill - 2000.0) < 1e-9


def test_exit_signal_long_channel_exit_fills_at_close():
    # no stop pierced (low 1995 > both stops); close 1985 <= channel 2000 -> channel exit at close.
    should_exit, reason, fill = exit_signal(
        high=2005, low=1995, close=1985, direction=1,
        chandelier_stop_price=1980.0, exit_channel_prev=2000.0, hard_stop_price=1990.0,
    )
    assert should_exit is True and reason == "channel_exit" and abs(fill - 1985.0) < 1e-9


def test_exit_signal_long_no_exit():
    should_exit, reason, fill = exit_signal(
        high=2100, low=2050, close=2090, direction=1,
        chandelier_stop_price=2044.0, exit_channel_prev=2000.0, hard_stop_price=1990.0,
    )
    assert should_exit is False and reason is None and fill is None


def test_exit_signal_short_chandelier_fills_at_stop():
    # chand 2006 < hard 2020 -> operative 2006, reason chandelier. high pierces it.
    should_exit, reason, fill = exit_signal(
        high=2007, low=1990, close=1995, direction=-1,
        chandelier_stop_price=2006.0, exit_channel_prev=2050.0, hard_stop_price=2020.0,
    )
    assert should_exit is True and reason == "chandelier" and abs(fill - 2006.0) < 1e-9


def test_exit_signal_short_hard_stop_wins_and_fills_at_stop():
    # hard 2000 < chand 2010 -> operative 2000, reason initial_stop. high pierces it.
    should_exit, reason, fill = exit_signal(
        high=2001, low=1990, close=1995, direction=-1,
        chandelier_stop_price=2010.0, exit_channel_prev=2050.0, hard_stop_price=2000.0,
    )
    assert should_exit is True and reason == "initial_stop" and abs(fill - 2000.0) < 1e-9


def test_exit_signal_short_channel_exit_fills_at_close():
    # no stop pierced (high 2005 < both stops); close 2015 >= channel 2010 -> channel exit at close.
    should_exit, reason, fill = exit_signal(
        high=2005, low=1995, close=2015, direction=-1,
        chandelier_stop_price=2030.0, exit_channel_prev=2010.0, hard_stop_price=2020.0,
    )
    assert should_exit is True and reason == "channel_exit" and abs(fill - 2015.0) < 1e-9


def test_exit_signal_short_no_exit():
    should_exit, reason, fill = exit_signal(
        high=1990, low=1980, close=1985, direction=-1,
        chandelier_stop_price=2006.0, exit_channel_prev=2050.0, hard_stop_price=2020.0,
    )
    assert should_exit is False and reason is None and fill is None


if __name__ == "__main__":
    test_entry_signal_system1_long()
    test_entry_signal_loser_filter_blocks_system1()
    test_entry_signal_system2_failsafe_triggers()
    test_entry_signal_regime_gate_blocks_low_adx()
    test_entry_signal_short_side()
    test_unit_size_risks_correct_dollar_amount()
    test_pyramid_add_price_long()
    test_pyramid_add_price_short()
    test_chandelier_stop_long()
    test_chandelier_stop_short()
    test_exit_signal_long_chandelier_fills_at_stop()
    test_exit_signal_long_hard_stop_wins_and_fills_at_stop()
    test_exit_signal_long_channel_exit_fills_at_close()
    test_exit_signal_long_no_exit()
    test_exit_signal_short_chandelier_fills_at_stop()
    test_exit_signal_short_hard_stop_wins_and_fills_at_stop()
    test_exit_signal_short_channel_exit_fills_at_close()
    test_exit_signal_short_no_exit()
    print("All strategy entry tests passed.")
