"""Professional trend portfolio on the top crypto coins, Binance spot - pre-registered (2026-10-28).
Output: data/trend_portfolio_out.txt. Data: data/crypto_d1 (already on disk, no download). Read-only.

Why: the 23/10 basket test ran the bot's rules (one breakout, fixed % risk per trade) on the top-10
coins: more profit but more risk, Sharpe not better -> FAIL. Funds that run trend following (CTAs)
do it differently: several trend speeds blended into one score, each coin sized by its own
volatility, a diversification bonus for coins that do not move together, small trades skipped.
Question: does THAT method, with standard settings from the literature (nothing tuned on our
data), beat the Daily Trend bot at the same risk?

PRE-REGISTRATION (written before any result of this test was computed)
  Data / universe / costs = the 23/10 basket test: Binance USDT coins incl. delisted; on the 1st of
     each month the 10 coins with the highest median USDT volume over the previous 90 days; fee 0.1%
     per side, +0.1% slippage per side for coins other than BTC/ETH; a delisted coin is sold at its
     last close. A coin is traded only with >= 128 days of history. Start 01/03/2018. Decisions at
     the 00:00 UTC close, trades at the next open. Spot, long only, no leverage (invested <= 100%).
  Score (R. Carver, "Systematic Trading"): for each speed 8/32, 16/64, 32/128 days:
     (EMA fast - EMA slow) / (price x daily volatility) x fixed scalar 5.3 / 3.75 / 2.65, capped +-20;
     average of the 3 speeds x 1.15, capped at 20; below 0 -> 0 (long only). 10 = an average signal.
  Size: invested fraction of a coin = IDM x 20% x (1/N) x (score/10) / volatility of the coin
     volatility = 36-day exponentially weighted std of daily returns x sqrt(365); N = coins tradable
     that day; IDM (diversification bonus) = 1/sqrt(w' rho w), w = 1/N, rho = correlations of daily
     returns over the last 180 days (negatives -> 0), at most 2.5.
     If the total is above 100%, all targets are cut in proportion.
  Trading: daily; a coin is traded only if its gap to the target exceeds 10% of its size at score 10
     (saves costs); score 0 -> sold completely. A coin that leaves the top 10 can only be reduced.
  Tests are in % of capital (no minimum order); $200 / $1,000 / $5,000 with the $5 Binance minimum
     are reported for information only.
  Compared with:
     A = the Daily Trend bot today (BTC + ETH, 2% risk per trade, 3% cap) - same code as on 23/10
     H = control: same coins and sizing, score fixed at 10 (volatility-weighted holding, no trend
         timing); H sells a coin that leaves the top 10.
  T PASSES only if ALL hold (halves = 03/2018-12/2021 and 01/2022-now):
     C1 Sharpe T >= Sharpe A, full period
     C2 Sharpe T >= Sharpe A in both halves
     C3 Sharpe T >= Sharpe A without 2021
     C4 Sharpe T > Sharpe H in both halves (the trend timing adds value, not just holding crypto)
     C5 at A's volatility, T's worst drop is at most 5 points deeper than A's
     C6 with costs x2 (all coins), Sharpe T still >= Sharpe A
     C7 neighbours keep >= 80% of T's Sharpe: top 5, top 20, faster speeds (4/16, 8/32, 16/64),
        slower speeds (16/64, 32/128, 64/256; scalars 7.5 for 4/16, 1.87 for 64/256)

CORRECTION after the first run (28/10, declared, rules unchanged): the first run bridged data gaps
  (token swaps / redenominations such as VEN->VET x0.00005, LUNA->new LUNA x177,000) as if they were
  price moves; H showed +6,408% in 2022. The registered rule "a delisted coin is sold at its last
  close" is now applied to every gap; the token after the gap is a new coin (needs 128 days again).
  First run kept in data/trend_portfolio_out_run1.txt (T FAIL on C1 C2 C3 C5 C6 C7, H broken).
"""
import os
import sys
from collections import defaultdict
from datetime import datetime

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import crypto_basket_study as CB

