"""VP bot OPTIMISATION, done as a walk-forward test (2026-10-26). Read-only.
Output: data/vp_walkforward_out.txt.

Why: the user asked to "optimise the bot, especially VP". Tuning settings on the same data
that judges them always finds a good-looking set (with ~1,000 combinations, luck alone makes
some look great). So the optimiser only ever chooses on PAST data and is judged on the NEXT
months, which it never saw - the same thing that happens live.

PRE-REGISTRATION (written before any result was computed)
  Symbols  the 4 live VP symbols. BTC, ETH: Binance 1m (profile weighted by trade count, the
           closest to Exness tick volume), spread 0.0119% / 0.043% of price. Gold, USDJPY:
           Exness M1 from the bots' MT5 (tick volume, each bar's own spread), no entries in
           the executor's windows (Monday < 02:00 UTC, 23:45-00:30 UTC).
  Signals  the bot's own code: previous UTC day profile (compute_profile, 60 rows, 70%),
           M15 bars, production detectors va_reversal (with the live room >= 1R rule),
           poc_bounce, va_breakout, plus the user's "confirm" setup (M15 rejection / engulfing
           at VAH or VAL, stop beyond the last 2 candles + 0.1 ATR, 0.25-4 ATR).
           Entry at the trigger close; buys pay the spread at entry, sells at exit; stop first
           when stop and target share a minute; gaps fill at the open; 96 h max hold;
           one position at a time per symbol.
  Grid     (6 x 7 x 24 = 1,008 settings per symbol)
           setups:  re-entry | POC bounce | breakout | confirm | re-entry+POC (live) |
                    re-entry+confirm
           filter:  none | spread < 10% of the stop | first per edge | with the H4 trend
                    (H4 close vs EMA50) | against the H4 trend | no entries 00-06 UTC |
                    spread + first (live)
           stop:    the setup's stop, + 0.25 ATR, + 0.5 ATR
           target:  1R, 1.5R, 2R, 3R;   breakeven at +1R: no / yes
  Walk-forward, 4 folds: choose on 12 months, trade the next 6 months:
           train 10/2023-10/2024 -> test 10/2024-04/2025, ... , test 04/2026-10/2026.
           Choice per symbol: the setting with the highest total R in training among those
           with >= 30 training trades; the symbol is NOT traded in that test window unless
           that best setting's training total and average are > 0.
  PASS only if ALL hold, on the 4 test windows pooled over the 4 symbols:
           W1 at least 200 test trades
           W2 average R > 0 with the 90% bootstrap range above 0
           W3 at least 3 of the 4 test windows positive
           W4 average R still > 0 with costs x 1.5 (same chosen settings)
  Information only: per symbol results, the training-vs-test gap, which settings were chosen,
           and the live settings (re-entry+POC, spread+first, 2R) on the same test windows.
"""
import os
import sys
import time
from datetime import datetime, timedelta, timezone

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from features.volume_profile import strategy as S
from features.volume_profile.profile import compute_profile
from vp_long_history_study import load as binance_load
import user_vp_rules as U

UTC = timezone.utc
OUT = os.path.join(HERE, "data", "vp_walkforward_out.txt")
START = datetime(2023, 10, 2, tzinfo=UTC)
HOLD = 96 * 3600
DT = np.dtype([("time", "i8"), ("open", "f8"), ("high", "f8"), ("low", "f8"), ("close", "f8"),
               ("tick_volume", "f8"), ("spread", "f8")])
SETUPS = ["va_reversal", "poc_bounce", "va_breakout", "confirm"]
SETS = [("re-entry", {0}), ("POC bounce", {1}), ("breakout", {2}), ("confirm", {3}),
        ("re-entry+POC (live)", {0, 1}), ("re-entry+confirm", {0, 3})]
FILTERS = ["none", "spread<10%", "first per edge", "with H4 trend", "against H4 trend", "no 00-06 UTC",
           "spread+first (live)"]
