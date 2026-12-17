"""VP upgrade: HVN / LVN test (14/12/2026). Read-only.

Pre-registered rules: SESSION_HANDOFF/studies/vp_lvn_rules.md (approved 14/12/2026, sections 1-8).
  --selftest   checks the code on made-up data (no market data)
  --datacheck  data facts only (bars, days, gaps, HVN/LVN counts, signal counts); no R, no profit
  --run        the one registered run -> data/vp_lvn_out.txt (refuses to run twice)
"""
import hashlib
import math
import os
import sys
import time
from datetime import datetime, timedelta, timezone

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
UTC = timezone.utc
RULES = os.path.join(HERE, "SESSION_HANDOFF", "studies", "vp_lvn_rules.md")
OUT = os.path.join(HERE, "data", "vp_lvn_out.txt")
GOLD_CACHE = os.path.join(HERE, "data", "vp_lvn_gold_m1.npy")
DT = np.dtype([("time", "i8"), ("open", "f8"), ("high", "f8"), ("low", "f8"), ("close", "f8"),
               ("vol", "f8"), ("spread", "f8")])
HOLD = 24 * 3600
SEED = 20261213
lines = []


def say(s=""):
    print(s, flush=True)
    lines.append(s)


# ----------------------------------------------------------------------------- data (note 1-2)
def load_binance(pair, dirs, frac):
    import vp_long_history_study as VLH
    parts = []
    for d in dirs:
        VLH.DATA = os.path.join(HERE, "data", d)
        parts.append(VLH.load(pair))
    a = np.concatenate(parts)
    _, i = np.unique(a["time"], return_index=True)
    a = a[i]
    m = np.zeros(len(a), DT)
    for k in ("time", "open", "high", "low", "close"):
        m[k] = a[k]
    m["vol"], m["spread"] = a["trades"], a["close"] * frac
    return m


def load_gold():
    if os.path.exists(GOLD_CACHE):
        return np.load(GOLD_CACHE)
    import MetaTrader5 as mt5
    assert mt5.initialize(path=r"C:\Program Files\MetaTrader 5\terminal64.exe", timeout=30000), mt5.last_error()
    ai = mt5.account_info()
    assert ai.trade_mode == 0 and ai.login == 262890622, "expected the demo terminal"
    pt = mt5.symbol_info("XAUUSDm").point
    parts, t, end = [], datetime(2022, 1, 1, tzinfo=UTC), datetime.now(UTC)
    while t < end:
        r = mt5.copy_rates_range("XAUUSDm", mt5.TIMEFRAME_M1, t, min(t + timedelta(days=30), end))
        if r is not None and len(r):
            parts.append(r)
        t += timedelta(days=30)
        time.sleep(0.3)
    mt5.shutdown()
    r = np.concatenate(parts)
    _, i = np.unique(r["time"], return_index=True)
    r = r[i]
    m = np.zeros(len(r), DT)
    for k in ("time", "open", "high", "low", "close"):
        m[k] = r[k]
    m["vol"], m["spread"] = r["tick_volume"], r["spread"] * pt
    np.save(GOLD_CACHE, m)
    return m


def load_all():
    return {"BTC": load_binance("BTCUSDT", ["binance_1m_2019", "binance_1m"], 0.000119),
            "ETH": load_binance("ETHUSDT", ["binance_1m"], 0.00043),
            "XAU": load_gold()}


def forbidden(tc):                       # vp_walkforward_study.forbidden (gold's closed windows)
    x = datetime.fromtimestamp(tc, UTC)
    return (x.weekday() == 0 and x.hour < 2) or (x.hour == 23 and x.minute >= 45) or (x.hour == 0 and x.minute < 30)


# ----------------------------------------------------------------------------- days, profile (notes 3-7)
def data_days(m):
    d = m["time"] // 86400
    days, start = np.unique(d, return_index=True)
    end = np.r_[start[1:], len(m)]
    keep = (end - start) >= 60
    days, start, end = days[keep], start[keep], end[keep]
    hi = np.array([m["high"][a:b].max() for a, b in zip(start, end)])
    lo = np.array([m["low"][a:b].min() for a, b in zip(start, end)])
    cl = m["close"][end - 1]
    tr = np.full(len(days), np.nan)
    pc = cl[:-1]
    tr[1:] = np.maximum(hi[1:] - lo[1:], np.maximum(np.abs(hi[1:] - pc), np.abs(lo[1:] - pc)))
    return days, start, end, tr


