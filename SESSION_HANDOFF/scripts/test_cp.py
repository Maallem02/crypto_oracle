"""VP co-pilot (features/vp_copilot/runner.py).
Part 1: settings. Part 2: answers / results / stats on a TEMP database with a fake MT5.
Part 3: profile maths = compute_profile (rows 24) on real sessions.
Part 4: REPLAY on data already on disk (gold Exness M1, BTC Binance M1, last ~12 months):
        the live code, bar by bar as the job sees it, must give EXACTLY the trades and R of
        the registered study code (user_vp_study.build_signals + simulate).
Part 5: READ-ONLY smoke test on the demo terminal (status + one scan into the temp database).
Nothing here places an order; the real cp_state.json and the backend database are not touched."""
import ast
import os
import sys
import tempfile
import time
from datetime import datetime, timezone
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

import numpy as np

BK = r"C:\Users\MSI\Desktop\loumi\crypt\crypto_oracle-backend"
sys.path.insert(0, BK)
os.chdir(BK)
from core.config import runtime

TMP = tempfile.mkdtemp()
runtime.db_path = os.path.join(TMP, "cp_test.db")
import features.vp_copilot.runner as R
import user_vp_rules as U
from features.volume_profile.profile import compute_profile
from features.volume_profile.strategy import atr_series

UTC = timezone.utc
fails = 0


def check(label, cond, extra=""):
    global fails
    fails += 0 if cond else 1
    print(f"  {'ok  ' if cond else 'FAIL'}  {label}{('   -> ' + extra) if extra else ''}")


R._persist = lambda: None
REAL_STATUS = R.cp_status

print("1. SETTINGS")
check("defaults: BTC + gold, 1% risk, $100 balance, alerts ON",
      R.DEFAULT_SETTINGS == {"symbols": ["BTC", "XAUUSD"], "risk_pct": 1.0, "balance_usd": 100.0})
R.cp_status = lambda: {"ok": True}
R.cp_state["settings"] = dict(R.DEFAULT_SETTINGS)
for patch, lab in (({"risk_pct": 3}, "risk 3%"), ({"risk_pct": "1"}, "risk as text"), ({"risk_pct": True}, "risk true"),
                   ({"balance_usd": 5}, "balance $5"), ({"symbols": ["ETH"]}, "ETH"), ({"risk_pct": float("nan")}, "NaN")):
    try:
        R.update_settings(patch)
        check(f"{lab} refused", False)
    except R.SettingsError as e:
        check(f"{lab} refused", True, str(e))
R.update_settings({"risk_pct": 0.5, "balance_usd": 250, "symbols": ["xauusd"]})
s = R.cp_state["settings"]
check("0.5% / $250 / gold only accepted", s == {"symbols": ["XAUUSD"], "risk_pct": 0.5, "balance_usd": 250.0}, str(s))
R.cp_state["settings"] = dict(R.DEFAULT_SETTINGS)