EXTRA, TGT, BE = (0.0, 0.25, 0.5), (1.0, 1.5, 2.0, 3.0), (False, True)
VARS = [(e, t, b) for e in EXTRA for t in TGT for b in BE]
LIVE = (4, 6, VARS.index((0.0, 2.0, False)))
d = lambda y, m: datetime(y, m, 2, tzinfo=UTC).timestamp()
FOLDS = [((d(2023, 10), d(2024, 10)), (d(2024, 10), d(2025, 4))),
         ((d(2024, 4), d(2025, 4)), (d(2025, 4), d(2025, 10))),
         ((d(2024, 10), d(2025, 10)), (d(2025, 10), d(2026, 4))),
         ((d(2025, 4), d(2026, 4)), (d(2026, 4), d(2026, 10)))]
lines = []


def say(s=""):
    print(s, flush=True)
    lines.append(s)


def binance_m1(pair, frac):
    a = binance_load(pair)
    m1 = np.zeros(len(a), DT)
    for k in ("time", "open", "high", "low", "close"):
        m1[k] = a[k]
    m1["tick_volume"], m1["spread"] = a["trades"], a["close"] * frac
    return m1


def mt5_m1(sym):
    import MetaTrader5 as mt5
    assert mt5.initialize(path=r"C:\Program Files\MetaTrader 5\terminal64.exe", timeout=30000), mt5.last_error()
    assert mt5.account_info().trade_mode == 0, "expected the demo terminal"
    pt = mt5.symbol_info(sym).point
    parts, t, end = [], START - timedelta(days=10), datetime.now(UTC)
    while t < end:
        r = mt5.copy_rates_range(sym, mt5.TIMEFRAME_M1, t, min(t + timedelta(days=30), end))
        if r is not None and len(r):
            parts.append(r)
        t += timedelta(days=30)
        time.sleep(0.3)
    mt5.shutdown()
    r = np.concatenate(parts)
    _, i = np.unique(r["time"], return_index=True)
    r = r[i]
    m1 = np.zeros(len(r), DT)
    for k in ("time", "open", "high", "low", "close", "tick_volume"):
        m1[k] = r[k]
    m1["spread"] = r["spread"] * pt
    return m1


def forbidden(tc):
    x = datetime.fromtimestamp(tc, UTC)
    return (x.weekday() == 0 and x.hour < 2) or (x.hour == 23 and x.minute >= 45) or (x.hour == 0 and x.minute < 30)


def ema(x, n):
    k, o = 2 / (n + 1), np.empty(len(x))
    o[0] = x[0]
    for i in range(1, len(x)):
        o[i] = x[i] * k + o[i - 1] * (1 - k)
    return o


def confirm_signal(tb, ta, prof):
    """The user's setup on the last finished M15 candle of tb; (direction, stop) or None."""
    k = len(tb) - 1
    A = float(ta[k])
    if A <= 0:
        return None
    o, h, l, c = (float(tb[x][k]) for x in ("open", "high", "low", "close"))
    po, pc, ph, pl = (float(tb[x][k - 1]) for x in ("open", "close", "high", "low"))
    rng = h - l
    if h >= prof.vah - U.TOUCH * A and prof.poc < c <= prof.vah:
        if (c < o and h - max(o, c) >= U.WICK * rng and rng >= U.CONF_RANGE * A) or (pc > po and c < o and o >= pc and c <= po):
            return "sell", max(h, ph) + U.SL_BUF * A
    if l <= prof.val + U.TOUCH * A and prof.val <= c < prof.poc:
        if (c > o and min(o, c) - l >= U.WICK * rng and rng >= U.CONF_RANGE * A) or (pc < po and c > o and o <= pc and c >= po):
            return "buy", min(l, pl) - U.SL_BUF * A
    return None


