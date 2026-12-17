"""Public Binance futures data for funding_carry_study.py (2026-10-26). No key, a few hundred KB.
Saves data/funding/: <SYM>_funding.json (every funding event since listing),
<SYM>_perp_1d.json (perpetual daily candles), filters.json (minimum order sizes).
Polite: one request every 0.3 s; stops on HTTP 418/429 instead of pushing."""
import json
import os
import sys
import time

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "data", "funding")
B = "https://fapi.binance.com"
SYMS = ("BTCUSDT", "ETHUSDT")
os.makedirs(OUT, exist_ok=True)
s = requests.Session()


def get(path, **params):
    r = s.get(B + path, params=params, timeout=30)
    if r.status_code in (418, 429):
        print(f"STOP: Binance asked to slow down (HTTP {r.status_code})")
        sys.exit(1)
    r.raise_for_status()
    time.sleep(0.3)
    return r.json()


for sym in SYMS:
    ev, t = [], 1_500_000_000_000
    while True:
        k = get("/fapi/v1/fundingRate", symbol=sym, startTime=t, limit=1000)
        ev += k
        if len(k) < 1000:
            break
        t = int(k[-1]["fundingTime"]) + 1
    json.dump(ev, open(os.path.join(OUT, f"{sym}_funding.json"), "w"))
    kl, t = [], 1_500_000_000_000
    while True:
        k = get("/fapi/v1/klines", symbol=sym, interval="1d", startTime=t, limit=1500)
        kl += k
        if len(k) < 1500:
            break
        t = int(k[-1][0]) + 86_400_000
    json.dump(kl, open(os.path.join(OUT, f"{sym}_perp_1d.json"), "w"))
    print(f"{sym}: {len(ev)} funding events, {len(kl)} daily candles")
info = get("/fapi/v1/exchangeInfo")
filt = {}
for x in info["symbols"]:
    if x["symbol"] in SYMS:
        f = {g["filterType"]: g for g in x["filters"]}
        filt[x["symbol"]] = dict(minQty=float(f["LOT_SIZE"]["minQty"]), stepSize=float(f["LOT_SIZE"]["stepSize"]),
                                 minNotional=float(f.get("MIN_NOTIONAL", {}).get("notional", 0)))
json.dump(filt, open(os.path.join(OUT, "filters.json"), "w"), indent=1)
print("filters:", filt)
