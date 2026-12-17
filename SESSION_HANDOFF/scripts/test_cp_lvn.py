"""Co-pilot HVN / LVN (14/12): the live code must reproduce the registered test (vp_lvn_study.py, rule F).
Read-only. Temp database, fake MT5 for the alert path; the real MT5 terminal is only READ (demo asserted).
1. nodes.py = study maths, every gold day
2. live replay of rule F on the gold data the test used (Exness M1) = the test's trades, same R
3. MT5 M15 bars = the test's M15 built from M1 (gold + BTC, last 30 days), BTC live code = study code on Exness data
4. co-pilot plumbing: per-family one-at-a-time, one per LVN/side/day, alert row, Telegram texts, stats"""
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from types import SimpleNamespace as NS

import numpy as np

BK = r"C:\Users\MSI\Desktop\loumi\crypt\crypto_oracle-backend"
sys.path.insert(0, BK)
os.chdir(BK)
from core.config import runtime

TMP = tempfile.mkdtemp()
runtime.db_path = os.path.join(TMP, "cp_lvn_test.db")
import vp_lvn_study as S
import features.vp_copilot.nodes as nd
import features.vp_copilot.runner as R

R._persist = lambda: None
UTC = timezone.utc
fails = 0


def check(label, cond, extra=""):
    global fails
    fails += 0 if cond else 1
    print(f"  {'ok  ' if cond else 'FAIL'}  {label}{('   -> ' + extra) if extra else ''}", flush=True)


def as_live(m):
    """Study array -> the live M1 layout (tick_volume, spread in price)."""
    out = np.zeros(len(m), dtype=[("time", "i8"), ("open", "f8"), ("high", "f8"), ("low", "f8"), ("close", "f8"),
                                  ("tick_volume", "f8"), ("spread", "f8")])
    for k in ("time", "open", "high", "low", "close", "spread"):
        out[k] = m[k]
    out["tick_volume"] = m["vol"]
    return out


# ── 1 ────────────────────────────────────────────────────────────────────────
def win(LL, day):
    """What the live code reads: FETCH_DAYS calendar days from midnight UTC up to (and into) `day`."""
    a, b = np.searchsorted(LL["time"], [(day - nd.FETCH_DAYS) * 86400, (day + 1) * 86400])
    return LL[a:b]


print("1. nodes.py = study maths")
G = np.load(S.GOLD_CACHE)
L = as_live(G)
study = S.day_levels(G, 5)
live = {}
mism = 0
for day, lv, nh in study:
    x = nd.levels_for_day(win(L, day), day)
    live[day] = x
    if x is None or len(x["lvn"]) != len(lv) or len(x["hvn"]) != nh or \
            any(abs(a - b) > 1e-9 for p, q in zip(x["lvn"], lv) for a, b in zip(p, q)):
        mism += 1
check(f"gold: HVN/LVN of all {len(study)} study days equal (from the {nd.FETCH_DAYS} days the live code reads)",
      mism == 0, f"{mism} days differ")