def profile(lo, hi, v, b):
    g0 = math.floor(lo.min() / b) * b
    il = np.clip(np.floor((lo - g0) / b).astype(np.int64), 0, None)
    ih = np.maximum(np.floor((hi - g0) / b).astype(np.int64), il)
    n = int(ih.max()) + 1
    share = v / (ih - il + 1)
    diff = np.zeros(n + 1)
    np.add.at(diff, il, share)
    np.add.at(diff, ih + 1, -share)
    vol = np.cumsum(diff)[:n]
    sm = np.convolve(np.pad(vol, 2), np.array([1, 2, 3, 2, 1]) / 9.0, mode="valid")
    return g0 + (np.arange(n) + 0.5) * b, sm


def nodes(sm):
    mx = sm.max()
    H = []
    for i in range(len(sm)):
        if sm[i] <= 0 or sm[i] < 0.30 * mx:
            continue
        left, right = sm[max(0, i - 3):i], sm[i + 1:i + 4]
        if (left.size == 0 or sm[i] > left.max()) and (right.size == 0 or sm[i] >= right.max()):
            H.append(i)
    L = []
    for a, c in zip(H, H[1:]):
        if c - a < 2:
            continue
        k = a + 1 + int(np.argmin(sm[a + 1:c]))
        if sm[k] <= 0.5 * min(sm[a], sm[c]):
            L.append((a, k, c))
    return H, L


def day_levels(m, prof_days):
    """For each tradable data day: (day number, list of (lower HVN, LVN, upper HVN) prices, n HVN)."""
    days, start, end, tr = data_days(m)
    out = []
    for j in range(15, len(days)):
        atr = float(np.mean(tr[j - 14:j]))
        if not atr > 0:
            continue
        idx = np.concatenate([np.arange(start[q], end[q]) for q in range(j - prof_days, j)])
        px, sm = profile(m["low"][idx], m["high"][idx], m["vol"][idx], 0.05 * atr)
        H, L = nodes(sm)
        out.append((int(days[j]), [(px[a], px[k], px[c]) for a, k, c in L], len(H)))
    return out


# ----------------------------------------------------------------------------- M15 + signals (notes 8-11, 13)
def m15(m):
    g = m["time"] // 900
    st = np.r_[0, np.flatnonzero(np.diff(g)) + 1]
    en = np.r_[st[1:], len(m)]
    b = dict(time=g[st] * 900, open=m["open"][st], high=np.maximum.reduceat(m["high"], st),
             low=np.minimum.reduceat(m["low"], st), close=m["close"][en - 1], spread=m["spread"][en - 1],
             i0=st, i1=en)
    pc = np.r_[b["close"][0], b["close"][:-1]]
    tr = np.maximum(b["high"] - b["low"], np.maximum(np.abs(b["high"] - pc), np.abs(b["low"] - pc)))
    cs = np.r_[0.0, np.cumsum(tr)]
    atr = np.full(len(tr), np.nan)
    atr[13:] = (cs[14:] - cs[:-14]) / 14.0
    b["atr"] = atr
    b["day"] = b["time"] // 86400
    return b


