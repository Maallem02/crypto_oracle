"""FX spread mean-reversion — pre-registered test (2026-10-20, user: a new bot based on
math, from the two videos: cointegration / stationarity, expectancy after costs,
variance, small risk). Output: data/fx_meanrev_out.txt. Read-only, no download.

PRE-REGISTRATION (fixed before any result was seen)
  Universe: the 28 FX pairs of the account (7 USD majors + 21 crosses rebuilt from the
     majors), Exness daily closes 10/2017 -> 10/2026 (data/multi_d1).
  Selection, every 1 January 2020..2026, on the PREVIOUS 2 calendar years only:
     ADF test on the log price (constant, 5 lags), t < -2.86 (5% level), AND half-life of
     mean reversion (AR(1)) between 5 and 60 trading days. Selected pairs are traded in
     that year only (an open trade may finish in January).
  Rule (daily closes, orders at the next day's open):
     z = (log price - 60-day mean) / 60-day std
     enter long at z <= -2, short at z >= +2; exit at z back to 0;
     stop at |z| >= 3.5 (against); time stop after 3 x half-life trading days.
     1R = 1.5 x the 60-day std at entry (distance from z=2 to z=3.5).
  Costs: the spread measured on 20/10/2026 (one per round trip) + the account's swap for
     every night held (negative swaps only; positive carry ignored).
  Portfolio: 1% risk per trade, at most 6 trades open, at most 2 on the same currency.
  PASS only if ALL hold:
     P1 at least 100 out-of-sample trades (2020-01 -> 2026-10)
     P2 average R per trade after costs > 0 with the 90% bootstrap range above 0
     P3 total R positive in BOTH 2020-2022 and 2023-2026
     P4 average R still > 0 with costs x 1.5
     P5 monthly correlation with Daily Trend (BTC + ETH trades) below 0.3
  Control (information only, NOT a candidate): the same rule on all 28 pairs without the
     ADF selection - does the selection add anything?
"""
import json
import os
import sys
from collections import defaultdict
from datetime import datetime, timezone

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from features.daily_trend.audit import reference_trades

UTC = timezone.utc
OUT = os.path.join(HERE, "data", "fx_meanrev_out.txt")
COSTS = json.load(open(os.path.join(HERE, "data", "fx_costs_20261020.json")))
MAJORS = {"EUR": ("EURUSDm", False), "GBP": ("GBPUSDm", False), "AUD": ("AUDUSDm", False),
          "NZD": ("NZDUSDm", False), "CAD": ("USDCADm", True), "CHF": ("USDCHFm", True), "JPY": ("USDJPYm", True)}
L, Z_IN, Z_STOP, ADF_CRIT, LAGS = 60, 2.0, 3.5, -2.86, 5
HL_MIN, HL_MAX, MAX_OPEN, MAX_PER_CCY, RISK = 5, 60, 6, 2, 0.01
lines = []


def say(s=""):
    print(s)
    lines.append(s)


def ts(y, m=1, d=1):
    return int(datetime(y, m, d, tzinfo=UTC).timestamp())


# ── data: USD value of each currency at every common daily bar ───────────────
raw = {c: np.load(os.path.join(HERE, "data", "multi_d1", f)) for c, (f, _) in
       {c: (f + ".npy", inv) for c, (f, inv) in MAJORS.items()}.items()}
common = sorted(set.intersection(*(set(int(t) for t in d["time"]) for d in raw.values())))
T = np.array(common, dtype=np.int64)
usd = {"USD": (np.ones(len(T)), np.ones(len(T)))}
for c, (f, inv) in MAJORS.items():
    d = raw[c]
    idx = {int(t): i for i, t in enumerate(d["time"])}
    o = np.array([float(d["open"][idx[t]]) for t in common])
    cl = np.array([float(d["close"][idx[t]]) for t in common])
    usd[c] = (1 / o, 1 / cl) if inv else (o, cl)
PAIRS = {}
for name in COSTS:
    a, b = name[:3], name[3:6]
    PAIRS[name] = dict(a=a, b=b, o=usd[a][0] / usd[b][0], c=usd[a][1] / usd[b][1])


def adf_t(x, lags=LAGS):
    dx = np.diff(x)
    y = dx[lags:]
    cols = [np.ones(len(y)), x[lags:-1]] + [dx[lags - i:len(dx) - i] for i in range(1, lags + 1)]
    X = np.column_stack(cols)
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    res = y - X @ beta
    s2 = res @ res / (len(y) - X.shape[1])
    return beta[1] / np.sqrt(s2 * np.linalg.inv(X.T @ X)[1, 1])


