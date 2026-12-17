"""Load OLDER daily history (before 10/2017) of the 7 USD majors for the second FX
mean-reversion test (2026-10-23). Read-only on the account (market data only).
MT5 builds daily candles from its 1-minute history, so each market costs disk:
  * one market at a time; stops before free disk would fall under FLOOR_GB;
  * waits until MT5 stops adding bars; checks the backend still answers;
  * saves data/fx_d1_old/<symbol>.npy (daily bars from 2008 to now, tiny)."""
import os
import shutil
import time
from datetime import datetime, timezone

import numpy as np
import requests

import MetaTrader5 as mt5

UTC = timezone.utc
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "data", "fx_d1_old")
FLOOR_GB = 5.0
START = datetime(2008, 1, 1, tzinfo=UTC)
SYMS = ["EURUSDm", "GBPUSDm", "AUDUSDm", "NZDUSDm", "USDCADm", "USDCHFm", "USDJPYm"]


def free_gb():
    return shutil.disk_usage("C:\\").free / 1e9


def backend_ok():
    try:
        return requests.get("http://127.0.0.1:8000/trading/scalping/status", timeout=20).status_code == 200
    except requests.RequestException:
        return False


os.makedirs(OUT, exist_ok=True)
mt5.initialize(timeout=10000)
now = datetime.now(UTC)
for sym in SYMS:
    before = free_gb()
    if before < FLOOR_GB + 0.5:
        print(f"STOP before {sym}: free {before:.2f} GB, floor {FLOOR_GB} GB", flush=True)
        break
    mt5.symbol_select(sym, True)
    n_prev, bars, t0 = -1, None, time.time()
    while time.time() - t0 < 180:
        bars = mt5.copy_rates_range(sym, mt5.TIMEFRAME_D1, START, now)
        n = 0 if bars is None else len(bars)
        if n > 0 and n == n_prev:
            break
        n_prev = n
        time.sleep(5)
    used = before - free_gb()
    if bars is None or not len(bars):
        print(f"{sym:8s} NO DATA ({mt5.last_error()}), disk used {used * 1000:.0f} MB", flush=True)
        continue
    np.save(os.path.join(OUT, sym + ".npy"), bars)
    print(f"{sym:8s} {len(bars):5d} daily bars from {datetime.fromtimestamp(int(bars['time'][0]), UTC):%d/%m/%Y}, "
          f"disk used {used * 1000:5.0f} MB, free {free_gb():.2f} GB", flush=True)
    if not backend_ok():
        print("STOP: the backend did not answer - leaving MT5 alone", flush=True)
        break
mt5.shutdown()
print(f"done: free disk {free_gb():.2f} GB, backend {'OK' if backend_ok() else 'NOT answering'}")