print("\n2. ANSWERS, RESULTS, STATS (temp database, fake MT5)")
R._ensure_ready()
now = int(time.time())
conn = R.get_db()
for i, (bar, mech) in enumerate(((now - 120, None), (now - 7200, 1.0), (now - 600, None))):
    conn.execute("INSERT INTO cp_alerts (created_at, symbol, side, bar_ts, expires_ts, fill, stop, target, risk_dist, "
                 "risk_usd, mech_r) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                 ("x", "BTC", "sell", bar, bar + R.ANSWER_S, 100.0, 101.0, 98.0, 1.0, 4.0, mech))
conn.commit()
conn.close()
R.ensure_mt5 = lambda: True
R.mt5 = NS(symbol_info_tick=lambda s: NS(bid=99.5, ask=99.6, time=now))
for bad, lab in (("buy", "decision 'buy'"), ("take", "unknown reason")):
    try:
        R.decide(1, bad, reasons=["vibes"] if bad == "take" else None)
        check(f"{lab} refused", False)
    except R.SettingsError as e:
        check(f"{lab} refused", True, str(e))
R.decide(1, "take", reasons=["level not clean"], note="  test  ")
try:
    R.decide(1, "skip")
    check("second answer refused", False)
except R.SettingsError as e:
    check("second answer refused", True, str(e))
try:
    R.decide(2, "skip")
    check("answer after 30 min refused", False)
except R.SettingsError as e:
    check("answer after 30 min refused and marked missed", "expired" in str(e), str(e))
R.decide(3, "skip")
try:
    R.set_result(3, 5.0)
    check("result on a skipped alert refused", False)
except R.SettingsError as e:
    check("result on a skipped alert refused", True, str(e))
R.set_result(1, -4.0)
conn = R.get_db()
rows = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM cp_alerts")}
conn.close()
check("take saved with reasons, note trimmed, price at decision",
      rows[1]["decision"] == "take" and rows[1]["reasons"] == '["level not clean"]' and rows[1]["note"] == "test"
      and rows[1]["decision_price"] == 99.5)
check("expired alert = missed", rows[2]["decision"] == "missed")
check("result -$4 on $4 risk = -1R", rows[1]["result_usd"] == -4.0 and rows[1]["result_r"] == -1.0)
st = R._stats()
check("stats: 3 alerts, 2 answered, take 1 / skip 1 / missed 1 (mech +1R)",
      st["total"] == 3 and st["answered"] == 2 and st["take"]["n"] == 1 and st["skip"]["n"] == 1
      and st["missed"]["avg_r"] == 1.0 and st["real"]["sum_usd"] == -4.0, str(st))
check("lot: $100 x 1% on $3.20/lot, step 0.01, min 0.01 -> 0.31", R.suggest_lot(100, 1, 3.2, 0.01, 0.01, 100) == 0.31)
check("lot: min lot too big -> None (shown, never forced)", R.suggest_lot(100, 1, 500, 0.01, 0.01, 100) is None)

print("\n3. PROFILE MATHS = compute_profile(rows=24) on real gold sessions")
g = np.load(os.path.join(BK, "data", "intraday_mom", "XAUUSDm.npy"))
g = g[g["time"] >= g["time"][-1] - 400 * 86400]
sk = R.session_keys(g["time"], True)
mism = 0
keys = np.unique(sk)[-60:]
for k in keys:
    b = g[sk == k]
    if len(b) < 60:
        continue
    a = R.profile(b["low"], b["high"], b["tick_volume"])
    c = compute_profile(b, rows=24)
    mism += not (abs(a["poc"] - c.poc) < 1e-6 and abs(a["vah"] - c.vah) < 1e-6 and abs(a["val"] - c.val) < 1e-6)
check(f"{len(keys)} sessions, POC / VAH / VAL identical", mism == 0, f"{mism} mismatches")
ny = ZoneInfo("America/New_York")
t_ = int(datetime(2026, 7, 14, 20, 59, tzinfo=UTC).timestamp())   # 16:59 New York (summer)
check("gold session flips at 17:00 New York (summer and winter)",
      R.session_keys([t_], True)[0] != R.session_keys([t_ + 60], True)[0]
      and R.session_keys([t_ - 3600], True)[0] == R.session_keys([t_], True)[0]
      and R.session_keys([int(datetime(2026, 1, 14, 21, 59, tzinfo=UTC).timestamp())], True)[0]
      != R.session_keys([int(datetime(2026, 1, 14, 22, 0, tzinfo=UTC).timestamp())], True)[0])

print("\n4. REPLAY: live code bar by bar vs the registered study code (data on disk, no download)")
src = open(os.path.join(BK, "user_vp_study.py"), encoding="utf-8").read()
mod = ast.parse(src)
ns = {"np": np, "U": U, "atr_series": atr_series, "datetime": datetime, "UTC": UTC, "NY": ny, "HOLD": R.HOLD}
code = ast.Module([n for n in mod.body if isinstance(n, ast.FunctionDef)
                   and n.name in ("session_keys", "forbidden_gold", "build_signals", "simulate")], type_ignores=[])
exec(compile(code, "user_vp_study.py", "exec"), ns)


def replay(name, m1, metal):
    """m1 fields: time, open, high, low, close, tick_volume, spread (price)."""
    start = int(m1["time"][0]) + 10 * 86400
    ns["START"] = datetime.fromtimestamp(start, UTC)
    m1s = np.zeros(len(m1), dtype=[("time", "i8"), ("open", "f8"), ("high", "f8"), ("low", "f8"), ("close", "f8"),
                                   ("w", "f8"), ("spread", "f8")])
    for k in ("time", "open", "high", "low", "close", "spread"):
        m1s[k] = m1[k]
    m1s["w"] = m1["tick_volume"]
    t0 = time.time()
    study = ns["simulate"](m1s, ns["build_signals"](m1s, metal, 24, True))
    t1 = time.time()
    # live: the job at each M15 close sees the closed M15 bars, the last 6,000 closed M1 bars,
    # one setup at a time (released when its test exit is known), levels cached per session
    m15 = U.resample(m1s, 900)
    atr = atr_series(m15)
    T = m1["time"]
    cache, live, free_at = {}, [], 0
    for k in range(15, len(m15)):
        bar_t = int(m15["time"][k])
        tc = bar_t + 900
        if tc < start or (metal and R.forbidden_gold(tc)) or tc < free_at:
            continue
        key = int(R.session_keys([bar_t], metal)[0])
        if key not in cache:
            j = int(np.searchsorted(T, tc))
            cache[key] = R.previous_profile(m1[max(0, j - R.M1_BARS):j], metal, key)
        lv = cache[key]
        if lv is None:
            continue
        sig = R.detect(m15, k, float(atr[k]), lv)
        if sig is None:
            continue
        geo = R.geometry(sig["side"], sig["entry"], sig["stop"], lv["poc"], float(atr[k]), float(m15["spread"][k]))
        if geo is None:
            continue
        if tc + R.HOLD > T[-1]:
            continue                                       # the study drops setups without 24 h of data after them
        out = R.resolve(m1, tc, sig["side"], geo[0], sig["stop"], geo[2], geo[1])
        if out is None:
            continue
        live.append((tc, sig["side"], out[0], out[1]))
        free_at = out[2] + 60
    t2 = time.time()
    st = [(t["t"], t["side"], t["R"], t["why"]) for t in study]
    n = min(len(st), len(live))
    same = n > 0 and all(a[0] == b[0] and a[1] == b[1] and abs(a[2] - b[2]) < 1e-9 and a[3] == b[3]
                         for a, b in zip(st[:n], live[:n]))
    first_diff = next((i for i, (a, b) in enumerate(zip(st, live)) if a[:2] != b[:2] or abs(a[2] - b[2]) > 1e-9), None)
    check(f"{name}: {len(live)} live trades = {len(st)} study trades, same times / sides / R / exits "
          f"(study {t1 - t0:.0f}s, live {t2 - t1:.0f}s)",
          same and abs(len(st) - len(live)) == 0,
          "" if first_diff is None else f"first difference at #{first_diff}: study {st[first_diff]} live {live[first_diff]}")
    if live:
        r = np.array([x[2] for x in live])
        print(f"        info: avg {r.mean():+.3f}R over {len(r)} setups ({datetime.fromtimestamp(start, UTC):%d/%m/%Y} -> "
              f"{datetime.fromtimestamp(int(T[-1]), UTC):%d/%m/%Y})")
    # ATR from the last 300 M15 bars (what the job loads) vs the full history
    ks = np.arange(400, len(m15), 997)
    dev = max(abs(float(atr_series(m15[k - 299:k + 1])[-1]) - float(atr[k])) / float(atr[k]) for k in ks)
    check(f"{name}: ATR from 300 bars = full-history ATR (max relative gap {dev:.1e})", dev < 1e-6)


replay("GOLD", g, True)
from vp_long_history_study import load as binance_load
b = binance_load("BTCUSDT")
b = b[b["time"] >= b["time"][-1] - 400 * 86400]
bm = np.zeros(len(b), dtype=g.dtype)
for k in ("time", "open", "high", "low", "close"):
    bm[k] = b[k]
bm["tick_volume"], bm["spread"] = b["vol"], b["close"] * 0.000119
replay("BTC", bm, False)

print("\n5. READ-ONLY smoke test on the DEMO terminal (temp database, no order)")
import MetaTrader5 as mt5
assert mt5.initialize(path=r"C:\Program Files\MetaTrader 5\terminal64.exe", timeout=30000), mt5.last_error()
acct = mt5.account_info()
assert acct.trade_mode == 0, "expected the demo terminal"
R.mt5 = mt5
R.ensure_mt5 = lambda: True
R.cp_status = REAL_STATUS
R.cp_state.update(enabled=True, last_m15={}, last_check={})
R.cp_state["settings"] = dict(R.DEFAULT_SETTINGS)
R.cp_scan()
st = R.cp_status()
for sym, i in st["symbols"].items():
    print(f"        {i['label']}: price {i.get('price')}  VAL {i.get('val', 0):.2f}  POC {i.get('poc', 0):.2f}  "
          f"VAH {i.get('vah', 0):.2f}  ({i.get('where')})  last check: {(i.get('last_check') or {}).get('why')}")
check("status has levels for BTC and gold", all(i.get("vah") and i.get("val") and i["val"] < i["poc"] < i["vah"]
                                                for i in st["symbols"].values()))
check("scan judged the last M15 candle of both symbols", all(i.get("last_check") for i in st["symbols"].values()))
check("the co-pilot code cannot send orders (no order_send in it)",
      "order_send" not in open(R.__file__, encoding="utf-8").read())
mt5.shutdown()
print(f"\n{'ALL PASSED' if fails == 0 else f'{fails} FAILED'}")