def half_life(x):
    dx = np.diff(x)
    X = np.column_stack([np.ones(len(dx)), x[:-1]])
    b = np.linalg.lstsq(X, dx, rcond=None)[0][1]
    return -np.log(2) / np.log(1 + b) if -1 < b < 0 else np.inf


# self-test of the ADF code: random walks must be "stationary" only ~5% of the time
rng = np.random.default_rng(0)
rw = np.mean([adf_t(np.cumsum(rng.normal(size=504))) < ADF_CRIT for _ in range(1000)])
ou = []
for _ in range(300):
    x = np.zeros(504)
    for k in range(1, 504):
        x[k] = 0.9 * x[k - 1] + rng.normal()
    ou.append(adf_t(x) < ADF_CRIT)
say(__doc__.split("PRE-REGISTRATION")[1].split('"""')[0].rstrip())
say("=" * 110)
say(f"ADF self-test: random walks flagged stationary {100 * rw:.1f}% of the time (should be ~5%); "
    f"a truly mean-reverting series {100 * np.mean(ou):.0f}% (should be high)")


def costs(name, mult=1.0):
    k = COSTS[name]
    sp = k["spread_pct"] / 100 * mult
    swl = max(0.0, -k["swap_long_pts"]) * k["point"] / k["price"] * mult
    sws = max(0.0, -k["swap_short_pts"]) * k["point"] / k["price"] * mult
    return sp, swl, sws


def select(year):
    lo, hi = ts(year - 2), ts(year)
    m = (T >= lo) & (T < hi)
    out = {}
    for name, p in PAIRS.items():
        x = np.log(p["c"][m])
        if len(x) < 300:
            continue
        t_stat, hl = adf_t(x), half_life(x)
        if t_stat < ADF_CRIT and HL_MIN <= hl <= HL_MAX:
            out[name] = hl
    return out


def run(cost_mult=1.0, use_selection=True):
    years = list(range(2020, 2027))
    sel = {y: (select(y) if use_selection else {n: 20.0 for n in PAIRS}) for y in years}
    logc = {n: np.log(p["c"]) for n, p in PAIRS.items()}
    logo = {n: np.log(p["o"]) for n, p in PAIRS.items()}
    mean = {}
    std = {}
    for n, x in logc.items():
        mu = np.full(len(x), np.nan)
        sd = np.full(len(x), np.nan)
        for k in range(L - 1, len(x)):
            w = x[k - L + 1:k + 1]
            mu[k], sd[k] = w.mean(), w.std(ddof=1)
        mean[n], std[n] = mu, sd
    trades, open_ = [], {}
    start_k = int(np.searchsorted(T, ts(2020)))
    for k in range(start_k, len(T) - 1):
        year = datetime.fromtimestamp(int(T[k]), UTC).year
        # exits first (decided at close k, executed at the open of k+1)
        for n in list(open_):
            p = open_[n]
            z = (logc[n][k] - mean[n][k]) / std[n][k]
            held = k - p["k_in"]
            why = None
            if (p["dir"] == 1 and z >= 0) or (p["dir"] == -1 and z <= 0):
                why = "mean"
            elif (p["dir"] == 1 and z <= -Z_STOP) or (p["dir"] == -1 and z >= Z_STOP):
                why = "stop"
            elif held >= 3 * p["hl"]:
                why = "time"
            if why:
                sp, swl, sws = costs(n, cost_mult)
                nights = (int(T[k + 1]) - int(T[p["k_fill"]])) / 86400
                gross = p["dir"] * (logo[n][k + 1] - p["x_in"])
                net = gross - sp - (swl if p["dir"] == 1 else sws) * nights
                trades.append(dict(pair=n, dir=p["dir"], t0=int(T[p["k_fill"]]), t1=int(T[k + 1]),
                                   R=net / p["risk"], why=why, nights=nights))
                del open_[n]
        # entries (selected pairs of this year only)
        for n, hl in sel.get(year, {}).items():
            if n in open_ or np.isnan(std[n][k]) or std[n][k] <= 0:
                continue
            z = (logc[n][k] - mean[n][k]) / std[n][k]
            d = 1 if z <= -Z_IN else (-1 if z >= Z_IN else 0)
            if not d:
                continue
            ccy = [PAIRS[x]["a"] for x in open_] + [PAIRS[x]["b"] for x in open_]
            a, b = PAIRS[n]["a"], PAIRS[n]["b"]
            if len(open_) >= MAX_OPEN or ccy.count(a) >= MAX_PER_CCY or ccy.count(b) >= MAX_PER_CCY:
                continue
            open_[n] = dict(dir=d, k_in=k, k_fill=k + 1, x_in=logo[n][k + 1],
                            risk=(Z_STOP - Z_IN) * std[n][k], hl=hl)      # 1R = 1.5 std (z 2 -> 3.5)
    return trades, sel


