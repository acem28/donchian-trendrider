"""One-shot probe of the live MT5 terminal for everything the execution
engine needs to size and place orders safely. Read-only: sends no orders."""
import MetaTrader5 as mt5

if not mt5.initialize():
    print("initialize() failed:", mt5.last_error())
    raise SystemExit(1)

SYMBOL = "XAUUSD.p"
mt5.symbol_select(SYMBOL, True)

acc = mt5.account_info()
term = mt5.terminal_info()
info = mt5.symbol_info(SYMBOL)
tick = mt5.symbol_info_tick(SYMBOL)

trade_mode = {0: "DEMO", 1: "CONTEST", 2: "REAL"}.get(acc.trade_mode, acc.trade_mode)

print("=== ACCOUNT ===")
print("login:", acc.login, "| server:", acc.server, "| trade_mode:", trade_mode)
print("balance:", acc.balance, "| equity:", acc.equity, "| currency:", acc.currency,
      "| leverage:", acc.leverage)

print("\n=== TERMINAL ===")
print("algo trading allowed (trade_allowed):", term.trade_allowed)
print("connected:", term.connected)

print("\n=== SYMBOL", SYMBOL, "===")
print("volume_min:", info.volume_min, "| volume_step:", info.volume_step,
      "| volume_max:", info.volume_max)
print("trade_contract_size:", info.trade_contract_size)
print("point:", info.point, "| digits:", info.digits)
print("trade_stops_level (min stop pts):", info.trade_stops_level,
      "| freeze_level:", info.trade_freeze_level)
print("filling_mode (flags):", info.filling_mode)
print("trade_mode (0 disabled/4 full):", info.trade_mode)
print("spread (points):", info.spread)
print("bid:", tick.bid, "| ask:", tick.ask)

mt5.shutdown()
