"""INTRADAY MOMENTUM ("noise area" breakout) on Exness gold and US indices - pre-registered (2026-10-29).
Output: data/intraday_momentum_out.txt. Data: data/intraday_mom (intraday_mom_load.py, Exness demo M1). Read-only.

Source: Zarattini, Aziz, Barbon, "Beat the Market: An Effective Intraday Momentum Strategy for S&P500
ETF (SPY)", Swiss Finance Institute RP 24-97 (first version 10/05/2024): SPY 2007-04/2024, +19.6%/yr,
Sharpe 1.33. Mechanism (Baltussen, Da, Lammers, Martens, JFE 2021): option dealers' hedging pushes the
price further in the direction of the day's move. The user wants trades every day, held for hours, flat
every evening (weekly withdrawals).

DATA LIMITS (found before the test): Dukascopy's free feed now answers "Too Many Requests" and moved its
history to a paid AWS bucket, so no long index history is available. Exness has GOLD M1 from 01/2017
(main test) but its US index CFDs only from 21/09/2025 (13 months: a first look, NO verdict).

PRE-REGISTRATION (written before any result was computed)
  Rules = the paper's final version, nothing tuned (times are New York time, summer/winter handled):
    Day open O = open of the first session minute; previous close PC = last session close of the day before.
    move(day, minute k) = |price at k / O - 1|; sigma(k) = average move at the same minute k over the
      previous 14 session days.
    UpperBound(k) = max(O, PC) x (1 + sigma(k));  LowerBound(k) = min(O, PC) x (1 - sigma(k)).
    VWAP from the session start (tick volume as weight; Exness has no real volume).
    Every 30 minutes from 30 min after the open: long if price > max(UpperBound, VWAP), short if
      price < min(LowerBound, VWAP), otherwise flat (= enter on a band break, trailing stop at the
      band or VWAP, reverse on the opposite break). Orders at the open of that minute.
    Everything closed at the session close. Never held overnight -> no swap.
    Size: exposure = min(4, 2% / daily volatility) x equity, daily volatility = std of the last 14
      session-close-to-close returns; fixed for the day.
  Sessions: GOLD 08:20-13:30 New York (COMEX day session, settlement 13:30; checks 08:50 ... 13:20).
            US500 / USTEC / US30: 09:30-16:00 (the paper's; checks 10:00 ... 15:30).
  A day is used only if >= 95% of its session minutes have a bar and the first minute exists
    (holidays / half days drop out); lookbacks use the previous valid days.
  Costs: Exness's own spread on the M1 bar of each order x 1.5, paid half per side.
  GOLD PASSES only if ALL hold (2017-01 -> 2026-10; halves 2017-2021 / 2022-2026; Sharpe on daily returns x sqrt(252)):
    G1 average daily net return > 0, 90% range (bootstrap of days) above 0
    G2 Sharpe >= 0.8, full period
    G3 Sharpe >= 0.5 in EACH half
    G4 after publication (10/05/2024 -> now): total net return > 0
    G5 costs x3 (instead of x1.5): Sharpe still > 0
    G6 neighbours all positive with Sharpe >= 50% of the main: lookback 10 days, lookback 30 days,
       band x0.8, band x1.2, session 09:30-16:00
  Reported for information (not criteria): winning weeks / months, worst week / month, trades per day,
    average trade, the 1x version without volatility sizing, minimum account size at Exness lots;
    the three indices on their 13 months (and gold on the same 13 months for comparison).
"""
import os
from datetime import datetime, timezone

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data", "intraday_mom")
OUT = os.path.join(HERE, "data", "intraday_momentum_out.txt")
UTC = timezone.utc
GOLD_S, EQ_S = (8 * 60 + 20, 310), (9 * 60 + 30, 390)          # (open minute of the day, length in minutes)
HALF, PUB = pd.Timestamp("2022-01-01"), pd.Timestamp("2024-05-10")
lines = []


def say(s=""):
    print(s, flush=True)
    lines.append(s)


def sessions(sym, sess):
    """Day x minute matrices of one session (New York time), valid days only."""
    a = np.load(os.path.join(DATA, sym + ".npy"))
    t = pd.to_datetime(a["time"], unit="s", utc=True).tz_convert("America/New_York").tz_localize(None)
    mod = (t.hour * 60 + t.minute).values
    o0, L = sess
    sel = (mod >= o0) & (mod < o0 + L) & (t.dayofweek.values < 5)
    k = mod[sel] - o0
    day = t.values[sel].astype("datetime64[D]")
    days, di = np.unique(day, return_inverse=True)
    M = {}
    for f in ("open", "high", "low", "close", "tick_volume", "spread"):
        M[f] = np.full((len(days), L), np.nan)
        M[f][di, k] = a[f][sel]
    have = ~np.isnan(M["close"])
    ok = (have.mean(1) >= 0.95) & have[:, 0]
    for f in M:
        M[f] = M[f][ok]
    c = pd.DataFrame(M["close"].T).ffill().values.T                 # fill missing minutes
    prev_c = np.concatenate([c[:, :1], c[:, :-1]], axis=1)
    o = np.where(np.isnan(M["open"]), prev_c, M["open"])
    h = np.where(np.isnan(M["high"]), c, M["high"])
    lo = np.where(np.isnan(M["low"]), c, M["low"])
    v = np.nan_to_num(M["tick_volume"])
    sp = pd.DataFrame(M["spread"].T).ffill().values.T
    return dict(days=pd.DatetimeIndex(days[ok]), o=o, h=h, l=lo, c=c, v=v, sp=sp, L=L)


