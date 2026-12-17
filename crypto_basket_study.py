"""Daily Trend on a broad crypto basket, Binance spot — pre-registered (2026-10-23).
Output: data/crypto_basket_out.txt. Data: data/crypto_d1 (crypto_basket_load.py).

PRE-REGISTRATION (stated to the user before the data was downloaded)
  Coins: every Binance USDT coin incl. DELISTED ones still served by Binance; stablecoins / fiat,
     wrapped BTC/ETH copies and leveraged tokens excluded; safety net: any coin whose close is
     within +-3% of $1 on 95% of its days is treated as a stablecoin and excluded.
  Universe, point in time: on the 1st of each month, the 10 coins with the highest MEDIAN daily
     USDT volume over the previous 90 days (>= 80 days of data needed). Entries only while a coin
     is in the current month's top 10 (exits always follow the rules).
  Rules = the bot: close > 20-day high -> buy at the next open; stop 2 x ATR14 at Binance;
     close < 10-day low -> sell at the close; buys only.
  Costs: Binance fee 0.1% each way; coins other than BTC/ETH +0.1% each way slippage.
     A coin whose data stops (delisted) is sold at its last close.
  Money: spot, $200 on 01/03/2018, no leverage (orders cut to the cash), $5 minimum order.
     A = BTC + ETH only, 2% risk per trade, 3% total cap (the bot today)
     B = monthly top-10 basket, 1% risk per trade, 6% total cap
  B PASSES only if ALL hold:
     C1 Sharpe B >= Sharpe A (full period)
     C2 Sharpe B >= Sharpe A in BOTH halves (03/2018-12/2021, 01/2022-now)
     C3 Sharpe B >= Sharpe A with 2021 removed
     C4 the ALTCOIN trades of B alone: >= 100 trades, average R > 0 with the 90% range above 0
     C5 worst drop of B no more than 5 points deeper than A
     C6 altcoin trades still average R > 0 with their costs doubled
"""
import glob
import os
import sys
from collections import defaultdict
from datetime import datetime, timezone

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from features.volume_profile.strategy import atr_series

UTC = timezone.utc
OUT = os.path.join(HERE, "data", "crypto_basket_out.txt")


def ts(y, m=1, d=1):
    return int(datetime(y, m, d, tzinfo=UTC).timestamp())


START, HALF, Y2021 = ts(2018, 3, 1), ts(2022), (ts(2021), ts(2022))
CAPITAL, FEE, SLIP, MIN_ORDER = 200.0, 0.001, 0.001, 5.0
TOP_N, VOL_DAYS, DAY = 10, 90, 86400
lines = []


def say(s=""):
    print(s)
    lines.append(s)


# ── data ─────────────────────────────────────────────────────────────────────
C, stable = {}, 0
for f in sorted(glob.glob(os.path.join(HERE, "data", "crypto_d1", "*.npy"))):
    a = np.load(f)
    if len(a) < 60:
        continue
    if np.mean(np.abs(a["close"] - 1.0) <= 0.03) >= 0.95:
        stable += 1
        continue
    sym = os.path.basename(f)[:-4]
    C[sym] = dict(t=a["time"].astype(np.int64), o=a["open"], h=a["high"], l=a["low"], c=a["close"], v=a["qvol"],
                  atr=atr_series(a), idx={int(x): i for i, x in enumerate(a["time"])}, last=int(a["time"][-1]))
DAYS = list(range(min(int(x["t"][0]) for x in C.values()), max(x["last"] for x in C.values()) + DAY, DAY))


def month_key(t):
    d = datetime.fromtimestamp(t, UTC)
    return d.year * 12 + d.month - 1