UTC = CB.UTC
OUT = os.path.join(HERE, "data", "trend_portfolio_out.txt")
DAY, START, HALF, Y2021 = CB.DAY, CB.START, CB.HALF, CB.Y2021
TAU, FDM, IDM_MAX, MIN_HIST, VOL_SPAN, CORR_DAYS, BUFFER = 0.20, 1.15, 2.5, 128, 36, 180, 0.10
SCALAR = {(4, 16): 7.5, (8, 32): 5.3, (16, 64): 3.75, (32, 128): 2.65, (64, 256): 1.87}
SPEEDS = ((8, 32), (16, 64), (32, 128))
FAST, SLOW = ((4, 16), (8, 32), (16, 64)), ((16, 64), (32, 128), (64, 256))
MAJORS = ("BTCUSDT", "ETHUSDT")
lines = []


def say(s=""):
    print(s, flush=True)
    lines.append(s)


# ── universes (same ranking as the basket test, kept to 20) ─────────────────
D = np.array(CB.DAYS, dtype=np.int64)
nD = len(D)
RANK = {}
for mk in range(CB.month_key(START), CB.month_key(CB.DAYS[-1]) + 1):
    m0 = CB.ts(mk // 12, mk % 12 + 1)
    vols = []
    for sym, x in CB.C.items():
        sel = (x["t"] >= m0 - CB.VOL_DAYS * DAY) & (x["t"] < m0)
        if sel.sum() >= 80:
            vols.append((float(np.median(x["v"][sel])), sym))
    RANK[mk] = [s for _, s in sorted(vols, reverse=True)[:20]]
    assert RANK[mk][:10] == CB.UNI[mk], mk
# a gap in a coin's data = delisting (token swap / redenomination); what comes after is a new coin
SYMS, col, SPLITS = [], defaultdict(list), []
O_, C_, first_, last_ = [], [], [], []
for s in sorted({s for v in RANK.values() for s in v} | set(MAJORS)):
    x = CB.C[s]
    p = ((x["t"] - D[0]) // DAY).astype(int)
    cuts = np.flatnonzero(np.diff(p) > 1) + 1
    for k, (a, b) in enumerate(zip(np.r_[0, cuts], np.r_[cuts, len(p)])):
        if k:
            SPLITS.append(f"{s[:-4]} {datetime.fromtimestamp(int(x['t'][a - 1]), UTC):%m/%Y} x{x['c'][a] / x['c'][a - 1]:.2g}")
        o, c = np.full(nD, np.nan), np.full(nD, np.nan)
        o[p[a:b]], c[p[a:b]] = x["o"][a:b], x["c"][a:b]
        col[s].append(len(SYMS))
        SYMS.append(s if k == 0 else f"{s}#{k + 1}")
        O_.append(o), C_.append(c), first_.append(p[a]), last_.append(p[b - 1])
O, Cl = np.array(O_).T, np.array(C_).T
first, last = np.array(first_), np.array(last_)
nc = len(SYMS)
didx = np.arange(nD)[:, None]
alive = (didx >= first) & (didx <= last)
hist_ok = alive & (didx - first + 1 >= MIN_HIST)
R1 = np.full((nD, nc), np.nan)
R1[1:] = Cl[1:] / Cl[:-1] - 1
SIG_D = np.full((nD, nc), np.nan)                       # daily volatility (fraction)
EMA = {}
for j in range(nc):
    a, b = first[j], last[j] + 1
    c = pd.Series(Cl[a:b, j])
    SIG_D[a:b, j] = c.pct_change().ewm(span=VOL_SPAN, min_periods=20).std().values
    for n in sorted({n for sp in SCALAR for n in sp}):
        EMA.setdefault(n, np.full((nD, nc), np.nan))[a:b, j] = c.ewm(span=n).mean().values
SIG_A = SIG_D * np.sqrt(365)


def score(speeds):
    f = np.zeros((nD, nc))
    with np.errstate(invalid="ignore", divide="ignore"):
        for fs in speeds:
            raw = (EMA[fs[0]] - EMA[fs[1]]) / (Cl * SIG_D)
            f += np.clip(np.nan_to_num(raw * SCALAR[fs]), -20, 20)
    return np.clip(f / len(speeds) * FDM, 0, 20)


def eligible(top):
    E = np.zeros((nD, nc), bool)
    for d in range(nD):
        u = RANK.get(CB.month_key(int(D[d])))
        if u:
            E[d, [j for s in u[:top] for j in col[s]]] = True
    return E & hist_ok & ~np.isnan(SIG_A)


def idm_series(E):
    out = np.ones(nD)
    for d in range(nD):
        js = np.flatnonzero(E[d])
        if len(js) < 2:
            continue
        rho = pd.DataFrame(R1[max(0, d - CORR_DAYS + 1):d + 1, js]).corr(min_periods=60).values
        rho = np.clip(np.nan_to_num(rho, nan=1.0), 0, 1)
        w = np.full(len(js), 1 / len(js))
        out[d] = min(IDM_MAX, 1 / np.sqrt(w @ rho @ w))
    return out


COST = np.array([CB.FEE if s in MAJORS else CB.FEE + CB.SLIP for s in SYMS])
BTC, ETH = col["BTCUSDT"][0], col["ETHUSDT"][0]


def run(F, E, idm, cost_mult=1.0, capital=1.0, min_order=0.0, outside="reduce"):
    """Daily book in dollars. F = score panel, E = tradable mask, idm = bonus per day."""
    cst = COST * cost_mult
    v = np.zeros(nc)
    cash = capital
    tgt = band = None
    d0 = int(np.searchsorted(D, START))
    curve, pnl = [], np.zeros(nc)
    n = defaultdict(float)
    for d in range(d0 - 1, nD):
        # forced sale of a coin whose data stopped (at its last close, already marked)
        for j in np.flatnonzero((v > 0) & (last < d)):
            cash += v[j] * (1 - cst[j])
            n["cost"] += v[j] * cst[j]
            n["delisted"] += 1
            v[j] = 0.0
        al = alive[d] & (v > 0) & (first < d)
        g = v[al] * (O[d, al] / Cl[d - 1, al] - 1)
        pnl[al] += g
        v[al] += g
        eq = cash + v.sum()
        if tgt is not None:
            js = np.flatnonzero(((tgt > 0) | (v > 0)) & alive[d])
            for j in js[np.argsort(tgt[js] * eq - v[js], kind="stable")]:     # sells first, then buys
                want = tgt[j] * eq
                if want <= 0:
                    delta = -v[j]
                elif abs(want - v[j]) <= BUFFER * band[j] * eq:
                    continue
                else:
                    delta = want - v[j]
                if delta > 0:
                    n["buys"] += 1
                    delta = min(delta, cash / (1 + cst[j]))
                    if delta < max(min_order, 1e-12):
                        n["buy_skip"] += 1
                        continue
                elif want > 0 and -delta < min_order:
                    continue
                v[j] += delta
                cash -= delta + abs(delta) * cst[j]
                n["cost"] += abs(delta) * cst[j]
                n["cost_pct"] += abs(delta) * cst[j] / eq
                n["turn"] += abs(delta) / eq
        al = alive[d] & (v > 0)
        g = v[al] * (Cl[d, al] / O[d, al] - 1)
        pnl[al] += g
        v[al] += g
        eq = cash + v.sum()
        if d >= d0:
            curve.append(eq)
            n["invested"] += v.sum() / eq
            n["coins"] += (v > 0).sum()
            n["days"] += 1
        # targets at this close, traded at the next open
        e = E[d]
        N = max(1, int(e.sum()))
        with np.errstate(invalid="ignore", divide="ignore"):
            band = np.nan_to_num(idm[d] * TAU / N / SIG_A[d])
        tgt = np.where(e, band * F[d] / 10, 0.0)
        held_out = (~e) & (v > 0)
        if outside == "reduce":
            tgt[held_out] = np.where(F[d, held_out] > 0, np.minimum(v[held_out] / eq, tgt_formula(band, F, d, held_out)), 0)
        tot = tgt.sum()
        if tot > 1:
            tgt /= tot
            n["capped"] += 1
    return np.array(curve), pnl, n


def tgt_formula(band, F, d, m):
    return band[m] * F[d, m] / 10


def rets(eq):
    return eq[1:] / eq[:-1] - 1


def sh(r):
    return float(r.mean() / r.std() * np.sqrt(365)) if r.std() > 0 else 0.0


def dd_of(r):
    c = np.cumprod(1 + r)
    c = np.concatenate([[1.0], c])
    return float((c / np.maximum.accumulate(c) - 1).min())


def full_stats(days, eq):
    return dict(f=CB.stats(days, eq), h1=CB.stats(days, eq, hi=HALF), h2=CB.stats(days, eq, lo=HALF),
                ex=CB.stats(days, eq, skip=Y2021))


if __name__ == "__main__":
    say(__doc__.split("PRE-REGISTRATION")[1].rstrip())
    say("=" * 112)
    days = D[np.searchsorted(D, START):]
    E10, E5, E20 = eligible(10), eligible(5), eligible(20)
    I10, I5, I20 = idm_series(E10), idm_series(E5), idm_series(E20)
    F0, Ff, Fs = score(SPEEDS), score(FAST), score(SLOW)
    H10 = np.where(E10, 10.0, 0.0)
    d0 = np.searchsorted(D, START)
    say(f"data: {nc} coins ever in a top 20; days {len(days)} from {datetime.fromtimestamp(int(days[0]), UTC):%d/%m/%Y} "
        f"to {datetime.fromtimestamp(int(days[-1]), UTC):%d/%m/%Y}")
    say(f"tradable coins per day (top 10, >= {MIN_HIST} days of history): median {np.median(E10[d0:].sum(1)):.0f}, "
        f"min {E10[d0:].sum(1).min()}; diversification bonus (IDM) median {np.median(I10[d0:]):.2f} "
        f"(range {I10[d0:].min():.2f}-{I10[d0:].max():.2f})")
    say(f"coins split at a data gap (sold at the last close, new coin after): {', '.join(SPLITS) or 'none'}")

    A = CB.simulate(lambda d: MAJORS, 2.0, 3.0)
    assert np.array_equal(A[0], days)
    eqA = A[1]
    runs = {
        "T": run(F0, E10, I10),
        "T costs x2": run(F0, E10, I10, cost_mult=2.0),
        "H": run(H10, E10, I10, outside="sell"),
        "T top 5": run(F0, E5, I5),
        "T top 20": run(F0, E20, I20),
        "T fast speeds": run(Ff, E10, I10),
        "T slow speeds": run(Fs, E10, I10),
    }
    btc = Cl[d0:, BTC]
    S = {"A": full_stats(days, eqA), "BTC hold": full_stats(days, btc)}
    for k, (eq, _, _) in runs.items():
        S[k] = full_stats(days, eq)

    say(f"\n{'portfolio':38s} {'x money':>8s} {'per yr':>7s} {'worst':>7s} {'vol':>6s} {'Sharpe':>7s} {'Sh 18-21':>9s} {'Sh 22-26':>9s} {'Sh ex21':>8s}")
    rA = rets(eqA)
    for k, lab in (("A", "A  Daily Trend bot (BTC+ETH)"), ("T", "T  trend portfolio, top 10"), ("H", "H  control: vol-weighted holding"),
                   ("BTC hold", "   BTC buy and hold"), ("T costs x2", "   T with costs x2"), ("T top 5", "   T top 5"),
                   ("T top 20", "   T top 20"), ("T fast speeds", "   T faster speeds"), ("T slow speeds", "   T slower speeds")):
        s = S[k]
        eq = eqA if k == "A" else btc if k == "BTC hold" else runs[k][0]
        say(f"{lab:38s} {s['f']['g']:8.2f} {100 * s['f']['cagr']:6.1f}% {100 * s['f']['dd']:6.1f}% "
            f"{100 * rets(eq).std() * np.sqrt(365):5.1f}% {s['f']['sharpe']:7.2f} {s['h1']['sharpe']:9.2f} "
            f"{s['h2']['sharpe']:9.2f} {s['ex']['sharpe']:8.2f}")

    eqT, pnlT, nT = runs["T"]
    rT = rets(eqT)
    k = rA.std() / rT.std()
    ddT_atA = dd_of(k * rT)
    cagr_atA = np.prod(1 + k * rT) ** (365.25 / len(rT)) - 1
    say(f"\nT details: invested on average {100 * nT['invested'] / nT['days']:.0f}% of the money, "
        f"{nT['coins'] / nT['days']:.1f} coins held, cap hit on {int(nT['capped'])} days, "
        f"turnover {nT['turn'] / (nT['days'] / 365.25):.1f}x per year, costs {100 * nT['cost_pct'] / (nT['days'] / 365.25):.2f}% of the money per year")
    assert abs(eqT[-1] - (1 + pnlT.sum() - nT["cost"])) < 1e-9, "accounting"
    say(f"T at A's volatility (x{k:.2f}): per yr {100 * cagr_atA:+.1f}%, worst drop {100 * ddT_atA:.1f}% vs A {100 * S['A']['f']['dd']:.1f}%"
        f"  (needs up to {100 * k * nT['invested'] / nT['days']:.0f}% invested on average)")
    rng = np.random.default_rng(7)
    L, B = len(rT), 30
    diffs = []
    for _ in range(2000):
        st = rng.integers(0, L, L // B + 1)
        idx = ((st[:, None] + np.arange(B)) % L).ravel()[:L]
        diffs.append(sh(rT[idx]) - sh(rA[idx]))
    say(f"Sharpe T - A: {S['T']['f']['sharpe'] - S['A']['f']['sharpe']:+.2f}, 90% range (30-day block bootstrap) "
        f"{np.percentile(diffs, 5):+.2f}..{np.percentile(diffs, 95):+.2f}")
    top = np.argsort(-pnlT)
    say("T profit by coin (x start money): best " + ", ".join(f"{SYMS[j].replace('USDT', '')} {pnlT[j]:+.2f}" for j in top[:8]))
    say("                                worst " + ", ".join(f"{SYMS[j].replace('USDT', '')} {pnlT[j]:+.2f}" for j in top[::-1][:6]))
    say(f"  BTC+ETH share of T's profit: {100 * (pnlT[BTC] + pnlT[ETH]) / pnlT.sum():.0f}%")
    for name, eq in (("A", eqA), ("T", eqT), ("H", runs["H"][0])):
        yrs = []
        for y in range(2018, 2027):
            sel = (days >= CB.ts(y)) & (days < CB.ts(y + 1))
            if sel.sum() > 30:
                yrs.append(f"{y}:{100 * (eq[sel][-1] / eq[sel][0] - 1):+.0f}%")
        say(f"  years {name}: " + "  ".join(yrs))

    say("\nreal account sizes, $5 Binance minimum order (information only):")
    for cap in (200.0, 1000.0, 5000.0):
        eq, _, n = run(F0, E10, I10, capital=cap, min_order=5.0)
        s = CB.stats(days, eq)
        say(f"  ${cap:6.0f} -> ${eq[-1]:9.0f}  per yr {100 * s['cagr']:5.1f}%  worst {100 * s['dd']:6.1f}%  Sharpe {s['sharpe']:.2f}  "
            f"buys skipped (< $5) {100 * n['buy_skip'] / max(1, n['buys']):.0f}%")

    say("\nCRITERIA (written before the run)")
    a, t, h = S["A"], S["T"], S["H"]
    nb = {k: S[k]["f"]["sharpe"] for k in ("T top 5", "T top 20", "T fast speeds", "T slow speeds")}
    crit = {
        "C1 Sharpe T >= A": t["f"]["sharpe"] >= a["f"]["sharpe"],
        "C2 both halves >= A": t["h1"]["sharpe"] >= a["h1"]["sharpe"] and t["h2"]["sharpe"] >= a["h2"]["sharpe"],
        "C3 without 2021 >= A": t["ex"]["sharpe"] >= a["ex"]["sharpe"],
        "C4 T > H in both halves": t["h1"]["sharpe"] > h["h1"]["sharpe"] and t["h2"]["sharpe"] > h["h2"]["sharpe"],
        "C5 drop at A's vol <= A + 5 pts": ddT_atA >= a["f"]["dd"] - 0.05,
        "C6 costs x2 still >= A": S["T costs x2"]["f"]["sharpe"] >= a["f"]["sharpe"],
        "C7 neighbours >= 80% of T": all(v >= 0.8 * t["f"]["sharpe"] for v in nb.values()),
    }
    for kk, v in crit.items():
        say(f"  {kk:34s} {'yes' if v else 'NO'}")
    say(f"  -> {'PASS' if all(crit.values()) else 'FAIL'}")
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print(f"\nsaved {OUT}")
