# Donchian TrendRider — Version Log

Running record of the strategy as it lives and evolves. Newest on top.

---

## v1.0 — 2026-07-21 — First live run (funded demo)

**Status:** Live in `trade` mode on a prop-firm funded account
(demo-type funded account). XAUUSD.p, H4.

**What it is:** Donchian TrendRider v2 — trend-following. Regime gate
(EMA200 + slope + ADX>20), dual Donchian breakout entries (20/55-bar),
ATR-based sizing at 1%/unit, pyramiding to 4 units, chandelier/channel/hard-stop
exits. Full rules in `docs/specs/`.

**Config (v1):**
- risk_per_unit = 1% (rounds to 0.02 lots/unit at current ATR ~$31; ~$124 real risk)
- max_units = 4 (full pyramid ~0.08 lots)
- daily kill-switch = 6% off day-start  (see Known issues)
- mode = trade, CONFIRM_REAL_MONEY = False (real-account guard armed)

**Backtest baseline (2022–2026, spread-only costs):**
- 109 trades, win rate 27.5%, profit factor 1.19
- avg winner ~3.1x avg loser
- max drawdown ~$3,556 (~35% on $10k)

**Verified before going live:**
- All safety tests pass (sizing/rounding, real-money guard, dry-run sends nothing)
- 0.01-lot sanity order placed + closed on the account (pipeline works end-to-end)
- Dry + trade `--once` runs correct against live feed

### Known issues / honest limitations (v1)
1. **Edge is thin & unproven** — PF 1.19 with only spread modeled; realistic
   slippage/gaps could erase it. One instrument, one ~4yr regime, <110 trades.
2. **Drawdown vs account limit** — backtest max DD ~35% vs the prop firm's **5% trailing**
   max / **3% daily** (off peak equity, resets 22:00 UTC). At 1% risk the natural
   drawdown is ~7x what the account tolerates -> breach risk is high.
3. **Kill-switch mismatch** — v1 halts at 6% off day-START; the prop firm kills at 3% off
   day-PEAK. v1's guard is looser AND wrong baseline. NOT prop-safe as-is.
4. **No total-DD guard** — nothing watches the 5% trailing max.
5. **News/gap exposure** — holds trend positions through NFP/CPI (gold gaps).

### Roadmap (prioritized for next versions)
- **v1.1 (prop-safety, highest priority):** kill-switch -> 2% off day-peak, 22:00 UTC
  reset; add total-DD guard flattening at ~4% off peak; cut risk to ~0.25%/unit so
  full pyramid ~1% total.
- **v1.2 (validate the edge):** add slippage + gap-through-stop to the backtest;
  re-check if PF 1.19 survives. Cheapest way to confirm or kill the strategy.
- **v1.3 (regime breadth):** longer history (free XAUUSD to ~2004) + test on other
  trend markets (NAS100, BTC) — a real edge shows on several, not just one.
- **v2 (if edge holds):** parameter robustness on out-of-sample only; consider
  news blackout; only then scale risk on the funded account.

**Guiding principle:** prove a real edge on demo/backtest before risking the
funded account's status. Losing a funded account to an unproven strategy = paying
twice.