def gen_signals(m1, fx):
    day = m1["time"] // 86400
    days, first = np.unique(day, return_index=True)
    bounds = dict(zip(days.tolist(), zip(first.tolist(), np.r_[first[1:], len(m1)].tolist())))
    m15 = U.resample(m1, 900)
    atr = S.atr_series(m15)
    h4 = U.resample(m1, 14400)
    e4, h4end = ema(h4["close"], 50), h4["time"] + 14400
    d15 = m15["time"] // 86400
    out = []
    prev = None
    for di, dd in enumerate(days.tolist()):
        if dd * 86400 < START.timestamp() - 86400:
            continue
        # previous UTC day with >= 60 bars
        prof = None
        for j in range(di - 1, max(di - 6, -1), -1):
            lo, hi = bounds[int(days[j])]
            if hi - lo >= 60:
                prof = compute_profile(m1[lo:hi])
                break
        if prof is None or dd * 86400 < START.timestamp():
            continue
        a, b = np.searchsorted(d15, [dd, dd + 1])
        tb, ta = m15[a:b], atr[a:b]
        n_edge = {}
        for k in range(2, len(tb) + 1):
            sub, asub = tb[:k], ta[:k]
            tc = int(sub["time"][-1]) + 900
            found = []
            for si, fn in enumerate((S.detect_va_reversal, S.detect_poc_bounce, S.detect_va_breakout)):
                s = fn(sub, asub, prof)
                if s is not None and not s.blocked:
                    found.append((si, s.direction, s.entry, s.sl))
            cs = confirm_signal(sub, asub, prof)
            if cs is not None:
                A = float(asub[-1])
                c = float(sub["close"][-1])
                risk = abs(c - cs[1])
                if 0.25 * A <= risk <= 4.0 * A:
                    found.append((3, cs[0], c, cs[1]))
            for si, dirn, entry, sl in found:
                key = (si, dirn)
                n_edge[key] = n_edge.get(key, 0) + 1         # counted before any trade filter, like live
                if fx and forbidden(tc):
                    continue
                A = float(asub[-1])
                buy = dirn == "buy"
                sp = float(sub["spread"][-1])
                fill = entry + (sp if buy else 0.0)
                risk = (fill - sl) if buy else (sl - fill)
                if risk <= 0:
                    continue
                if si == 0 and ((prof.vah - entry) if buy else (entry - prof.val)) / abs(entry - sl) < 1.0:
                    continue                                   # live room rule for re-entries
                j4 = int(np.searchsorted(h4end, tc, side="right")) - 1
                trend = 0 if j4 < 50 else (1 if h4["close"][j4] > e4[j4] else -1)
                out.append(dict(t=tc, si=si, buy=buy, entry=entry, sl=sl, A=A, sp=sp, spread_r=sp / risk,
                                first=n_edge[key] == 1, trend=trend, hour=datetime.fromtimestamp(tc, UTC).hour))
    return out


