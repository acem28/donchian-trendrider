"""Thin MT5 wrapper for the Donchian TrendRider live engine.

Isolates every MetaTrader5 call so the runner stays testable against a fake.
Only touches positions tagged with this bot's magic number — your manual
trades are never seen or modified.
"""
import MetaTrader5 as mt5
import pandas as pd


class Broker:
    def __init__(self, symbol="XAUUSD.p", magic=770077, deviation_points=50):
        self.symbol = symbol
        self.magic = magic
        self.deviation = deviation_points
        self.info = None

    # ---- lifecycle ----------------------------------------------------
    def connect(self):
        if not mt5.initialize():
            raise RuntimeError(f"mt5.initialize failed: {mt5.last_error()}")
        if not mt5.symbol_select(self.symbol, True):
            raise RuntimeError(f"symbol_select({self.symbol}) failed: {mt5.last_error()}")
        self.info = mt5.symbol_info(self.symbol)
        if self.info is None:
            raise RuntimeError(f"symbol_info({self.symbol}) is None: {mt5.last_error()}")
        return self

    def shutdown(self):
        mt5.shutdown()

    # ---- read -----------------------------------------------------------
    def account(self):
        return mt5.account_info()

    def is_demo(self):
        return mt5.account_info().trade_mode == 0

    def algo_allowed(self):
        return bool(mt5.terminal_info().trade_allowed)

    def closed_bars(self, timeframe, count):
        """Return the last `count` CLOSED H4 bars as a DataFrame.

        copy_rates_from_pos(...,0,...) includes the still-forming bar at the
        tail; we drop it so the strategy only ever sees completed bars.
        """
        rates = mt5.copy_rates_from_pos(self.symbol, timeframe, 0, count + 1)
        if rates is None or len(rates) == 0:
            raise RuntimeError(f"copy_rates failed: {mt5.last_error()}")
        df = pd.DataFrame(rates)
        df["time"] = pd.to_datetime(df["time"], unit="s")
        return df.iloc[:-1].reset_index(drop=True)  # drop forming bar

    def positions(self):
        pos = mt5.positions_get(symbol=self.symbol) or []
        return [p for p in pos if p.magic == self.magic]

    def realized_pl(self, position_id):
        """Realized profit (incl. swap/commission) for a closed position."""
        deals = mt5.history_deals_get(position=position_id) or []
        return sum(d.profit + d.swap + d.commission for d in deals)

    # ---- sizing ---------------------------------------------------------
    def round_lots(self, lots):
        step = self.info.volume_step
        snapped = round(lots / step) * step
        snapped = max(self.info.volume_min, min(self.info.volume_max, snapped))
        # derive decimal places from step to avoid float dust (0.01 -> 2 dp)
        dp = len(str(step).split(".")[-1]) if "." in str(step) else 0
        return round(snapped, dp)

    def _filling(self):
        flags = self.info.filling_mode
        if flags & 2:
            return mt5.ORDER_FILLING_IOC
        if flags & 1:
            return mt5.ORDER_FILLING_FOK
        return mt5.ORDER_FILLING_RETURN

    # ---- write ----------------------------------------------------------
    def market_order(self, side, lots, sl, comment=""):
        """side: 1 = buy, -1 = sell. Returns the order_send result."""
        tick = mt5.symbol_info_tick(self.symbol)
        price = tick.ask if side == 1 else tick.bid
        req = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": self.symbol,
            "volume": float(lots),
            "type": mt5.ORDER_TYPE_BUY if side == 1 else mt5.ORDER_TYPE_SELL,
            "price": price,
            "sl": float(sl),
            "deviation": self.deviation,
            "magic": self.magic,
            "comment": comment[:31],
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": self._filling(),
        }
        return mt5.order_send(req)

    def modify_sl(self, position, sl):
        req = {
            "action": mt5.TRADE_ACTION_SLTP,
            "symbol": self.symbol,
            "position": position.ticket,
            "sl": float(sl),
            "tp": float(position.tp),
        }
        return mt5.order_send(req)

    def close_position(self, position):
        tick = mt5.symbol_info_tick(self.symbol)
        is_buy = position.type == mt5.POSITION_TYPE_BUY
        req = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": self.symbol,
            "volume": position.volume,
            "type": mt5.ORDER_TYPE_SELL if is_buy else mt5.ORDER_TYPE_BUY,
            "position": position.ticket,
            "price": tick.bid if is_buy else tick.ask,
            "deviation": self.deviation,
            "magic": self.magic,
            "comment": "close",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": self._filling(),
        }
        return mt5.order_send(req)