def signals(m, B, levels, rule, touch=False):
    """Candidate signals, sorted by (time, LVN price, buy first). Each: dict(t, day, lvn, buy, entry, stop,
    target, sp, i0, tgt_from)."""
    sig = []
    dstart = np.searchsorted(B["day"], [d for d, _, _ in levels])
    dend = np.searchsorted(B["day"], [d for d, _, _ in levels], side="right")
    O, Hh, Ll, C, A = B["open"], B["high"], B["low"], B["close"], B["atr"]
    for (day, lv, _), a, z in zip(levels, dstart, dend):
        if not lv:
            continue
        for k in range(a, z):
            if k < 14 or np.isnan(A[k]):
                continue
            t = int(B["time"][k]) + 900
            for lo_h, x, up_h in lv:
                cand = []
                if rule == "F" and not touch:
                    if O[k] < x <= Hh[k] and C[k] < x:
                        cand.append((False, C[k], Hh[k] + 0.1 * A[k], lo_h))
                    if O[k] > x >= Ll[k] and C[k] > x:
                        cand.append((True, C[k], Ll[k] - 0.1 * A[k], up_h))
                elif rule == "F" and touch:
                    for buy in (True, False):
                        if (not buy and O[k] < x <= Hh[k]) or (buy and O[k] > x >= Ll[k]):
                            w = slice(B["i0"][k], B["i1"][k])
                            hit = np.flatnonzero(m["low"][w] <= x) if buy else np.flatnonzero(m["high"][w] >= x)
                            if not len(hit) or np.isnan(A[k - 1]):
                                continue
                            i0 = int(B["i0"][k] + hit[0])
                            stop = x - A[k - 1] if buy else x + A[k - 1]
                            tg = up_h if buy else lo_h
                            if (tg - x if buy else x - tg) >= (x - stop if buy else stop - x) > 0:
                                sig.append(dict(t=int(m["time"][i0]), day=day, lvn=x, buy=buy, entry=x, stop=stop,
                                                target=tg, sp=float(m["spread"][i0]), i0=i0, tgt_from=1))
                    continue
                elif rule == "A":
                    if k - 2 < 0 or B["day"][k - 1] != day:
                        continue
                    if C[k - 2] <= x < C[k - 1] and C[k] > x:
                        cand.append((True, C[k], x - 0.1 * A[k], up_h))
                    if C[k - 2] >= x > C[k - 1] and C[k] < x:
                        cand.append((False, C[k], x + 0.1 * A[k], lo_h))
                for buy, e, stop, tg in cand:
                    rew, rsk = (tg - e, e - stop) if buy else (e - tg, stop - e)
                    if rsk > 0 and rew > 0 and rew >= rsk:
                        sig.append(dict(t=t, day=day, lvn=x, buy=buy, entry=e, stop=stop, target=tg,
                                        sp=float(B["spread"][k]), i0=None, tgt_from=0))
    sig.sort(key=lambda s: (s["t"], s["lvn"], not s["buy"]))
    return sig


# ----------------------------------------------------------------------------- outcomes (note 12)
def first(mask):
    i = np.flatnonzero(mask)
    return int(i[0]) if len(i) else None


def simulate(m, s, cost, fixed2r=False):
    T = m["time"]
    if s["t"] + HOLD > T[-1]:
        return None
    i0 = s["i0"] if s["i0"] is not None else int(np.searchsorted(T, s["t"]))
    i1 = int(np.searchsorted(T, s["t"] + HOLD))
    if i1 - i0 < 1:
        return None
    lo, hi, op, cl = m["low"][i0:i1], m["high"][i0:i1], m["open"][i0:i1], m["close"][i0:i1]
    sp = m["spread"][i0:i1] * cost
    buy, stop = s["buy"], s["stop"]
    fill = s["entry"] + (s["sp"] * cost if buy else 0.0)
    risk = (fill - stop) if buy else (stop - fill)
    if risk <= 0:
        return None
    tgt = (fill + 2 * risk if buy else fill - 2 * risk) if fixed2r else s["target"]
    if buy:
        s_hit, t_hit = lo <= stop, hi >= tgt
    else:
        s_hit, t_hit = hi + sp >= stop, lo + sp <= tgt
    if s["tgt_from"]:
        t_hit = t_hit.copy()
        t_hit[: s["tgt_from"]] = False
    js, jt = first(s_hit), first(t_hit)
    if js is not None and (jt is None or js <= jt):
        px, j = (min(stop, op[js]) if buy else max(stop, op[js] + sp[js])), js
    elif jt is not None:
        px, j = tgt, jt
    else:
        j = len(lo) - 1
        px = cl[j] if buy else cl[j] + sp[j]
    R = ((px - fill) if buy else (fill - px)) / risk
    return float(R), int(T[i0 + j]) + 60


