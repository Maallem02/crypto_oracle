"""INTRADAY PREDICTABILITY SCAN - stage 1 of 3 (2026-10-28). Read-only. Output: data/intraday_scan_s1_out.txt.

Goal (the user, 28/10/2026): a scalping bot built on statistics, not on chart patterns.
Method used by quant desks: first MEASURE whether short-term moves are predictable at all,
how much (in basis points, bps = 0.01%), and whether it is stable, BEFORE writing a strategy.
Cost to beat: Exness BTC spread ~0.0119% = 1.19 bps per round trip.

PROTOCOL (all three stages written before any result was computed)
  Data     Binance BTCUSDT 1m 09/2019 -> 10/2026 (data/binance_1m_2019 + data/binance_1m), on a full
           minute grid (missing minutes: price carried, volume 0).
  Stage 1  DISCOVERY 01/10/2019 -> 31/12/2022 only (this script). Later data is not used here.
  Stage 2  VALIDATION 2023-2024: only promoted signals, turned into trading rules, net of costs.
  Stage 3  FINAL TEST 2025 -> 10/2026 BTC, plus ETH and gold where the signal exists; run ONCE.

  Signals (all from data up to the minute's close; sigma = std of 1-min log returns, last 24 h):
    mom_k     past return over k = 1, 5, 15, 60, 240 min, in sigma*sqrt(k)   (momentum / reversal)
    ofi_k     taker-buy imbalance (2*takerbuy - volume)/volume over k = 5, 15, 60 min (order flow)
    volshock  log(15-min volume / its 24-h average) x sign of the 15-min return   (volume shocks)
    vwap      distance from today's VWAP (since 00:00 UTC) in sigma*sqrt(minutes)  (needs >= 30 min)
  Targets: forward log return over h = 5, 15, 60 minutes from the minute's close, in bps.
  Measures (discovery period):
    deciles of each signal; EDGE = half the spread between the top and bottom decile's mean forward
    return, signed in the profitable direction (= gross bps per trade of "long one extreme, short
    the other"); same per calendar year 2020, 2021, 2022 with the discovery cut-offs;
    monthly rank correlation (IC) between signal and forward return -> t = mean / (sd / sqrt(months)).
  PROMOTION to stage 2 (all required):
    P1 EDGE >= 2 x cost = 2.4 bps
    P2 same direction in each of 2020, 2021 and 2022, each year's edge >= 1.2 bps
    P3 |monthly IC t| >= 3
  Seasonality, same rule: mean return of each UTC hour (hh:00 -> hh+1:00, one per day) and of the
    30 minutes before each funding time (00/08/16 UTC) split by the sign of the last funding rate:
    promoted if |mean| >= 2.4 bps, same sign in 2020/2021/2022 (each >= 1.2 bps), |t over days| >= 3.
"""
import json
import os
import sys
from datetime import datetime, timezone

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vp_long_history_study as VLH

UTC = timezone.utc
OUT = os.path.join(HERE, "data", "intraday_scan_s1_out.txt")
COST = 1.19
D0, D1 = datetime(2019, 10, 1, tzinfo=UTC).timestamp(), datetime(2023, 1, 1, tzinfo=UTC).timestamp()
YEARS = (2020, 2021, 2022)
H = (5, 15, 60)
lines = []


def say(s=""):
    print(s, flush=True)
    lines.append(s)