def backtest(S, lookback=14, vm=1.0, cost_mult=1.5, vol_target=True):
    o, c, v, sp, L = S["o"], S["c"], S["v"], S["sp"], S["L"]
    n = len(c)
    O = o[:, 0]
    P = c                                         # P[:, k] = price at minute k+1 after the open
    move = np.abs(P / O[:, None] - 1)
    typ = (S["h"] + S["l"] + c) / 3
    cv = np.cumsum(v, 1)
    vwap = np.where(cv > 0, np.cumsum(typ * v, 1) / np.where(cv > 0, cv, 1), np.cumsum(typ, 1) / np.arange(1, L + 1))
    close = c[:, -1]
    dret = np.r_[np.nan, close[1:] / close[:-1] - 1]
    checks = np.arange(30, L, 30)                # minutes after the open: 30, 60, ... (< L)
    start = max(lookback, 15)
    out_r, out_n, out_tr, out_gross = np.full(n, np.nan), np.zeros(n), [], np.full(n, np.nan)
    for d in range(start, n):
        sig = move[d - lookback:d].mean(0)
        pc = close[d - 1]
        ub = max(O[d], pc) * (1 + vm * sig)
        lb = min(O[d], pc) * (1 - vm * sig)
        if vol_target:
            sd = np.std(dret[d - 14:d], ddof=1)
            lev = min(4.0, 0.02 / sd) if sd > 0 else 0.0
        else:
            lev = 1.0
        pos, px_in, pnl, cost, ntr, gross = 0, 0.0, 0.0, 0.0, 0, 0.0
        trade_open = None
        for k in checks:
            p = P[d, k - 1]                       # price at minute k (close of bar k-1)
            want = 1 if p > max(ub[k - 1], vwap[d, k - 1]) else -1 if p < min(lb[k - 1], vwap[d, k - 1]) else 0
            if want != pos:
                ex = o[d, k]                      # order at the open of minute k
                if pos:
                    g = pos * (ex - px_in) / O[d]
                    pnl += g
                    out_tr.append(g - (sp[d, trade_open] + sp[d, k]) * cost_mult / 2 / O[d])
                cost += abs(want - pos) * sp[d, k] * cost_mult / 2 / O[d]
                if want:
                    px_in, trade_open, ntr = ex, k, ntr + 1
                pos = want
        if pos:
            ex = c[d, -1]
            g = pos * (ex - px_in) / O[d]
            pnl += g
            cost += sp[d, -1] * cost_mult / 2 / O[d]
            out_tr.append(g - (sp[d, trade_open] + sp[d, -1]) * cost_mult / 2 / O[d])
        out_r[d] = lev * (pnl - cost)
        out_gross[d] = lev * pnl
        out_n[d] = ntr
    keep = ~np.isnan(out_r)
    return pd.Series(out_r[keep], index=S["days"][keep]), out_n[keep], np.array(out_tr), out_gross[keep]


def stats(r):
    r = r.dropna()
    if len(r) < 20:
        return dict(sh=np.nan, cagr=np.nan, dd=np.nan, tot=np.nan, n=len(r))
    eq = (1 + r).cumprod()
    yrs = (r.index[-1] - r.index[0]).days / 365.25
    return dict(sh=float(r.mean() / r.std() * np.sqrt(252)) if r.std() > 0 else 0.0,
                cagr=float(eq.iloc[-1] ** (1 / yrs) - 1) if yrs > 0 else np.nan,
                dd=float((eq / eq.cummax() - 1).min()), tot=float(eq.iloc[-1] - 1), n=len(r))


def weekly(r):
    w = (1 + r).groupby(r.index.to_period("W")).prod() - 1
    m = (1 + r).groupby(r.index.to_period("M")).prod() - 1
    return w, m


def line(name, r):
    s = stats(r)
    return (f"  {name:36s} days {s['n']:5d}  per yr {100 * s['cagr']:+6.1f}%  total {100 * s['tot']:+7.1f}%  "
            f"worst drop {100 * s['dd']:6.1f}%  Sharpe {s['sh']:+5.2f}")


