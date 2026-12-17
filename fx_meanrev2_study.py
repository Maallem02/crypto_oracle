"""FX mean reversion, SECOND test on fresh data (2026-10-23). Output: data/fx_meanrev2_out.txt.

Why: the first test (fx_meanrev_study.py, 2020-2026) FAILED, but its control (all 28 pairs,
no ADF selection) was +0.10R per trade, not proven. A result seen after the fact must be
re-tested on data it never saw: the years BEFORE 10/2017 (the broker's history starts
14/01/2014). One lesson was fixed beforehand: the z-score stop moved with the average and let
losses reach -2.8R, so the stop is now a FIXED price, frozen at entry.

PRE-REGISTRATION (stated to the user before the old data was loaded or looked at)
  Universe: all 28 FX pairs (21 crosses rebuilt from the 7 USD majors), NO selection.
  Rule (daily closes, orders at the next open):
     z = (log price - 60-day mean) / 60-day std
     enter long at z <= -2, short at z >= +2 (skipped if the next open is already past the stop)
     exit when z is back to 0; time stop 60 trading days
     FIXED stop frozen at signal: the price where z was 3.5 that day; exit at the next open after
        a daily close beyond it. 1R = distance from the fill to that stop.
  Costs: today's spreads (measured 20/10/2026) one per round trip + the account's swaps per night.
  Portfolio: 1% risk per trade, at most 6 open, at most 2 on the same currency.
  Fresh period: 14/01/2014 -> 01/10/2017 (halves: 2014-2015 / 2016-2017).
  PASS only if ALL hold on the fresh period:
     Q1 at least 150 trades
     Q2 average R > 0 with the 90% bootstrap range above 0
     Q3 total R positive in BOTH halves
     Q4 average R still > 0 with costs x 1.5
  Information only (where the idea came from, not used to pass): the same rule on 2020-2026.
"""
import json
import os
from collections import defaultdict
from datetime import datetime, timezone

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
UTC = timezone.utc
OUT = os.path.join(HERE, "data", "fx_meanrev2_out.txt")
COSTS = json.load(open(os.path.join(HERE, "data", "fx_costs_20261020.json")))
MAJORS = {"EUR": ("EURUSDm", False), "GBP": ("GBPUSDm", False), "AUD": ("AUDUSDm", False),
          "NZD": ("NZDUSDm", False), "CAD": ("USDCADm", True), "CHF": ("USDCHFm", True), "JPY": ("USDJPYm", True)}
L, Z_IN, Z_STOP, T_MAX, MAX_OPEN, MAX_PER_CCY, RISK = 60, 2.0, 3.5, 60, 6, 2, 0.01
lines = []


def say(s=""):
    print(s)
    lines.append(s)


def ts(y, m=1, d=1):
    return int(datetime(y, m, d, tzinfo=UTC).timestamp())


raw = {c: np.load(os.path.join(HERE, "data", "fx_d1_old", f + ".npy")) for c, (f, _) in MAJORS.items()}
common = sorted(set.intersection(*(set(int(t) for t in d["time"]) for d in raw.values())))
T = np.array(common, dtype=np.int64)
usd = {"USD": (np.ones(len(T)), np.ones(len(T)))}
for c, (f, inv) in MAJORS.items():
    d = raw[c]
    idx = {int(t): i for i, t in enumerate(d["time"])}
    o = np.array([float(d["open"][idx[t]]) for t in common])
    cl = np.array([float(d["close"][idx[t]]) for t in common])
    usd[c] = (1 / o, 1 / cl) if inv else (o, cl)
PAIRS = {n: dict(a=n[:3], b=n[3:6], o=usd[n[:3]][0] / usd[n[3:6]][0], c=usd[n[:3]][1] / usd[n[3:6]][1]) for n in COSTS}
LOGC = {n: np.log(p["c"]) for n, p in PAIRS.items()}
LOGO = {n: np.log(p["o"]) for n, p in PAIRS.items()}
MEAN, STD = {}, {}
for n, x in LOGC.items():
    mu, sd = np.full(len(x), np.nan), np.full(len(x), np.nan)
    for k in range(L - 1, len(x)):
        w = x[k - L + 1:k + 1]
        mu[k], sd[k] = w.mean(), w.std(ddof=1)
    MEAN[n], STD[n] = mu, sd


def costs(name, mult):
    k = COSTS[name]
    return (k["spread_pct"] / 100 * mult,
            max(0.0, -k["swap_long_pts"]) * k["point"] / k["price"] * mult,
            max(0.0, -k["swap_short_pts"]) * k["point"] / k["price"] * mult)


