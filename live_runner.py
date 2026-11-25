"""Donchian TrendRider — live execution engine (Phase 2).

Runs the SAME strategy primitives as the backtest (strategy.py) against the
live MT5 feed, one decision per closed H4 bar. Two modes:

  MODE = "dry"   -> logs every order it WOULD place, sends nothing (default)
  MODE = "trade" -> actually sends orders via the broker

Safety rails:
  - magic number: only ever touches this bot's own positions
  - CONFIRM_REAL_MONEY guard: refuses to send orders on a REAL account
    unless explicitly set True (demo accounts trade freely)
  - daily loss kill-switch: halts if equity drops DAILY_LOSS_CAP from the
    day's starting equity
  - broker SL mirrors the operative stop each bar, so a crash can't strand a
    position without a stop

State (units, stops, extreme, last-trade outcome) persists to state.json so a
restart resyncs instead of double-entering.
"""
import json
import os
import time as _time
from datetime import datetime, timezone

import MetaTrader5 as mt5

from strategy import (
    Params,
    prepare_features,
    entry_signal,
    unit_size,
    pyramid_add_price,
    chandelier_stop,
    exit_signal,
)
from mt5_broker import Broker

# ---- config -----------------------------------------------------------------
MODE = "dry"                 # "dry" | "trade"
CONFIRM_REAL_MONEY = False   # must be True to send orders on a REAL account
SYMBOL = "XAUUSD.p"
MAGIC = 770077
TIMEFRAME = mt5.TIMEFRAME_H4
CONTRACT_SIZE = 100.0
SPREAD_PRICE = 0.42          # current live spread (~42 pts); dry-run cost est.
DAILY_LOSS_CAP = 0.06        # halt if down 6% on the day
POLL_SECONDS = 30
BARS_TO_FETCH = 400          # EMA200 warmup + margin
STATE_PATH = "state.json"


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


def load_state():
    if os.path.exists(STATE_PATH):
        with open(STATE_PATH) as f:
            return json.load(f)
    return {"in_position": False, "last_trade_won": False, "last_bar_time": None,
            "day": None, "day_start_equity": None, "halted": False}


def save_state(state):
    with open(STATE_PATH, "w") as f:
        json.dump(state, f, indent=2, default=str)


def plan_action(row, state, params, equity, contract_size):
    """Pure: given the latest closed bar + current state, return one action.

    Mirrors backtest.py's per-bar orchestration using the shared strategy
    primitives, so live decisions match the tested backtest exactly.
    Action types: enter | exit | add | hold | none.
    """
    if not state["in_position"]:
        direction, system = entry_signal(
            row["close"], row["upper1_prev"], row["lower1_prev"],
            row["upper2_prev"], row["lower2_prev"],
            row["ema"], row["ema_slope"], row["adx"],
            state["last_trade_won"], params,
        )
        if direction == 0:
            return {"type": "none"}
        lots = unit_size(equity, row["atr"], params.risk_per_unit,
                         params.initial_stop_n, contract_size)
        sl = row["close"] - direction * params.initial_stop_n * row["atr"]
        return {"type": "enter", "direction": direction, "system": system,
                "lots": lots, "sl": sl, "n": row["atr"], "price": row["close"]}

    d = state["direction"]
    # update extreme with this closed bar
    extreme = (max(state["extreme_price"], row["high"]) if d == 1
               else min(state["extreme_price"], row["low"]))
    chand = chandelier_stop(extreme, row["atr"], params.chandelier_n, d)
    operative_stop = max(state["stop_price"], chand) if d == 1 else min(state["stop_price"], chand)
    exit_channel_prev = row["lower_exit_prev"] if d == 1 else row["upper_exit_prev"]

    should_exit, reason, fill = exit_signal(
        row["high"], row["low"], row["close"], d,
        chand, exit_channel_prev, state["stop_price"],
    )
    if should_exit:
        return {"type": "exit", "reason": reason, "fill": fill, "extreme": extreme}

    add = None
    if state["units"] < params.max_units:
        next_add = pyramid_add_price(state["entry_prices"][0], state["entry_n"],
                                     params.add_step_n, state["units"], d)
        triggered = row["close"] >= next_add if d == 1 else row["close"] <= next_add
        if triggered:
            add_lots = unit_size(equity, state["entry_n"], params.risk_per_unit,
                                 params.initial_stop_n, contract_size)
            new_stop = state["stop_price"] + d * params.add_step_n * state["entry_n"]
            add = {"lots": add_lots, "price": row["close"], "new_stop": new_stop}

    return {"type": "hold", "operative_stop": operative_stop, "extreme": extreme, "add": add}