if __name__ == "__main__":
    say("DATA LIMITS" + __doc__.split("DATA LIMITS")[1].rstrip())
    say("=" * 112)
    G = sessions("XAUUSDm", GOLD_S)
    r, ntr, tr, gross = backtest(G)
    say(f"GOLD 08:20-13:30 NY: {len(G['days'])} valid days {G['days'][0]:%d/%m/%Y} -> {G['days'][-1]:%d/%m/%Y}; "
        f"median Exness spread at the orders {np.median(G['sp'][:, 30::30]):.3f}$")
    say(line("main (paper rules, costs x1.5)", r))
    say(line("  first half 2017-2021", r[r.index < HALF]))
    say(line("  second half 2022-2026", r[r.index >= HALF]))
    say(line("  after publication 10/05/2024 ->", r[r.index >= PUB]))
    rng = np.random.default_rng(5)
    boot = rng.choice(r.values, (4000, len(r))).mean(1)
    lo90, hi90 = np.percentile(boot, [5, 95])
    say(f"  average day {1e4 * r.mean():+.2f} bps (90% range {1e4 * lo90:+.2f}..{1e4 * hi90:+.2f}); "
        f"before costs {1e4 * np.nanmean(gross):+.2f} bps")
    say(f"  trades {len(tr)} ({ntr.mean():.2f} per day, {100 * np.mean(ntr == 0):.0f}% of days no trade); average trade "
        f"{1e4 * tr.mean():+.2f} bps of price at 1x, wins {100 * np.mean(tr > 0):.0f}%")
    w, m = weekly(r)
    say(f"  weeks: {100 * np.mean(w > 0):.0f}% winning, worst {100 * w.min():+.1f}%, best {100 * w.max():+.1f}%;  "
        f"months: {100 * np.mean(m > 0):.0f}% winning, worst {100 * m.min():+.1f}%")
    for y in range(2017, 2027):
        ry = r[r.index.year == y]
        if len(ry):
            wy, _ = weekly(ry)
            say(f"    {y}: {100 * ((1 + ry).prod() - 1):+6.1f}%   winning weeks {100 * np.mean(wy > 0):3.0f}%")
    r3 = backtest(G, cost_mult=3.0)[0]
    r1x = backtest(G, vol_target=False)[0]
    say(line("costs x3", r3))
    say(line("1x exposure (no volatility sizing)", r1x))
    nb = {}
    for lab, kw, S in (("lookback 10 days", dict(lookback=10), G), ("lookback 30 days", dict(lookback=30), G),
                       ("band x0.8", dict(vm=0.8), G), ("band x1.2", dict(vm=1.2), G),
                       ("session 09:30-16:00", {}, None)):
        rr = backtest(S if S is not None else sessions("XAUUSDm", EQ_S), **kw)[0]
        nb[lab] = stats(rr)
        say(line("neighbour: " + lab, rr))
    s_main = stats(r)
    lev_med = np.median([min(4.0, 0.02 / x) for x in pd.Series(G["c"][:, -1]).pct_change().rolling(14).std().dropna()])
    px = G["c"][-1, -1]
    say(f"  typical exposure x{lev_med:.1f} of the money; Exness gold min lot 0.01 = 1 oz = ${px:,.0f} -> about "
        f"${px / lev_med:,.0f} needed for one minimum lot at that exposure")

    say("\nGOLD CRITERIA (written before the run)")
    h1, h2, pub = stats(r[r.index < HALF]), stats(r[r.index >= HALF]), stats(r[r.index >= PUB])
    crit = {
        "G1 average day > 0 (90% range)": lo90 > 0,
        "G2 Sharpe >= 0.8": s_main["sh"] >= 0.8,
        "G3 each half Sharpe >= 0.5": h1["sh"] >= 0.5 and h2["sh"] >= 0.5,
        "G4 after publication > 0": pub["tot"] > 0,
        "G5 costs x3 Sharpe > 0": stats(r3)["sh"] > 0,
        "G6 neighbours > 0 and >= 50%": all(x["tot"] > 0 and x["sh"] >= 0.5 * s_main["sh"] for x in nb.values()),
    }
    for kk, ok in crit.items():
        say(f"  {kk:34s} {'yes' if ok else 'NO'}")
    say(f"  -> GOLD {'PASS' if all(crit.values()) else 'FAIL'}")

    say("\nUS INDICES, Exness CFDs, 09:30-16:00 NY, 21/09/2025 -> now (13 months: information only, no verdict)")
    first = None
    idx_r = {}
    for sym in ("US500m", "USTECm", "US30m"):
        S = sessions(sym, EQ_S)
        ri, nti, tri, _ = backtest(S)
        idx_r[sym] = ri
        first = ri.index[0] if first is None else max(first, ri.index[0])
        wi, _ = weekly(ri)
        say(line(sym, ri) + f"  winning weeks {100 * np.mean(wi > 0):.0f}%  avg trade {1e4 * tri.mean():+.2f} bps  "
            f"spread {np.median(S['sp'][:, 30::30]) / np.median(S['c']) * 1e4:.2f} bps")
    avg = pd.concat(idx_r.values(), axis=1).dropna().mean(1)
    say(line("average of the three", avg))
    say(line("gold, same months", r[r.index >= first]))
    say(f"  (with ~13 months, a 90% range on Sharpe is about +-1.6 around the estimate)")
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print(f"\nsaved {OUT}")