check("a day without 15 earlier data days gets no levels", nd.levels_for_day(L, int(G["time"][0]) // 86400 + 3) is None)
d_last = study[-1][0]
check("today's bars are never used for today's levels",
      nd.levels_for_day(win(L, d_last), d_last) == nd.levels_for_day(win(L, d_last - 1)[:], d_last)
      or nd.levels_for_day(win(L, d_last), d_last) == nd.levels_for_day(
          win(L, d_last)[win(L, d_last)["time"] // 86400 < d_last], d_last))

# ── 2 ────────────────────────────────────────────────────────────────────────
print("\n2. live replay of rule F on the test's gold data")
B = S.m15(G)
ref = [x for x in S.trade(G, "XAU", S.signals(G, B, study, "F"), 1.0)]
end_t = int(G["time"][-1]) - 2 * 86400
ref = [(t, round(r, 9)) for t, r, _ in ref if t <= end_t]
got, busy_until, used = [], 0, set()
by_day = {d: lv for d, lv, _ in study}
for k in range(len(B["time"])):
    bar_t = int(B["time"][k])
    tc = bar_t + 900
    if tc > end_t:
        break
    nl = live.get(bar_t // 86400)
    if nl is None or not nl["lvn"] or R.forbidden_gold(tc):        # same order as the live _check_symbol
        continue
    cands = nd.candidates(B["open"][k], B["high"][k], B["low"][k], B["close"][k], nd.atr_m15(B, k), nl["lvn"])
    if not cands or tc < busy_until:                                 # _running_alert('lvn')
        continue
    for c in cands:
        side = "buy" if c["side"] == 1 else "sell"
        key = (bar_t // 86400, c["lvn"], side)
        if key in used:                                              # _lvn_used
            continue
        sp = float(B["spread"][k])
        fill = c["entry"] + (sp if c["side"] == 1 else 0.0)
        risk = (fill - c["stop"]) if c["side"] == 1 else (c["stop"] - fill)
        out = R.resolve(L, tc, c["side"], fill, c["stop"], c["target"], risk)
        got.append((tc, round(out[0], 9)))
        busy_until = out[2] + 60                                     # resolved once the exit bar is complete
        used.add(key)
        break
same = len(got) == len(ref) and all(a[0] == b[0] and abs(a[1] - b[1]) < 1e-6 for a, b in zip(got, ref))
check(f"gold 2022-2026: live code {len(got)} trades vs test {len(ref)}, same times and R", same,
      "" if same else f"first difference at {next((i for i, (a, b) in enumerate(zip(got, ref)) if a != b), None)}")
check(f"average R identical ({np.mean([r for _, r in got]):+.4f} vs {np.mean([r for _, r in ref]):+.4f})",
      abs(np.mean([r for _, r in got]) - np.mean([r for _, r in ref])) < 1e-9)
check("1R rule: a target closer than the stop gives no candidate",
      nd.candidates(100.2, 101.0, 99.9, 100.5, 1.0, [(100.1, 100.8, 101.5)]) == [])
c = nd.candidates(100.2, 101.0, 99.9, 100.5, 1.0, [(98.0, 100.8, 103.0)])
check("sell at the LVN: stop = high + 0.1 ATR, target = lower HVN",
      len(c) == 1 and c[0]["side"] == -1 and abs(c[0]["stop"] - 101.1) < 1e-12 and c[0]["target"] == 98.0, str(c))

# ── 3 ────────────────────────────────────────────────────────────────────────
print("\n3. MT5 bars (read-only, demo)")
import MetaTrader5 as mt5

assert mt5.initialize(path=r"C:\Program Files\MetaTrader 5\terminal64.exe", timeout=30000), mt5.last_error()
ai = mt5.account_info()
assert ai.trade_mode == 0 and ai.login == 262890622, "expected the demo terminal"
now = datetime.now(UTC)
for sym in ("XAUUSDm", "BTCUSDm"):
    pt = mt5.symbol_info(sym).point
    day = int(now.timestamp()) // 86400
    m1s = []
    t = (day - 40) * 86400
    while t < now.timestamp():
        r = mt5.copy_rates_range(sym, mt5.TIMEFRAME_M1, datetime.fromtimestamp(t, UTC),
                                 datetime.fromtimestamp(min(t + 10 * 86400, now.timestamp()), UTC))
        if r is not None and len(r):
            m1s.append(r)
        t += 10 * 86400
    r1 = np.concatenate(m1s)
    _, i = np.unique(r1["time"], return_index=True)
    r1 = r1[i]
    r1 = r1[r1["time"] < (int(now.timestamp()) // 900) * 900]           # whole M15 bars only
    st = np.zeros(len(r1), S.DT)
    for k in ("time", "open", "high", "low", "close"):
        st[k] = r1[k]
    st["vol"], st["spread"] = r1["tick_volume"], r1["spread"] * pt
    BB = S.m15(st)
    r15 = mt5.copy_rates_range(sym, mt5.TIMEFRAME_M15, datetime.fromtimestamp(int(BB["time"][0]), UTC),
                               datetime.fromtimestamp(int(BB["time"][-1]), UTC))
    m = {int(x["time"]): x for x in r15}
    keys = [k for k in range(len(BB["time"])) if int(BB["time"][k]) in m and BB["time"][k] >= (day - 30) * 86400]
    bad = [k for k in keys if any(abs(float(m[int(BB["time"][k])][f]) - BB[f][k]) > 1e-9
                                  for f in ("open", "high", "low", "close"))]
    check(f"{sym}: MT5 M15 OHLC = M15 built from M1 ({len(keys)} bars, 30 days)", len(keys) > 500 and not bad,
          f"{len(bad)} differ, e.g. {[int(BB['time'][k]) for k in bad[:3]]}")
    miss = len(BB["time"][BB["time"] >= (day - 30) * 86400]) - len(keys)
    check(f"{sym}: every M15 built from M1 exists in MT5", miss == 0, f"{miss} missing")
    # live code vs study code on the same Exness data (signals of the last 20 days)
    LL = as_live(st)
    lv_s = [x for x in S.day_levels(st, 5) if x[0] >= day - 20]
    sig_s = S.signals(st, BB, lv_s, "F")
    sig_l = []
    for d0, _, _ in lv_s:
        nl = nd.levels_for_day(LL, d0)
        for k in np.flatnonzero(BB["day"] == d0):
            if k < 14 or np.isnan(BB["atr"][k]):
                continue
            for c in nd.candidates(BB["open"][k], BB["high"][k], BB["low"][k], BB["close"][k], nd.atr_m15(BB, k),
                                   nl["lvn"]):
                sig_l.append((int(BB["time"][k]) + 900, c["lvn"], c["side"] == 1, c["stop"], c["target"]))
    sig_s = [(s["t"], s["lvn"], s["buy"], s["stop"], s["target"]) for s in sig_s]
    check(f"{sym}: live signals = study signals on Exness data, last 20 days ({len(sig_l)} signals)",
          len(sig_l) == len(sig_s) and all(a[:3] == b[:3] and abs(a[3] - b[3]) < 1e-9 and a[4] == b[4]
                                            for a, b in zip(sig_l, sig_s)), f"{len(sig_l)} vs {len(sig_s)}")
    nl = nd.levels_for_day(LL, day)
    print(f"     today {sym}: HVN {[round(x, 2) for x in nl['hvn']] if nl else None} "
          f"LVN {[round(x[1], 2) for x in nl['lvn']] if nl else None}")
mt5.shutdown()

# ── 4 ────────────────────────────────────────────────────────────────────────
print("\n4. co-pilot plumbing (temp database, fake MT5 for the alert)")
R._ensure_ready()
R.mt5 = NS(ORDER_TYPE_BUY=0, ORDER_TYPE_SELL=1, order_calc_profit=lambda ot, s, v, a, b: -130.0 * v / 0.01 * 0.01)
si = NS(volume_min=0.01, volume_step=0.01, volume_max=100.0, point=0.01)
tick = NS(bid=77001.0, ask=77007.0, time=0)
day = 20000
tc = day * 86400 + 3600
m15 = np.zeros(40, dtype=[("time", "i8"), ("open", "f8"), ("high", "f8"), ("low", "f8"), ("close", "f8")])
m15["time"] = tc - 900 - np.arange(40)[::-1] * 900
m15["open"], m15["high"], m15["low"], m15["close"] = 77000.0, 77060.0, 76950.0, 77000.0
m15["open"][-1], m15["high"][-1], m15["close"][-1] = 76990.0, 77080.0, 77000.0
nl = {"day": day, "hvn": [76000.0, 78500.0], "lvn": [(76000.0, 77050.0, 78500.0)], "from_day": day - 5,
      "to_day": day - 1, "atr_d1": 2000.0, "bin": 100.0}
v = R._check_lvn("BTC", "BTCUSDm", si, tick, m15, 39, None, nl, 6.0, tc, tc + 5)
check("an M15 rejection at the LVN creates an LVN alert (no session profile needed)", bool(v.get("alert")), str(v))
a = R.cp_alert(v["alert"]) if v.get("alert") else {}
check("alert row: setup lvn, sell, entry = close, stop = high + 0.1 ATR, target = lower HVN, nodes kept",
      a.get("setup") == "lvn" and a.get("side") == "sell" and a.get("entry") == 77000.0
      and abs(a["stop"] - (77080.0 + 0.1 * a["atr"])) < 1e-9 and a.get("target") == 76000.0 and a.get("lvn") == 77050.0
      and a.get("nodes", {}).get("lvn") == [77050.0] and a.get("poc") is None and "profile" not in a["snapshot"], str(a))
v2 = R._check_lvn("BTC", "BTCUSDm", si, tick, m15, 39, None, nl, 6.0, tc + 900, tc + 905)
check("while it runs, a new LVN rejection is not alerted (one at a time)", not v2.get("alert") and "still running" in v2["why"], str(v2))
check("...but the VAH/VAL family is not blocked by it", R._running_alert("BTC", "vahval") is False
      and R._running_alert("BTC", "lvn") is True)
conn = R.get_db()
conn.execute("UPDATE cp_alerts SET mech_r=-1, mech_why='stop', mech_exit_ts=? WHERE id=?", (tc + 600, v["alert"]))
conn.commit()
conn.close()
v3 = R._check_lvn("BTC", "BTCUSDm", si, tick, m15, 39, None, nl, 6.0, tc + 1800, tc + 1805)
check("after it ends, the same LVN + side + day is not alerted again", not v3.get("alert") and "already used" in v3["why"], str(v3))
v4 = R._check_lvn("BTC", "BTCUSDm", si, tick, m15, 39, None, dict(nl, day=day + 1), 6.0, tc + 86400, tc + 86405)
check("next day the same LVN can alert again", bool(v4.get("alert")), str(v4))
row = dict(R.get_db().execute(f"SELECT {R._LIST_COLS} FROM cp_alerts WHERE id=?", (v4["alert"],)).fetchone())
row.update(expires_ts=tc + 86400 + 1800)
txt = R._tg_text(row, tc + 86400 + 60)
check("Telegram: 'SELL at LVN', the LVN price, 'Target HVN', the HVN/LVN line",
      "SELL at LVN" in txt and "LVN 77,050.00 rejected" in txt and "Target HVN 76,000.00" in txt
      and "HVN 76,000.00 · 78,500.00 | LVN 77,050.00" in txt, txt)
vv = dict(row, setup=None, side="buy", nodes=None)
txt2 = R._tg_text(vv, tc + 86400 + 60)
check("Telegram VAH/VAL alert unchanged when no nodes ('BUY at VAL', 'Target POC')",
      "BUY at VAL" in txt2 and "Target POC" in txt2 and "HVN" not in txt2, txt2)
res = R._tg_result_text(dict(id=9, symbol="BTC", side="sell", setup="lvn", decision="skip", reasons=None, mech_r=2.1,
                             mech_why="target", mech_exit_ts=tc), R._stats())
check("result message says 'Target hit (HVN)' and 'SELL at LVN'", "Target hit (HVN)" in res and "SELL at LVN" in res, res)
st = R._stats()
check("stats split by family", st["by_setup"]["lvn"]["n"] == 2 and st["by_setup"]["vahval"]["n"] == 0
      and st["all"]["n"] == 2, str(st["by_setup"]))
check("nearest nodes for the app", nd.nearest(nl, 77100.0) == {"hvn_above": 78500.0, "hvn_below": 76000.0,
                                                              "lvn_above": None, "lvn_below": 77050.0})
src = open(R.__file__, encoding="utf-8").read() + open(nd.__file__, encoding="utf-8").read()
check("the co-pilot still sends no order itself", "order_send" not in src and "place_trade" not in src)

print(f"\n{'ALL PASSED' if fails == 0 else f'{fails} FAILED'}")