def outcomes(m1, sig, cost):
    """R and exit time for each of the 24 stop/target/breakeven variants."""
    T = m1["time"]
    n = len(sig)
    R, X = np.full((n, len(VARS)), np.nan), np.zeros((n, len(VARS)), np.int64)
    for i, s in enumerate(sig):
        i0, i1 = int(np.searchsorted(T, s["t"])), int(np.searchsorted(T, s["t"] + HOLD))
        if s["t"] + HOLD > T[-1] or i1 - i0 < 2:
            continue
        w = m1[i0:i1]
        lo, hi, op, cl, sp = w["low"], w["high"], w["open"], w["close"], w["spread"] * cost
        buy = s["buy"]
        fill = s["entry"] + (s["sp"] * cost if buy else 0.0)
        fav_px = hi if buy else lo + sp                       # best exit price reachable each minute
        adv_px = lo if buy else hi + sp

        def first(mask, after=-1):
            idx = np.flatnonzero(mask)
            idx = idx[idx > after]
            return int(idx[0]) if len(idx) else None

        for e in EXTRA:
            stop = s["sl"] - e * s["A"] if buy else s["sl"] + e * s["A"]
            risk = (fill - stop) if buy else (stop - fill)
            if risk <= 0:
                continue
            fav = ((fav_px - fill) if buy else (fill - fav_px)) / risk
            js = first(adv_px <= stop) if buy else first(adv_px >= stop)
            jb = first(fav >= 1.0)
            for tg in TGT:
                jt = first(fav >= tg)
                for be in BE:
                    v = VARS.index((e, tg, be))
                    if js is not None and (jt is None or js <= jt) and (not be or jb is None or js <= jb):
                        px = min(stop, op[js]) if buy else max(stop, op[js] + sp[js])
                        j = js
                    elif be and jb is not None and (jt is None or jt > jb):
                        jbe = first(adv_px <= fill, jb) if buy else first(adv_px >= fill, jb)
                        if jbe is not None and (jt is None or jbe <= jt):
                            px = min(fill, op[jbe]) if buy else max(fill, op[jbe] + sp[jbe])
                            j = jbe
                        elif jt is not None:
                            px, j = (fill + tg * risk) if buy else (fill - tg * risk), jt
                        else:
                            px, j = (cl[-1] if buy else cl[-1] + sp[-1]), len(w) - 1
                    elif jt is not None:
                        px, j = (fill + tg * risk) if buy else (fill - tg * risk), jt
                    else:
                        px, j = (cl[-1] if buy else cl[-1] + sp[-1]), len(w) - 1
                    R[i, v] = ((px - fill) if buy else (fill - px)) / risk
                    X[i, v] = int(w["time"][j]) + 60
    return R, X


def masks(sig):
    sr = np.array([s["spread_r"] for s in sig])
    first = np.array([s["first"] or s["si"] in (1, 2) for s in sig])
    tr = np.array([s["trend"] * (1 if s["buy"] else -1) for s in sig])
    hr = np.array([s["hour"] for s in sig])
    return [np.ones(len(sig), bool), sr < 0.10, first, tr > 0, tr < 0, hr >= 6, (sr < 0.10) & first]


def run(t, si, fm, R, X, set_ids, f, v, a, b):
    """One-at-a-time simulation of one setting on signals with a <= t < b. Returns list of (t, R)."""
    sel = np.flatnonzero((t >= a) & (t < b) & fm[f] & np.isin(si, list(set_ids)) & ~np.isnan(R[:, v]))
    out, free = [], 0
    for i in sel:
        if t[i] < free:
            continue
        out.append((int(t[i]), float(R[i, v])))
        free = X[i, v]
    return out


def stats(rs):
    R = np.array([r for _, r in rs])
    if not len(R):
        return dict(n=0, avg=float("nan"), lo=float("nan"), hi=float("nan"), total=0.0)
    boot = np.random.default_rng(7).choice(R, (4000, len(R))).mean(1)
    return dict(n=len(R), avg=R.mean(), lo=np.percentile(boot, 5), hi=np.percentile(boot, 95), total=R.sum())


def fmt(s):
    return (f"{s['n']:4d} trades, avg {s['avg']:+.3f}R (90% {s['lo']:+.3f}..{s['hi']:+.3f}), total {s['total']:+6.1f}R"
            if s["n"] else "no trades")


def name(c):
    st, f, v = c
    e, tg, be = VARS[v]
    return f"{SETS[st][0]}, {FILTERS[f]}, stop+{e}ATR, {tg}R{', BE@1R' if be else ''}"


