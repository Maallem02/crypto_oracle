"""Exness M1 history for intraday_momentum_study.py (2026-10-29). Read-only, DEMO terminal only.
Saves data/intraday_mom/<SYMBOL>.npy: time (UTC), open, high, low, close, tick_volume, spread (price units).
Gold has M1 from 2018; the US index CFDs only from 21/09/2025 (Exness changed them then)."""
import os
import time
from datetime import datetime, timedelta, timezone

import MetaTrader5 as mt5
import numpy as np

UTC = timezone.utc
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "data", "intraday_mom")
SYMS = {"XAUUSDm": datetime(2017, 1, 1, tzinfo=UTC), "US500m": datetime(2025, 9, 1, tzinfo=UTC),
        "USTECm": datetime(2025, 9, 1, tzinfo=UTC), "US30m": datetime(2025, 9, 1, tzinfo=UTC)}
DT = np.dtype([("time", "i8"), ("open", "f8"), ("high", "f8"), ("low", "f8"), ("close", "f8"),
               ("tick_volume", "f8"), ("spread", "f8")])

os.makedirs(OUT, exist_ok=True)
assert mt5.initialize(path=r"C:\Program Files\MetaTrader 5\terminal64.exe", timeout=60000), mt5.last_error()
assert mt5.account_info().trade_mode == 0, "expected the demo terminal"
for sym, start in SYMS.items():
    mt5.symbol_select(sym, True)
    tick = mt5.symbol_info_tick(sym)
    lag = time.time() - tick.time
    print(f"{sym}: last tick {datetime.fromtimestamp(tick.time, UTC):%Y-%m-%d %H:%M:%S} as UTC, "
          f"real UTC minus tick time = {lag / 3600:+.2f} h (0 = bar times are UTC)")
    pt = mt5.symbol_info(sym).point
    parts, t, end = [], start, datetime.now(UTC)
    while t < end:
        r = mt5.copy_rates_range(sym, mt5.TIMEFRAME_M1, t, min(t + timedelta(days=30), end))
        if r is not None and len(r):
            parts.append(r)
        t += timedelta(days=30)
        time.sleep(0.2)
    r = np.concatenate(parts)
    _, i = np.unique(r["time"], return_index=True)
    r = r[i]
    a = np.zeros(len(r), DT)
    for k in ("time", "open", "high", "low", "close", "tick_volume"):
        a[k] = r[k]
    a["spread"] = r["spread"] * pt
    np.save(os.path.join(OUT, sym + ".npy"), a)
    print(f"  {len(a):,} bars {datetime.fromtimestamp(int(a['time'][0]), UTC):%Y-%m-%d} -> "
          f"{datetime.fromtimestamp(int(a['time'][-1]), UTC):%Y-%m-%d %H:%M}, median spread {np.median(a['spread']):.3f}")
mt5.shutdown()