UNI = {}
for mk in range(month_key(START), month_key(DAYS[-1]) + 1):
    m0 = ts(mk // 12, mk % 12 + 1)
    vols = []
    for sym, x in C.items():
        sel = (x["t"] >= m0 - VOL_DAYS * DAY) & (x["t"] < m0)
        if sel.sum() >= 80:
            vols.append((float(np.median(x["v"][sel])), sym))
    UNI[mk] = [s for _, s in sorted(vols, reverse=True)[:TOP_N]]


def simulate(universe, risk_pct, cap_pct, alt_mult=1.0):
    def cost(s):                                    # per side: fee (+ slippage for altcoins) x stress
        return FEE if s in ("BTCUSDT", "ETHUSDT") else (FEE + SLIP) * alt_mult
    cash, pos, pending, trades, last = CAPITAL, {}, [], [], {}
    curve, n = [], defaultdict(int)
    eq_prev = CAPITAL
    for d in DAYS:
        # 1) fills at the open
        todo, pending = pending, []
        for sym, dist in todo:
            x = C[sym]
            k = x["idx"].get(d)
            if k is None:
                continue
            c = cost(sym)
            open_risk = sum(p["risk"] for p in pos.values())
            allowed = min(risk_pct, cap_pct - 100 * open_risk / eq_prev) if eq_prev > 0 else 0
            if allowed < 0.01:
                n["cap_skip"] += 1
                continue
            px = float(x["o"][k])
            qty = allowed / 100 * eq_prev / (dist + 2 * c * px)
            if qty * px * (1 + c) > cash:
                qty, n["cash_cut"] = cash * 0.999 / (px * (1 + c)), n["cash_cut"] + 1
            if qty * px < MIN_ORDER:
                n["small_skip"] += 1
                continue
            cash -= qty * px * (1 + c)
            stop = px - dist
            pos[sym] = dict(qty=qty, px=px, stop=stop, k=k, cost=qty * px * (1 + c), c=c,
                            risk=qty * (px * (1 + c) - stop * (1 - c)), t0=d)
            last[sym] = px
        # 2) exits
        exited = set()
        for sym in list(pos):
            p, x = pos[sym], C[sym]
            k = x["idx"].get(d)
            exit_px = kind = None
            if k is None:
                if d > x["last"]:
                    exit_px, kind = float(x["c"][-1]), "delisted"
            elif x["l"][k] <= p["stop"]:
                exit_px, kind = (p["stop"] if k == p["k"] else min(p["stop"], float(x["o"][k]))), "stop"
            elif k > p["k"] and k >= 10 and x["c"][k] < x["l"][k - 10:k].min():
                exit_px, kind = float(x["c"][k]), "channel"
            if exit_px is not None:
                proceeds = p["qty"] * exit_px * (1 - p["c"])
                cash += proceeds
                trades.append(dict(sym=sym, t0=p["t0"], t1=d, R=(proceeds - p["cost"]) / p["risk"], kind=kind,
                                   alt=sym not in ("BTCUSDT", "ETHUSDT")))
                n[kind] += 1
                del pos[sym]
                exited.add(sym)
            elif k is not None:
                last[sym] = float(x["c"][k])
        eq_prev = cash + sum(p["qty"] * last[s] for s, p in pos.items())
        if d >= START:
            curve.append((d, eq_prev))
        # 3) signals at the close (entries from START only)
        if d < START - DAY:
            continue
        for sym in universe(d):
            x = C.get(sym)
            if x is None or sym in pos or sym in exited:
                continue
            k = x["idx"].get(d)
            if k is None or k < 21 or k + 1 >= len(x["t"]):
                continue
            if x["c"][k] > x["h"][k - 20:k].max():
                pending.append((sym, 2.0 * float(x["atr"][k])))
    return np.array([c[0] for c in curve]), np.array([c[1] for c in curve]), trades, n


def stats(days, eq, lo=None, hi=None, skip=None):
    sel = np.ones(len(days), bool)
    if lo is not None:
        sel &= days >= lo
    if hi is not None:
        sel &= days < hi
    e, d = eq[sel], days[sel]
    r = e[1:] / e[:-1] - 1
    if skip is not None:
        r = r[~((d[1:] >= skip[0]) & (d[1:] < skip[1]))]
    yrs = len(r) / 365.25
    g = float(np.prod(1 + r))
    curve = np.concatenate([[1.0], np.cumprod(1 + r)])
    dd = float((curve / np.maximum.accumulate(curve) - 1).min())
    cagr = g ** (1 / yrs) - 1 if yrs > 0 else 0.0
    return dict(g=g, cagr=cagr, dd=dd, sharpe=float(r.mean() / r.std() * np.sqrt(365)) if r.std() > 0 else 0.0,
                mar=cagr / abs(dd) if dd < 0 else float("inf"))


def rstats(R):
    R = np.asarray(R, float)
    if not len(R):
        return dict(n=0, avg=float("nan"), lo=float("nan"), hi=float("nan"))
    b = np.random.default_rng(11).choice(R, (4000, len(R))).mean(1)
    return dict(n=len(R), avg=R.mean(), lo=np.percentile(b, 5), hi=np.percentile(b, 95), tot=R.sum(),
                win=100 * np.mean(R > 0))


if __name__ == "__main__":
    say(__doc__.split("PRE-REGISTRATION")[1].split('"""')[0].rstrip())
    say("=" * 112)
    say(f"data: {len(C)} coins kept ({stable} more treated as stablecoins by the $1 safety net)")
    say("universe snapshots (top 10 by 90-day median volume, point in time):")
    for y in range(2018, 2027):
        mk = month_key(ts(y, 3 if y == 2018 else 1))
        if mk in UNI:
            say(f"  {datetime.fromtimestamp(ts(mk // 12, mk % 12 + 1), UTC):%m/%Y}: " + ", ".join(s.replace("USDT", "") for s in UNI[mk]))
    ever = sorted({s for v in UNI.values() for s in v})
    say(f"  {len(ever)} different coins were in the top 10 at some point")

    A = simulate(lambda d: ("BTCUSDT", "ETHUSDT"), 2.0, 3.0)
    B = simulate(lambda d: UNI.get(month_key(d), []), 1.0, 6.0)
    B2 = simulate(lambda d: UNI.get(month_key(d), []), 1.0, 6.0, alt_mult=2.0)
    res = {}
    say(f"\n{'portfolio':42s} {'$200 ->':>9s} {'per yr':>7s} {'worst':>7s} {'Sharpe':>7s} {'Sh 18-21':>9s} {'Sh 22-26':>9s} {'Sh ex21':>8s} {'trades':>7s}")
    for name, (dd_, eq, tr, n) in (("A  BTC + ETH (the bot today)", A), ("B  monthly top-10 basket", B)):
        f, h1, h2, ex = stats(dd_, eq), stats(dd_, eq, hi=HALF), stats(dd_, eq, lo=HALF), stats(dd_, eq, skip=Y2021)
        res[name[0]] = dict(f=f, h1=h1, h2=h2, ex=ex)
        say(f"{name:42s} {CAPITAL * f['g']:9.0f} {100 * f['cagr']:6.1f}% {100 * f['dd']:6.1f}% {f['sharpe']:7.2f} "
            f"{h1['sharpe']:9.2f} {h2['sharpe']:9.2f} {ex['sharpe']:8.2f} {len(tr):7d}")
        say(f"   constraints: {dict(n)}")
    ra = rstats([t["R"] for t in B[2] if t["alt"]])
    rb = rstats([t["R"] for t in B[2] if not t["alt"]])
    r2 = rstats([t["R"] for t in B2[2] if t["alt"]])
    say(f"\nB, trades by kind of coin (R = result / amount risked, costs included):")
    say(f"  altcoins : {ra['n']} trades, avg {ra['avg']:+.3f}R (90% range {ra['lo']:+.3f}..{ra['hi']:+.3f}), total {ra.get('tot', 0):+.1f}R, wins {ra.get('win', 0):.0f}%")
    say(f"  BTC + ETH: {rb['n']} trades, avg {rb['avg']:+.3f}R (90% range {rb['lo']:+.3f}..{rb['hi']:+.3f}), total {rb.get('tot', 0):+.1f}R")
    say(f"  altcoins with costs x2: avg {r2['avg']:+.3f}R (90% range {r2['lo']:+.3f}..{r2['hi']:+.3f})")
    for lab, lo, hi in (("2018-2021", 0, HALF), ("2022-2026", HALF, 10 ** 12)):
        q = rstats([t["R"] for t in B[2] if t["alt"] and lo <= t["t0"] < hi])
        say(f"  altcoins {lab}: {q['n']} trades, avg {q['avg']:+.3f}R (90% range {q['lo']:+.3f}..{q['hi']:+.3f})")
    byc = defaultdict(list)
    for t in B[2]:
        byc[t["sym"]].append(t["R"])
    srt = sorted(byc.items(), key=lambda kv: -sum(kv[1]))
    say("  best coins : " + ", ".join(f"{s.replace('USDT', '')} {sum(r):+.1f}R/{len(r)}" for s, r in srt[:8]))
    say("  worst coins: " + ", ".join(f"{s.replace('USDT', '')} {sum(r):+.1f}R/{len(r)}" for s, r in srt[-8:]))
    say(f"  delisted while held: {sum(1 for t in B[2] if t['kind'] == 'delisted')}")
    for name, (dd_, eq, tr, n) in (("A", A), ("B", B)):
        yrs = []
        for y in range(2018, 2027):
            sel = (dd_ >= ts(y)) & (dd_ < ts(y + 1))
            if sel.sum() > 30:
                yrs.append(f"{y}:{100 * (eq[sel][-1] / eq[sel][0] - 1):+.0f}%")
        say(f"  years {name}: " + "  ".join(yrs))

    say("\nCRITERIA (written before the run)")
    a, b = res["A"], res["B"]
    crit = {
        "C1 Sharpe B >= A": b["f"]["sharpe"] >= a["f"]["sharpe"],
        "C2 both halves": b["h1"]["sharpe"] >= a["h1"]["sharpe"] and b["h2"]["sharpe"] >= a["h2"]["sharpe"],
        "C3 without 2021": b["ex"]["sharpe"] >= a["ex"]["sharpe"],
        "C4 altcoins alone > 0 (>=100)": ra["n"] >= 100 and ra["lo"] > 0,
        "C5 drop <= 5 pts deeper": b["f"]["dd"] >= a["f"]["dd"] - 0.05,
        "C6 alt costs x2 still > 0": r2["avg"] > 0,
    }
    for k, v in crit.items():
        say(f"  {k:32s} {'yes' if v else 'NO'}")
    say(f"  -> {'PASS' if all(crit.values()) else 'FAIL'}")
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print(f"\nsaved {OUT}")