if __name__ == "__main__":
    say(__doc__.split("PRE-REGISTRATION")[1].rstrip())
    say("=" * 110)
    data = {"BTC": lambda: (binance_m1("BTCUSDT", 0.000119), False), "ETH": lambda: (binance_m1("ETHUSDT", 0.00043), False),
            "XAU": lambda: (mt5_m1("XAUUSDm"), True), "USDJPY": lambda: (mt5_m1("USDJPYm"), True)}
    pooled, pooled15, live, gap = {k: [] for k in range(4)}, [], [], []
    for symn, get in data.items():
        t0 = time.time()
        m1, fx = get()
        sig = gen_signals(m1, fx)
        R1, X1 = outcomes(m1, sig, 1.0)
        R15, X15 = outcomes(m1, sig, 1.5)
        t = np.array([s["t"] for s in sig])
        si = np.array([s["si"] for s in sig])
        fm = masks(sig)
        say(f"\n{symn}: {len(m1):,} M1 bars, {len(sig)} signals "
            f"({', '.join(f'{SETUPS[k]} {int((si == k).sum())}' for k in range(4))}), {time.time() - t0:.0f}s")
        configs = [(st, f, v) for st in range(len(SETS)) for f in range(len(FILTERS)) for v in range(len(VARS))]
        sym_test = []
        for fi, ((a, b), (c, e)) in enumerate(FOLDS):
            best, best_tr = None, None
            for cf in configs:
                rr = [x for _, x in run(t, si, fm, R1, X1, SETS[cf[0]][1], cf[1], cf[2], a, b)]
                tr = dict(n=len(rr), total=float(np.sum(rr)), avg=float(np.mean(rr)) if rr else 0.0)
                if tr["n"] >= 30 and (best_tr is None or tr["total"] > best_tr["total"]):
                    best, best_tr = cf, tr
            lv = run(t, si, fm, R1, X1, SETS[LIVE[0]][1], LIVE[1], LIVE[2], c, e)
            live += [(fi, x) for x in lv]
            if best is None or best_tr["total"] <= 0 or best_tr["avg"] <= 0:
                say(f"  fold {fi + 1}: no setting profitable in training -> not traded; live settings in the test: {fmt(stats(lv))}")
                continue
            te = run(t, si, fm, R1, X1, SETS[best[0]][1], best[1], best[2], c, e)
            te15 = run(t, si, fm, R15, X15, SETS[best[0]][1], best[1], best[2], c, e)
            pooled[fi] += te
            pooled15.extend(te15)
            sym_test += te
            ts = stats(te)
            gap.append((best_tr["avg"], ts["avg"] if ts["n"] else 0.0, ts["n"]))
            say(f"  fold {fi + 1}: chose [{name(best)}]  training {best_tr['n']} trades avg {best_tr['avg']:+.3f}R"
                f" -> TEST {fmt(ts)} | live settings in the test: {fmt(stats(lv))}")
        say(f"  {symn} all test windows: {fmt(stats(sym_test))}")

    say("\n" + "=" * 110)
    allt = [x for fi in range(4) for x in pooled[fi]]
    P = stats(allt)
    P15 = stats(pooled15)
    say(f"POOLED TEST (optimised each fold): {fmt(P)}")
    for fi in range(4):
        say(f"  test window {fi + 1}: {fmt(stats(pooled[fi]))}")
    say(f"  costs x1.5: {fmt(P15)}")
    say(f"LIVE SETTINGS on the same test windows: {fmt(stats([x for _, x in live]))}")
    w_in = np.mean([g[0] for g in gap]) if gap else float("nan")
    w_out = np.average([g[1] for g in gap], weights=[max(g[2], 1) for g in gap]) if gap else float("nan")
    say(f"optimisation gap: chosen settings averaged {w_in:+.3f}R in training vs {w_out:+.3f}R in the test")
    crit = {"W1 >= 200 test trades": P["n"] >= 200,
            "W2 avg > 0, range above 0": P["n"] > 0 and P["lo"] > 0,
            "W3 >= 3 of 4 windows positive": sum(stats(pooled[fi])["total"] > 0 for fi in range(4)) >= 3,
            "W4 costs x1.5 still positive": P15["n"] > 0 and P15["avg"] > 0}
    say("\nCRITERIA (written before the run)")
    for k, v in crit.items():
        say(f"  {k:32s} {'yes' if v else 'NO'}")
    say(f"  -> {'PASS' if all(crit.values()) else 'FAIL'}")
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print(f"\nsaved {OUT}")