def summary(trades, label):
    R = np.array([t["R"] for t in trades])
    if not len(R):
        say(f"  {label}: no trades")
        return None
    boot = np.random.default_rng(5).choice(R, (4000, len(R))).mean(1)
    w, l = R[R > 0], R[R <= 0]
    payoff = (w.mean() / -l.mean()) if len(w) and len(l) and l.mean() < 0 else float("nan")
    be = 100 / (1 + payoff) if payoff == payoff else float("nan")
    say(f"  {label}: {len(R)} trades, avg {R.mean():+.3f}R (90% range {np.percentile(boot, 5):+.3f}..{np.percentile(boot, 95):+.3f}), "
        f"total {R.sum():+.1f}R, win rate {100 * len(w) / len(R):.0f}% vs {be:.0f}% needed (avg win {w.mean() if len(w) else 0:+.2f}R, "
        f"avg loss {l.mean() if len(l) else 0:+.2f}R)")
    return dict(n=len(R), avg=R.mean(), lo=np.percentile(boot, 5), total=R.sum())


trades, sel = run()
say("\nPAIRS SELECTED EACH YEAR (ADF t < -2.86 and half-life 5-60 days on the previous 2 years)")
for y, s in sel.items():
    say(f"  {y}: " + (", ".join(f"{n[:-1]} ({hl:.0f}d)" for n, hl in sorted(s.items())) if s else "none"))
say("\nRESULTS (out of sample, costs included)")
main = summary(trades, "selected pairs, costs x1.0")
half = ts(2023)
h1 = summary([t for t in trades if t["t0"] < half], "  2020-2022")
h2 = summary([t for t in trades if t["t0"] >= half], "  2023-2026")
t15, _ = run(cost_mult=1.5)
c15 = summary(t15, "selected pairs, costs x1.5")
ctrl, _ = run(use_selection=False)
say("")
summary(ctrl, "CONTROL: all 28 pairs, no ADF selection")
say("\nBY EXIT")
for why in ("mean", "stop", "time"):
    summary([t for t in trades if t["why"] == why], f"  {why}")
say("\nBY PAIR (information only)")
byp = defaultdict(list)
for t in trades:
    byp[t["pair"]].append(t["R"])
for n, r in sorted(byp.items(), key=lambda kv: -sum(kv[1])):
    say(f"  {n[:-1]:7s} {len(r):3d} trades  {sum(r):+6.2f}R")
# equity at 1% risk per trade (closed trades) and drawdown
eq, peak, dd = 1.0, 1.0, 0.0
for t in sorted(trades, key=lambda t: t["t1"]):
    eq *= 1 + RISK * t["R"]
    peak = max(peak, eq)
    dd = min(dd, eq / peak - 1)
say(f"\n1% risk per trade: equity x{eq:.3f} over {(int(T[-1]) - ts(2020)) / 3.15576e7:.1f} years, worst drop {100 * dd:.1f}%")
# correlation with Daily Trend (monthly R)
dt = []
for c in ("BTC", "ETH"):
    b = np.load(os.path.join(HERE, "data", f"binance_d1_{c}USDT.npy"))
    dt += [t for t in reference_trades(b, 0.002, 0.0) if t["t0"] >= ts(2020)]


def monthly(ts_r):
    m = defaultdict(float)
    for t1, r in ts_r:
        d = datetime.fromtimestamp(int(t1), UTC)
        m[(d.year, d.month)] += r
    return m


mf = monthly([(t["t1"], t["R"]) for t in trades])
md = monthly([(t["t1"], t["R"]) for t in dt])
months = sorted(set(mf) | set(md))
corr = float(np.corrcoef([mf.get(m, 0) for m in months], [md.get(m, 0) for m in months])[0, 1]) if months else float("nan")
say(f"monthly correlation with Daily Trend: {corr:+.2f}")
say("\nCRITERIA (written before the run)")
crit = {
    "P1 >= 100 trades": main is not None and main["n"] >= 100,
    "P2 avg > 0, range above 0": main is not None and main["lo"] > 0,
    "P3 both halves positive": h1 is not None and h2 is not None and h1["total"] > 0 and h2["total"] > 0,
    "P4 costs x1.5 still positive": c15 is not None and c15["avg"] > 0,
    "P5 correlation with DT < 0.3": corr == corr and corr < 0.3,
}
for k, v in crit.items():
    say(f"  {k:32s} {'yes' if v else 'NO'}")
say(f"  -> {'PASS' if all(crit.values()) else 'FAIL'}")
with open(OUT, "w", encoding="utf-8") as fh:
    fh.write("\n".join(lines) + "\n")
print(f"\nsaved {OUT}")