def grid_btc():
    parts = []
    for sub in ("binance_1m_2019", "binance_1m"):
        VLH.DATA = os.path.join(HERE, "data", sub)
        parts.append(VLH.load("BTCUSDT"))
    a = np.concatenate(parts)
    _, i = np.unique(a["time"], return_index=True)
    a = a[i]
    t0, t1 = int(a["time"][0]), int(a["time"][-1])
    T = np.arange(t0, t1 + 60, 60, dtype=np.int64)
    pos = ((a["time"] - t0) // 60).astype(np.int64)
    C = np.full(len(T), np.nan)
    V = np.zeros(len(T))
    B = np.zeros(len(T))
    C[pos], V[pos], B[pos] = a["close"], a["vol"], a["taker"]
    for k in range(1, len(C)):                     # carry the price over missing minutes
        if np.isnan(C[k]):
            C[k] = C[k - 1]
    return T, C, V, B, len(a)


def roll_sum(x, k):
    c = np.concatenate(([0.0], np.cumsum(x)))
    out = np.full(len(x), np.nan)
    out[k - 1:] = c[k:] - c[:-k]
    return out


def lag(x, k):
    out = np.full(len(x), np.nan)
    out[k:] = x[:-k]
    return out


def lead(x, k):
    out = np.full(len(x), np.nan)
    out[:-k] = x[k:]
    return out


def ranks(x):
    r = np.empty(len(x))
    r[np.argsort(x, kind="stable")] = np.arange(len(x))
    return r


if __name__ == "__main__":
    say(__doc__.split("PROTOCOL")[1].rstrip())
    say("=" * 110)
    T, C, V, B, n_real = grid_btc()
    L = np.log(C)
    r1 = np.r_[np.nan, np.diff(L)]
    r1z = np.nan_to_num(r1)
    s1, s2 = roll_sum(r1z, 1440), roll_sum(r1z ** 2, 1440)
    sigma = np.sqrt(np.maximum(s2 / 1440 - (s1 / 1440) ** 2, 1e-12))
    feats = {}
    for k in (1, 5, 15, 60, 240):
        feats[f"mom_{k}"] = (L - lag(L, k)) / (sigma * np.sqrt(k))
    for k in (5, 15, 60):
        vk, bk = roll_sum(V, k), roll_sum(B, k)
        feats[f"ofi_{k}"] = np.where(vk > 0, (2 * bk - vk) / np.where(vk > 0, vk, 1), np.nan)
    v15, v1440 = roll_sum(V, 15), roll_sum(V, 1440)
    feats["volshock"] = np.log((v15 + 1e-9) / (v1440 / 96 + 1e-9)) * np.sign(L - lag(L, 15))
    day = T // 86400
    mod = (T % 86400) // 60                                      # minute of the UTC day
    pv = C * V
    starts = np.r_[0, np.flatnonzero(np.diff(day)) + 1]
    cpv, cv = np.zeros(len(T)), np.zeros(len(T))
    for a, b in zip(starts, np.r_[starts[1:], len(T)]):
        cpv[a:b], cv[a:b] = np.cumsum(pv[a:b]), np.cumsum(V[a:b])
    vwap = np.where(cv > 0, cpv / np.where(cv > 0, cv, 1), np.nan)
    feats["vwap"] = np.where(mod >= 30, (C - vwap) / (vwap * sigma * np.sqrt(mod + 1)), np.nan)
    fwd = {h: (lead(L, h) - L) * 1e4 for h in H}
    disc = (T >= D0) & (T < D1)
    dt64 = T.astype("datetime64[s]")
    yr = dt64.astype("datetime64[Y]").astype(int) + 1970
    mon = dt64.astype("datetime64[M]").astype(int)
    say(f"BTC: {n_real:,} real minutes, grid {len(T):,}; discovery minutes {int(disc.sum()):,}")

    say(f"\nSIGNALS (discovery 10/2019-12/2022). EDGE = gross bps per trade at the extreme deciles; cost {COST} bps")
    say(f"  {'signal':10s} {'h':>3s}  {'EDGE':>6s} {'dir':>5s}  {'2020':>6s} {'2021':>6s} {'2022':>6s}  {'IC t':>6s}  promoted")
    promoted = []
    for name, x in feats.items():
        for h in H:
            y = fwd[h]
            m = disc & ~np.isnan(x) & ~np.isnan(y)
            xs, ys = x[m], y[m]
            lo, hi = np.percentile(xs, [10, 90])
            top, bot = ys[xs >= hi].mean(), ys[xs <= lo].mean()
            d = 1.0 if top >= bot else -1.0
            edge = d * (top - bot) / 2
            per_year = []
            for Y in YEARS:
                mm = yr[m] == Y
                xy, yy = xs[mm], ys[mm]
                per_year.append(d * (yy[xy >= hi].mean() - yy[xy <= lo].mean()) / 2)
            ics = []
            mon_m = mon[m]
            for mo in np.unique(mon_m):
                k = mon_m == mo
                if k.sum() > 1000:
                    ics.append(np.corrcoef(ranks(xs[k]), ranks(ys[k]))[0, 1])
            ics = np.array(ics)
            t_ic = ics.mean() / (ics.std(ddof=1) / np.sqrt(len(ics)))
            ok = edge >= 2 * COST and all(e >= COST for e in per_year) and abs(t_ic) >= 3
            if ok:
                promoted.append((name, h, d, edge))
            say(f"  {name:10s} {h:3d}  {edge:+6.2f} {'long top' if d > 0 else 'fade top':>9s}"
                f" {per_year[0]:+6.2f} {per_year[1]:+6.2f} {per_year[2]:+6.2f}  {t_ic:+6.1f}  {'YES' if ok else ''}")

    say("\nSEASONALITY: mean return of each UTC hour (one observation per day), bps")
    hours_prom = []
    for hh in range(24):
        idx = np.flatnonzero(disc & (mod == hh * 60))
        idx = idx[idx + 60 < len(L)]
        r = (L[idx + 60] - L[idx]) * 1e4
        ys = yr[idx]
        mean, t = r.mean(), r.mean() / (r.std(ddof=1) / np.sqrt(len(r)))
        py = [r[ys == Y].mean() for Y in YEARS]
        ok = abs(mean) >= 2 * COST and all(np.sign(p) == np.sign(mean) and abs(p) >= COST for p in py) and abs(t) >= 3
        if ok:
            hours_prom.append((hh, mean))
        say(f"  {hh:02d}:00  {mean:+6.2f}  ({py[0]:+6.2f} {py[1]:+6.2f} {py[2]:+6.2f})  t {t:+5.1f}  {'YES' if ok else ''}")

    say("\nFUNDING TIME: return of the 30 minutes before 00/08/16 UTC, by the sign of the last funding rate, bps")
    fr = json.load(open(os.path.join(HERE, "data", "funding", "BTCUSDT_funding.json")))
    ft = np.array([int(e["fundingTime"]) // 1000 for e in fr])
    fv = np.array([float(e["fundingRate"]) for e in fr])
    fund_prom = []
    for sgn, label in ((1, "funding > 0 (longs pay)"), (-1, "funding < 0 (shorts pay)")):
        idx = np.flatnonzero(disc & np.isin(mod, (450, 930, 1410)))     # 07:30, 15:30, 23:30
        j = np.searchsorted(ft, T[idx], side="right") - 1
        keep = (j >= 0) & (np.sign(fv[np.maximum(j, 0)]) == sgn) & (idx + 30 < len(L))
        idx = idx[keep]
        r = (L[idx + 30] - L[idx]) * 1e4
        ys = yr[idx]
        mean, t = r.mean(), r.mean() / (r.std(ddof=1) / np.sqrt(len(r)))
        py = [r[ys == Y].mean() if (ys == Y).any() else np.nan for Y in YEARS]
        ok = abs(mean) >= 2 * COST and all(np.sign(p) == np.sign(mean) and abs(p) >= COST for p in py) and abs(t) >= 3
        if ok:
            fund_prom.append((sgn, mean))
        say(f"  {label:26s} n={len(r):5d}  {mean:+6.2f}  ({py[0]:+6.2f} {py[1]:+6.2f} {py[2]:+6.2f})  t {t:+5.1f}  {'YES' if ok else ''}")

    say("\nPROMOTED TO STAGE 2: "
        + (", ".join(f"{n} h={h} ({'long top' if d > 0 else 'fade top'}, {e:+.1f} bps)" for n, h, d, e in promoted) or "no signal")
        + ("; hours " + ", ".join(f"{h:02d}:00 {m:+.1f}" for h, m in hours_prom) if hours_prom else "")
        + ("; funding " + ", ".join(f"{'+' if s > 0 else '-'} {m:+.1f}" for s, m in fund_prom) if fund_prom else ""))
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print(f"\nsaved {OUT}")
