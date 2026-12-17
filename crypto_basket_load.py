"""Daily history of every eligible Binance USDT coin, including DELISTED ones (status BREAK),
for the crypto basket test (2026-10-23). Public market data only, no key.
Saves data/crypto_d1/<SYMBOL>.npy: time, open, high, low, close, qvol (USDT volume).
Polite: ~8 requests/s (far below Binance limits); stops on HTTP 418/429 instead of pushing.
Excluded BEFORE looking at prices: stablecoins / fiat, wrapped BTC/ETH copies, leveraged
tokens (XXXUP / XXXDOWN / XXXBULL / XXXBEAR when XXX is itself a listed coin)."""
import os
import sys
import time
from datetime import datetime, timezone

import numpy as np
import requests

UTC = timezone.utc
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "data", "crypto_d1")
B = "https://api.binance.com"
START_MS = int(datetime(2017, 8, 1, tzinfo=UTC).timestamp() * 1000)
STABLE = {"USDC", "BUSD", "TUSD", "USDP", "PAX", "DAI", "FDUSD", "UST", "USTC", "SUSD", "PYUSD", "USD1", "USDS",
          "USDSB", "BFUSD", "XUSD", "RLUSD", "USDE", "EUR", "EURI", "AEUR", "GBP", "AUD", "TRY", "BRL", "RUB",
          "UAH", "NGN", "ZAR", "IDRT", "BIDR", "BVND", "BKRW", "USDT"}
WRAPPED = {"WBTC", "WBETH", "BETH"}
DT = np.dtype([("time", "i8"), ("open", "f8"), ("high", "f8"), ("low", "f8"), ("close", "f8"), ("qvol", "f8")])

os.makedirs(OUT, exist_ok=True)
info = requests.get(B + "/api/v3/exchangeInfo", timeout=60).json()["symbols"]
usdt = [s for s in info if s["quoteAsset"] == "USDT"]
bases = {s["baseAsset"] for s in usdt}
keep = []
for s in usdt:
    b = s["baseAsset"]
    lev = any(b.endswith(x) and b[:-len(x)] in bases for x in ("UP", "DOWN", "BULL", "BEAR"))
    if b in STABLE or b in WRAPPED or lev:
        continue
    keep.append(s["symbol"])
print(f"{len(usdt)} USDT pairs, {len(keep)} eligible after exclusions", flush=True)
s = requests.Session()
saved = skipped = 0
for n, sym in enumerate(sorted(keep), 1):
    path = os.path.join(OUT, sym + ".npy")
    if os.path.exists(path):
        saved += 1
        continue
    rows, t = [], START_MS
    while True:
        r = s.get(B + "/api/v3/klines", params={"symbol": sym, "interval": "1d", "startTime": t, "limit": 1000}, timeout=30)
        if r.status_code in (418, 429):
            print(f"STOP: Binance asked to slow down (HTTP {r.status_code}) at {sym} - rerun later, saved files are kept")
            sys.exit(1)
        if r.status_code != 200:
            break
        k = r.json()
        rows += k
        time.sleep(0.12)
        if len(k) < 1000:
            break
        t = int(k[-1][0]) + 86_400_000
    now_ms = int(time.time() * 1000)
    rows = [k for k in rows if int(k[6]) < now_ms]
    if len(rows) < 30:
        skipped += 1
        continue
    a = np.zeros(len(rows), dtype=DT)
    for i, k in enumerate(rows):
        a[i] = (int(k[0]) // 1000, float(k[1]), float(k[2]), float(k[3]), float(k[4]), float(k[7]))
    np.save(path, a)
    saved += 1
    if n % 100 == 0:
        print(f"  {n}/{len(keep)} done", flush=True)
print(f"saved {saved} coins, skipped {skipped} (under 30 days of data)")