def run(t_from, t_to, cost_mult=1.0):
    k0 = max(L, int(np.searchsorted(T, t_from)))
    k_end = int(np.searchsorted(T, t_to)) - 1                 # last bar inside the period
    trades, open_ = [], {}
    for k in range(k0, k_end):
        for n in list(open_):
            p = open_[n]
            x, z = LOGC[n][k], (LOGC[n][k] - MEAN[n][k]) / STD[n][k]
            why = None
            if (p["dir"] == 1 and x <= p["stop"]) or (p["dir"] == -1 and x >= p["stop"]):
                why = "stop"
            elif (p["dir"] == 1 and z >= 0) or (p["dir"] == -1 and z <= 0):
                why = "mean"
            elif k - p["k_in"] >= T_MAX:
                why = "time"
            if why:
                sp, swl, sws = costs(n, cost_mult)
                nights = (int(T[k + 1]) - int(T[p["k_fill"]])) / 86400
                net = p["dir"] * (LOGO[n][k + 1] - p["x_in"]) - sp - (swl if p["dir"] == 1 else sws) * nights
                trades.append(dict(pair=n, t0=int(T[p["k_fill"]]), t1=int(T[k + 1]), R=net / p["risk"], why=why))
                del open_[n]
        for n in PAIRS:
            if n in open_ or np.isnan(STD[n][k]) or STD[n][k] <= 0:
                continue
            z = (LOGC[n][k] - MEAN[n][k]) / STD[n][k]
            d = 1 if z <= -Z_IN else (-1 if z >= Z_IN else 0)
            if not d:
                continue
            ccy = [PAIRS[x]["a"] for x in open_] + [PAIRS[x]["b"] for x in open_]
            if (len(open_) >= MAX_OPEN or ccy.count(PAIRS[n]["a"]) >= MAX_PER_CCY
                    or ccy.count(PAIRS[n]["b"]) >= MAX_PER_CCY):
                continue
            stop = MEAN[n][k] - d * Z_STOP * STD[n][k]             # frozen price (log) where z was 3.5
            fill = LOGO[n][k + 1]
            risk = d * (fill - stop)
            if risk <= 0:                                           # next open already past the stop
                continue
            open_[n] = dict(dir=d, k_in=k, k_fill=k + 1, x_in=fill, stop=stop, risk=risk)
    return trades


def summary(trades, label):
    R = np.array([t["R"] for t in trades])
    if not len(R):
        say(f"  {label}: no trades")
        return None
    boot = np.random.default_rng(7).choice(R, (4000, len(R))).mean(1)
    w, l = R[R > 0], R[R <= 0]
    payoff = w.mean() / -l.mean() if len(w) and len(l) and l.mean() < 0 else float("nan")
    say(f"  {label}: {len(R)} trades, avg {R.mean():+.3f}R (90% range {np.percentile(boot, 5):+.3f}.."
        f"{np.percentile(boot, 95):+.3f}), total {R.sum():+.1f}R, win rate {100 * len(w) / len(R):.0f}% vs "
        f"{100 / (1 + payoff):.0f}% needed, avg win {w.mean() if len(w) else 0:+.2f}R, avg loss {l.mean() if len(l) else 0:+.2f}R, "
        f"worst {R.min():+.2f}R")
    return dict(n=len(R), avg=R.mean(), lo=np.percentile(boot, 5), total=R.sum())


say(__doc__.split("PRE-REGISTRATION")[1].split('"""')[0].rstrip())
say("=" * 110)
F0, F1, MID = ts(2014, 1, 14), ts(2017, 10, 2), ts(2016)
say(f"data: {len(T)} common daily bars {datetime.fromtimestamp(int(T[0]), UTC):%d/%m/%Y} -> "
    f"{datetime.fromtimestamp(int(T[-1]), UTC):%d/%m/%Y}")
fresh = run(F0, F1)
say("\nFRESH PERIOD 2014 -> 09/2017 (never used before)")
main = summary(fresh, "all 28 pairs, costs x1.0")
h1 = summary([t for t in fresh if t["t0"] < MID], "  2014-2015")
h2 = summary([t for t in fresh if t["t0"] >= MID], "  2016-2017")
c15 = summary(run(F0, F1, 1.5), "all 28 pairs, costs x1.5")
say("  by exit:")
for why in ("mean", "stop", "time"):
    summary([t for t in fresh if t["why"] == why], f"    {why}")
byp = defaultdict(list)
for t in fresh:
    byp[t["pair"]].append(t["R"])
say("  by pair (information only): " + ", ".join(f"{n[:-1]} {sum(r):+.1f}R/{len(r)}" for n, r in
                                                   sorted(byp.items(), key=lambda kv: -sum(kv[1]))))
eq, peak, dd = 1.0, 1.0, 0.0
for t in sorted(fresh, key=lambda t: t["t1"]):
    eq *= 1 + RISK * t["R"]
    peak = max(peak, eq)
    dd = min(dd, eq / peak - 1)
say(f"  1% risk per trade: equity x{eq:.3f}, worst drop {100 * dd:.1f}%")
say("\nINFORMATION ONLY: same rule on 2020 -> 2026 (where the idea came from)")
summary(run(ts(2020), int(T[-1]) + 1), "all 28 pairs, costs x1.0")
say("\nCRITERIA (written before the run)")
crit = {"Q1 >= 150 trades": main is not None and main["n"] >= 150,
        "Q2 avg > 0, range above 0": main is not None and main["lo"] > 0,
        "Q3 both halves positive": bool(h1 and h2 and h1["total"] > 0 and h2["total"] > 0),
        "Q4 costs x1.5 still positive": c15 is not None and c15["avg"] > 0}
for k, v in crit.items():
    say(f"  {k:30s} {'yes' if v else 'NO'}")
say(f"  -> {'PASS' if all(crit.values()) else 'FAIL'}")
with open(OUT, "w", encoding="utf-8") as fh:
    fh.write("\n".join(lines) + "\n")
print(f"\nsaved {OUT}")