class LiveEngine:
    def __init__(self, broker, params=None, mode=MODE):
        self.broker = broker
        self.params = params or Params()
        self.mode = mode

    def _guard_real_money(self):
        if self.mode != "trade":
            return True
        if not self.broker.is_demo() and not CONFIRM_REAL_MONEY:
            print("[GUARD] REAL account + CONFIRM_REAL_MONEY=False -> refusing to send orders.")
            return False
        return True

    def _log(self, msg):
        print(f"[{_now_iso()}] {msg}")

    def step(self, state, equity):
        """Process at most one new closed bar. Returns (state, acted: bool)."""
        df = self.broker.closed_bars(TIMEFRAME, BARS_TO_FETCH)
        df = prepare_features(df, self.params)
        row = df.iloc[-1]
        bar_time = str(row["time"])

        if state["last_bar_time"] == bar_time:
            return state, False  # no new closed bar yet

        # daily kill-switch bookkeeping
        today = bar_time[:10]
        if state.get("day") != today:
            state["day"] = today
            state["day_start_equity"] = equity
            state["halted"] = False
        if state["day_start_equity"] and equity <= state["day_start_equity"] * (1 - DAILY_LOSS_CAP):
            if not state["halted"]:
                self._log(f"KILL-SWITCH: equity {equity:.2f} <= "
                          f"{state['day_start_equity'] * (1 - DAILY_LOSS_CAP):.2f}. Halting for the day.")
            state["halted"] = True
            state["last_bar_time"] = bar_time
            save_state(state)
            return state, False

        # LIVE reconcile: broker flat but we think we're in -> SL/manual closed it
        if self.mode == "trade" and state["in_position"] and not self.broker.positions():
            realized = sum(self.broker.realized_pl(pid) for pid in state.get("position_ids", []))
            self._log(f"RECONCILE: position gone from broker, realized P/L {realized:.2f}")
            state = self._close_out(state, realized)

        action = plan_action(row, state, self.params, equity, CONTRACT_SIZE)
        self._execute(action, state, row)

        state["last_bar_time"] = bar_time
        save_state(state)
        return state, True

    def _execute(self, action, state, row):
        t = action["type"]
        if t == "none":
            self._log(f"bar {row['time']} close {row['close']:.2f} -> no signal (flat)")
        elif t == "enter":
            self._enter(action, state, row)
        elif t == "hold":
            self._hold(action, state)
        elif t == "exit":
            self._exit(action, state, row)

    def _enter(self, a, state, row):
        lots = self.broker.round_lots(a["lots"])
        side = "BUY" if a["direction"] == 1 else "SELL"
        self._log(f"SIGNAL System{a['system']} {side} @ {a['price']:.2f} | "
                  f"raw {a['lots']:.4f} -> {lots} lots | SL {a['sl']:.2f} | N={a['n']:.2f}")
        if self.mode == "trade" and self._guard_real_money():
            res = self.broker.market_order(a["direction"], lots, a["sl"], f"DTR-S{a['system']}")
            if res is None or res.retcode != mt5.TRADE_RETCODE_DONE:
                self._log(f"  ORDER FAILED: {getattr(res, 'retcode', '?')} {getattr(res, 'comment', mt5.last_error())}")
                return
            self._log(f"  FILLED ticket {res.order} @ {res.price}")
            state.setdefault("position_ids", [])
            if res.order not in state["position_ids"]:
                state["position_ids"].append(res.order)
        else:
            self._log("  (dry-run: no order sent)")
        state.update({
            "in_position": True, "direction": a["direction"], "entry_n": a["n"],
            "units": 1, "lots": [lots], "entry_prices": [a["price"]],
            "stop_price": a["sl"], "extreme_price": a["price"],
            "entry_time": str(row["time"]),
        })
        state.setdefault("position_ids", [])

    def _hold(self, a, state):
        state["extreme_price"] = a["extreme"]
        # trail broker SL to operative stop (ratchets favorably only)
        op = a["operative_stop"]
        d = state["direction"]
        improves = op > state["stop_price"] if d == 1 else op < state["stop_price"]
        if improves:
            self._log(f"  trail stop -> {op:.2f}")
            if self.mode == "trade":
                for p in self.broker.positions():
                    self.broker.modify_sl(p, op)
            state["stop_price_operative"] = op
        if a["add"]:
            self._add(a["add"], state)

    def _add(self, add, state):
        if state["units"] >= self.params.max_units:
            return
        lots = self.broker.round_lots(add["lots"])
        d = state["direction"]
        self._log(f"  PYRAMID add unit {state['units'] + 1} @ {add['price']:.2f} "
                  f"-> {lots} lots | ratchet hard stop {add['new_stop']:.2f}")
        if self.mode == "trade" and self._guard_real_money():
            res = self.broker.market_order(d, lots, add["new_stop"], "DTR-add")
            if res is None or res.retcode != mt5.TRADE_RETCODE_DONE:
                self._log(f"  ADD FAILED: {getattr(res, 'retcode', '?')} {getattr(res, 'comment', mt5.last_error())}")
                return
            state.setdefault("position_ids", [])
            if res.order not in state["position_ids"]:
                state["position_ids"].append(res.order)
            for p in self.broker.positions():
                self.broker.modify_sl(p, add["new_stop"])
        state["units"] += 1
        state["lots"].append(lots)
        state["entry_prices"].append(add["price"])
        state["stop_price"] = add["new_stop"]

    def _exit(self, a, state, row):
        self._log(f"  EXIT ({a['reason']}) @ {a['fill']:.2f}")
        if self.mode == "trade":
            for p in self.broker.positions():
                self.broker.close_position(p)
            realized = sum(self.broker.realized_pl(pid) for pid in state.get("position_ids", []))
            self._log(f"  realized P/L {realized:.2f}")
        else:
            realized = self._sim_pl(state, a["fill"])
            self._log(f"  (dry-run sim P/L {realized:.2f})")
        self._close_out(state, realized)

    def _sim_pl(self, state, fill):
        total = sum(state["lots"])
        avg = sum(p * l for p, l in zip(state["entry_prices"], state["lots"])) / total
        gross = (fill - avg) * state["direction"] * CONTRACT_SIZE * total
        spread_cost = SPREAD_PRICE * CONTRACT_SIZE * total
        return gross - spread_cost

    def _close_out(self, state, realized):
        state["in_position"] = False
        state["last_trade_won"] = (realized or 0) > 0
        state["position_ids"] = []
        for k in ("direction", "entry_n", "units", "lots", "entry_prices",
                  "stop_price", "extreme_price", "entry_time", "stop_price_operative"):
            state.pop(k, None)
        return state

    def run(self, once=False):
        acc = self.broker.account()
        kind = "DEMO" if self.broker.is_demo() else "REAL"
        self._log(f"START mode={self.mode} account={acc.login} ({kind}) "
                  f"equity={acc.equity:.2f} algo_allowed={self.broker.algo_allowed()}")
        if self.mode == "trade" and not self.broker.algo_allowed():
            self._log("Algo trading is OFF in the terminal — enable it before orders can send.")
        state = load_state()
        while True:
            acc = self.broker.account()
            try:
                state, _ = self.step(state, acc.equity)
            except Exception as e:  # keep the loop alive; a bad bar shouldn't kill it
                self._log(f"ERROR in step: {e!r}")
            if once:
                self._log("(--once: single step complete, exiting)")
                return
            _time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    import sys
    args = [a for a in sys.argv[1:] if a != "--once"]
    once = "--once" in sys.argv
    mode = args[0] if args else MODE
    broker = Broker(symbol=SYMBOL, magic=MAGIC).connect()
    LiveEngine(broker, mode=mode).run(once=once)