def trade(m, sym, sig, cost, fixed2r=False):
    out, free, used = [], 0, set()
    for s in sig:
        if sym == "XAU" and forbidden(s["t"]):
            continue
        if s["t"] < free:
            continue
        key = (s["day"], s["lvn"], s["buy"])
        if key in used:
            continue
        r = simulate(m, s, cost, fixed2r)
        if r is None:
            continue
        out.append((s["t"], r[0], sym))
        free = r[1]
        used.add(key)
    return out


# ----------------------------------------------------------------------------- statistics (notes 14-15)
def boot(tr):
    t = np.array([x[0] for x in tr])
    R = np.array([x[1] for x in tr])
    wk = (t // 86400 + 3) // 7
    u, inv = np.unique(wk, return_inverse=True)
    sums, cnts = np.bincount(inv, R), np.bincount(inv)
    rng = np.random.default_rng(SEED)
    idx = rng.integers(0, len(u), (10_000, len(u)))
    means = sums[idx].sum(1) / cnts[idx].sum(1)
    return float(np.percentile(means, 1.25)), float(np.percentile(means, 98.75))


def line(tr, label, ci=False):
    if not tr:
        say(f"    {label:28s} no trades")
        return None
    R = np.array([x[1] for x in tr])
    s = f"    {label:28s} {len(R):5d} trades, win {100 * (R > 0).mean():4.1f}%, avg {R.mean():+.3f}R, total {R.sum():+8.1f}R"
    lo = hi = None
    if ci:
        lo, hi = boot(tr)
        s += f"  (97.5% {lo:+.3f}..{hi:+.3f})"
    say(s)
    return dict(n=len(R), avg=float(R.mean()), lo=lo)


# ----------------------------------------------------------------------------- self-test
def selftest():
    # profile: two value areas (around 100 and 110), thin at 105
    rng = np.random.default_rng(1)
    c = np.r_[rng.normal(100, 0.8, 3000), rng.normal(110, 0.8, 3000), rng.uniform(103, 107, 60)]
    lo, hi = c - 0.1, c + 0.1
    px, sm = profile(lo, hi, np.ones(len(c)), 0.25)
    H, L = nodes(sm)
    assert len(L) == 1, (H, L)
    a, k, z = L[0]
    assert abs(px[a] - 100) < 0.6 and abs(px[z] - 110) < 0.6 and 101.5 < px[k] < 108.5, (px[a], px[k], px[z])
    assert sm[k] == sm[a + 1:z].min() and sm[k] <= 0.5 * min(sm[a], sm[z])
    # equal plateau -> one HVN at the lowest bin
    assert nodes(np.array([0, 1, 5, 5, 1, 0.]))[0] == [2]
    # outcomes: a sell at 104.5, stop 105.5, target 100
    T = np.arange(0, 2000 * 60, 60) + 86400 * 10
    m = np.zeros(len(T), DT)
    m["time"] = T
    m["open"] = m["high"] = m["low"] = m["close"] = 104.5
    m["spread"] = 0.1
    s = dict(t=int(T[0]), day=10, lvn=105.0, buy=False, entry=104.5, stop=105.5, target=100.0, sp=0.1, i0=None, tgt_from=0)
    m2 = m.copy()
    m2["low"][5] = 99.8                                     # target (ask 99.9 <= 100)
    r = simulate(m2, s, 1.0)
    assert abs(r[0] - 4.5) < 1e-9 and r[1] == T[5] + 60, r
    m3 = m2.copy()
    m3["high"][5] = 105.45                                  # same bar reaches stop with spread -> stop first
    r = simulate(m3, s, 1.0)
    assert abs(r[0] + 1.0) < 1e-9, r
    m4 = m.copy()
    m4["open"][3] = m4["high"][3] = 106.0                   # gap above the stop -> fill at open + spread
    r = simulate(m4, s, 1.0)
    assert abs(r[0] - (104.5 - 106.1) / 1.0) < 1e-9, r
    r = simulate(m, s, 1.0)                                  # nothing hit -> exit at the close 24 h later (+ spread)
    assert abs(r[0] - (104.5 - 104.6)) < 1e-9 and r[1] == T[1439] + 60, r
    b = dict(s, buy=True, entry=104.5, stop=103.5, target=110.0, sp=0.1)
    m5 = m.copy()
    m5["high"][7] = 110.0
    r = simulate(m5, b, 1.0)                                 # buy fill 104.6, risk 1.1
    assert abs(r[0] - (110 - 104.6) / 1.1) < 1e-9, r
    r = simulate(m5, b, 2.0, fixed2r=True)                   # fill 104.7, risk 1.2, 2R = 107.1
    assert abs(r[0] - 2.0) < 1e-9, r
    # signals on made-up M15 bars: rule F sell + rule A buy
    T = np.arange(0, 40 * 900, 60) + 86400 * 20
    m = np.zeros(len(T), DT)
    m["time"] = T
    base = np.full(len(T), 104.0)
    m["open"] = m["close"] = base
    m["high"], m["low"] = base + 0.05, base - 0.05
    m["spread"] = 0.01
    k = 20 * 15                                             # M15 bar 20: open 104, touches 105.2, closes 104.5
    m["high"][k + 3] = 105.2
    m["close"][k + 14] = 104.5
    j = 30 * 15                                             # bars 30, 31 close above 105 after bar 29 below
    m["close"][j + 14] = m["close"][j + 29] = 105.6
    m["high"][j + 14] = m["high"][j + 29] = 105.6
    B = m15(m)
    lv = [(int(B["day"][20]), [(100.0, 105.0, 110.0)], 2)]
    F = signals(m, B, lv, "F")
    assert len(F) == 1 and not F[0]["buy"] and F[0]["entry"] == 104.5 and F[0]["t"] == B["time"][20] + 900, F
    assert abs(F[0]["stop"] - (105.2 + 0.1 * B["atr"][20])) < 1e-9
    A = signals(m, B, lv, "A")
    assert len(A) == 2 and A[0]["buy"] and A[0]["t"] == B["time"][31] + 900 and abs(A[0]["stop"] - (105 - 0.1 * B["atr"][31])) < 1e-9, A
    assert not A[1]["buy"] and A[1]["t"] == B["time"][33] + 900 and A[1]["target"] == 100.0, A   # back below for 2 closes
    Ft = signals(m, B, lv, "F", touch=True)
    assert len(Ft) == 3 and Ft[0]["i0"] == k + 3 and Ft[0]["entry"] == 105.0, Ft          # bars 20, 30, 31 touch
    assert abs(Ft[0]["stop"] - (105 + B["atr"][19])) < 1e-9 and Ft[1]["i0"] == j + 14 and Ft[2]["i0"] == j + 29, Ft
    # one trade per LVN/side/day and one at a time
    s1 = dict(t=int(T[0]), day=1, lvn=105.0, buy=False, entry=104.0, stop=104.2, target=100.0, sp=0.0, i0=None, tgt_from=0)
    mm = np.zeros(4000, DT)
    mm["time"] = np.arange(4000) * 60 + int(T[0])
    mm["open"] = mm["high"] = mm["low"] = mm["close"] = 104.0
    mm["high"][2] = 104.3                                    # stopped in minute 2
    out = trade(mm, "BTC", [s1, dict(s1, t=int(T[0]) + 600), dict(s1, t=int(T[0]) + 600, lvn=106.0)], 1.0)
    assert len(out) == 2, out
    # bootstrap is deterministic
    tr = [(86400 * 7 * w + 5, float(r), "X") for w, r in enumerate(np.random.default_rng(3).normal(0.1, 1, 300))]
    assert boot(tr) == boot(tr)
    print("self-test passed")


# ----------------------------------------------------------------------------- main
def sha():
    return hashlib.sha256(open(RULES, "rb").read()).hexdigest()


def fmt_t(t):
    return datetime.fromtimestamp(int(t), UTC).strftime("%d/%m/%Y")


def datacheck(D):
    for sym, m in D.items():
        days, start, end, _ = data_days(m)
        say(f"{sym}: {len(m):,} 1m bars {fmt_t(m['time'][0])} -> {fmt_t(m['time'][-1])}, data days {len(days)}, "
            f"gaps > 5 min {int((np.diff(m['time']) > 300).sum())}, zero-volume bars {int((m['vol'] <= 0).sum())}")
        for pdays in (5, 1):
            lv = day_levels(m, pdays)
            nL = np.array([len(x[1]) for x in lv])
            nH = np.array([x[2] for x in lv])
            B = m15(m)
            say(f"   {pdays}-day profile: {len(lv)} days, HVN/day mean {nH.mean():.2f}, LVN/day mean {nL.mean():.2f}, "
                f"days with >= 1 LVN {100 * (nL > 0).mean():.0f}%")
            if pdays == 5:
                for rule, touch in (("F", False), ("A", False), ("F", True)):
                    say(f"      candidate signals rule {rule}{' touch' if touch else ''}: {len(signals(m, B, lv, rule, touch))}")


def run(D):
    if os.path.exists(OUT):
        sys.exit(f"{OUT} exists: the registered run has already been done")
    say(f"VP HVN/LVN test, run {datetime.now(UTC):%d/%m/%Y %H:%M} UTC, rules sha256 {sha()}")
    say("=" * 110)
    res = {}
    for rule in ("F", "A"):
        say(f"\nRULE {rule}: {'fade at the LVN, target the HVN it came from' if rule == 'F' else 'accepted past the LVN, target the next HVN'}")
        main, dbl, two, one, touch = [], [], [], [], []
        for sym, m in D.items():
            B = m15(m)
            lv5, lv1 = day_levels(m, 5), day_levels(m, 1)
            s5 = signals(m, B, lv5, rule)
            main += trade(m, sym, s5, 1.0)
            dbl += trade(m, sym, s5, 2.0)
            two += trade(m, sym, s5, 1.0, fixed2r=True)
            one += trade(m, sym, signals(m, B, lv1, rule), 1.0)
            if rule == "F":
                touch += trade(m, sym, signals(m, B, lv5, "F", touch=True), 1.0)
        main.sort()
        say("  REGISTERED (5-day profile, HVN target, costs x1)")
        tot = line(main, "all symbols", ci=True)
        per = {sym: line([x for x in main if x[2] == sym], sym, ci=True) for sym in D}
        h = math.ceil(len(main) / 2)
        h1 = line(main[:h], f"first half (to {fmt_t(main[h - 1][0]) if main else '-'})")
        h2 = line(main[h:], "second half")
        d2 = line(dbl, "costs doubled")
        for y in sorted({datetime.fromtimestamp(x[0], UTC).year for x in main}):
            line([x for x in main if datetime.fromtimestamp(x[0], UTC).year == y], f"  {y}")
        say("  INFORMATION ONLY")
        line(one, "1-day profile")
        line(two, "fixed 2R target")
        if rule == "F":
            line(touch, "entered at the touch")
        crit = {"1 avg > 0, 97.5% interval above 0": bool(tot and tot["avg"] > 0 and tot["lo"] > 0),
                "2 both halves > 0": bool(h1 and h2 and h1["avg"] > 0 and h2["avg"] > 0),
                "3 every symbol with >= 100 trades > 0": all(p["avg"] > 0 for p in per.values() if p and p["n"] >= 100),
                "4 costs doubled > 0": bool(d2 and d2["avg"] > 0),
                "5 at least 200 trades": bool(tot and tot["n"] >= 200)}
        say("  CRITERIA")
        for k, v in crit.items():
            say(f"    {k:40s} {'yes' if v else 'NO'}")
        res[rule] = all(crit.values())
        say(f"  -> rule {rule}: {'PASS' if res[rule] else 'FAIL'}")
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print(f"\nsaved {OUT}")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode == "--selftest":
        selftest()
    elif mode in ("--datacheck", "--run"):
        print(f"rules sha256 {sha()}")
        D = load_all()
        datacheck(D) if mode == "--datacheck" else run(D)
    else:
        print(__doc__)
