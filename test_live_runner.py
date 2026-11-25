"""Safety tests for the live engine — the money-critical paths:
lot sizing/rounding, signal->order translation, the real-money guard, and
proof that dry-run never sends an order. Run: python test_live_runner.py
"""
from types import SimpleNamespace

from strategy import Params, unit_size
from mt5_broker import Broker
import live_runner
from live_runner import plan_action, LiveEngine


def make_broker():
    b = Broker(symbol="XAUUSD.p", magic=770077)
    b.info = SimpleNamespace(volume_min=0.01, volume_step=0.01, volume_max=1000.0)
    return b


class FakeBroker:
    """In-memory broker. market_order EXPLODES if called — so any test that
    stays in dry-run proves no order was sent."""
    def __init__(self, demo=True):
        self._real = make_broker()
        self._demo = demo
        self.orders = []

    def round_lots(self, x):
        return self._real.round_lots(x)

    def is_demo(self):
        return self._demo

    def positions(self):
        return []

    def market_order(self, *a, **k):
        raise AssertionError("market_order called in dry-run!")

    def modify_sl(self, *a, **k):
        raise AssertionError("modify_sl called in dry-run!")

    def close_position(self, *a, **k):
        raise AssertionError("close_position called in dry-run!")


# ---- lot sizing / rounding (the catastrophe guard) --------------------------
def test_round_lots():
    b = make_broker()
    assert b.round_lots(0.0246) == 0.02, b.round_lots(0.0246)   # snaps down to step
    assert b.round_lots(0.004) == 0.01, b.round_lots(0.004)     # floors to volume_min
    assert b.round_lots(0.5) == 0.5
    assert b.round_lots(5000) == 1000.0                          # caps at volume_max
    print("ok round_lots")


def test_unit_size_realistic():
    # equity ~9848, N~20 on gold -> tiny fraction of a lot, never a runaway
    lots = unit_size(9848.0, 20.0, 0.01, 2.0, 100.0)
    assert abs(lots - 0.0246) < 1e-3, lots
    assert make_broker().round_lots(lots) == 0.02
    print("ok unit_size_realistic")


# ---- signal -> action translation -------------------------------------------
def flat_state():
    return {"in_position": False, "last_trade_won": False}


def long_state():
    return {"in_position": True, "direction": 1, "entry_n": 1.0, "units": 1,
            "lots": [0.5], "entry_prices": [100.0], "stop_price": 98.0,
            "extreme_price": 100.0}


def test_plan_enter_long():
    row = {"close": 100.0, "upper1_prev": 99.0, "lower1_prev": 90.0,
           "upper2_prev": 99.0, "lower2_prev": 90.0, "ema": 90.0,
           "ema_slope": 5.0, "adx": 25.0, "atr": 1.0}
    a = plan_action(row, flat_state(), Params(), 10000.0, 100.0)
    assert a["type"] == "enter" and a["direction"] == 1, a
    assert a["sl"] == 98.0, a["sl"]           # close - 2N
    assert abs(a["lots"] - 0.5) < 1e-9, a["lots"]
    print("ok plan_enter_long")


def test_plan_exit_on_stop():
    row = {"high": 99.0, "low": 97.0, "close": 98.0, "atr": 1.0,
           "lower_exit_prev": 95.0, "upper_exit_prev": 105.0}
    a = plan_action(row, long_state(), Params(), 10000.0, 100.0)
    assert a["type"] == "exit", a
    assert a["fill"] == 98.0, a["fill"]        # fills at the operative stop
    print("ok plan_exit_on_stop")


def test_plan_pyramid_add():
    row = {"high": 101.0, "low": 100.5, "close": 101.0, "atr": 1.0,
           "lower_exit_prev": 95.0, "upper_exit_prev": 105.0}
    a = plan_action(row, long_state(), Params(), 10000.0, 100.0)
    assert a["type"] == "hold" and a["add"] is not None, a
    assert a["add"]["new_stop"] == 98.5, a["add"]["new_stop"]  # +0.5N ratchet
    print("ok plan_pyramid_add")


# ---- safety: real-money guard + dry-run sends nothing -----------------------
def test_real_money_guard_blocks():
    eng = LiveEngine(FakeBroker(demo=False), mode="trade")
    assert live_runner.CONFIRM_REAL_MONEY is False
    assert eng._guard_real_money() is False   # REAL acct, not confirmed -> blocked
    print("ok real_money_guard_blocks")


def test_dry_run_enters_and_exits_without_orders():
    eng = LiveEngine(FakeBroker(demo=True), mode="dry")
    state = flat_state()
    enter = {"type": "enter", "direction": 1, "system": 1, "lots": 0.5,
             "sl": 98.0, "n": 1.0, "price": 100.0}
    eng._enter(enter, state, {"time": "2026-07-22T00:00:00"})
    assert state["in_position"] and state["units"] == 1 and state["lots"] == [0.5]

    ex = {"type": "exit", "reason": "initial_stop", "fill": 98.0}
    eng._exit(ex, state, {"time": "2026-07-22T04:00:00"})
    assert state["in_position"] is False
    # long entered 100, exit 98 -> loss -> last_trade_won False
    assert state["last_trade_won"] is False
    print("ok dry_run_enters_and_exits_without_orders")


if __name__ == "__main__":
    test_round_lots()
    test_unit_size_realistic()
    test_plan_enter_long()
    test_plan_exit_on_stop()
    test_plan_pyramid_add()
    test_real_money_guard_blocks()
    test_dry_run_enters_and_exits_without_orders()
    print("\nAll live-engine safety tests passed.")
