"""FUNDING-RATE CARRY on Binance, BTC + ETH (2026-10-26). Read-only. Output: data/funding_carry_out.txt.

Idea (no price prediction): buy the coin on SPOT and sell the same amount on the USDT-M
PERPETUAL. Price moves cancel out; the short perpetual receives the funding fee that leveraged
longs pay (and pays it when funding is negative). The question is whether that is worth it after
fees, in bull AND bear years, for small capital.

Data (loaded by funding_load.py AFTER this text was written, public Binance data, no key):
funding history and perpetual daily candles (fapi), contract filters (exchangeInfo); spot
daily candles from data/crypto_d1 (already on disk).

PRE-REGISTRATION (written before the funding data was downloaded or looked at)
  Position per coin: long spot + short perpetual, same number of coins. The short leg uses 2x
           (margin = 50% of its size), so size = capital / 1.5. Capital 50% BTC, 50% ETH, two
           separate sub-accounts (no transfers between them).
  Funding  Binance's actual history (8 h, or 4 h when Binance changed it), received when > 0,
           paid when < 0, on coins held x that event's mark price (perp close if missing).
           A position opened at a daily close does not get the funding of that same instant.
  Prices   UTC daily closes of Binance spot and perpetual; every trade at the close.
  Rule S2 (the registered one): each day, trailing 7-day funding annualised (sum x 365 / 7).
           Open when it is > 8% per year; close when it is < 0%. While closed the money sits in
           USDT earning nothing.
  Upkeep   when spot has moved more than 20% since the last resize, resize to equity / 1.5
           (fees on the coins traded). Liquidation check every day on the perpetual's daily high
           against the short leg's margin (maintenance 0.5%): if hit, that margin is lost, the
           event is counted, and the position is reopened at the close if the rule allows.
  Costs    spot taker 0.10%, futures taker 0.05%, + 0.02% slippage per leg on every trade.
  Period   01/01/2020 -> last day with both spot and perpetual data; halves split 01/06/2023.
  PASS only if ALL hold (BTC + ETH portfolio):
           F1 net return on TOTAL capital >= 5% per year (the USDT savings / T-bill alternative)
           F2 positive in both halves
           F3 at least 5 of the 7 calendar years 2020-2026 positive
           F4 worst drawdown of the equity <= 10%
           F5 with costs x 1.5 still >= 3% per year
           F6 no liquidation
  Information only: S1 = always open; each coin alone; funding by year; the last 12 months;
           dollars for $200 and $1,000; the smallest capital Binance's minimum sizes allow.
"""
import json
import os
from datetime import datetime, timezone

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
FD = os.path.join(HERE, "data", "funding")
OUT = os.path.join(HERE, "data", "funding_carry_out.txt")
UTC = timezone.utc
DAY = 86400
T_START, T_MID = datetime(2020, 1, 1, tzinfo=UTC).timestamp(), datetime(2023, 6, 1, tzinfo=UTC).timestamp()
FEE_SPOT, FEE_FUT, SLIP, MAINT = 0.0010, 0.0005, 0.0002, 0.005
ENTER, EXIT_, RESIZE, SIZE_DIV = 0.08, 0.0, 0.20, 1.5
lines = []


def say(s=""):
    print(s, flush=True)
    lines.append(s)


def load(coin):
    sp = np.load(os.path.join(HERE, "data", "crypto_d1", f"{coin}USDT.npy"))
    pk = json.load(open(os.path.join(FD, f"{coin}USDT_perp_1d.json")))
    fr = json.load(open(os.path.join(FD, f"{coin}USDT_funding.json")))
    perp = {int(k[0]) // 1000: (float(k[2]), float(k[4])) for k in pk if int(k[6]) // 1000 < datetime.now(UTC).timestamp()}
    spot = {int(t): float(c) for t, c in zip(sp["time"], sp["close"])}
    days = sorted(set(spot) & set(perp))
    T = np.array(days, dtype=np.int64)
    S = np.array([spot[t] for t in days])
    F = np.array([perp[t][1] for t in days])
    FH = np.array([perp[t][0] for t in days])
    idx = {t: i for i, t in enumerate(days)}
    rate = np.zeros(len(T))                          # sum of funding rates paid during day i
    cash = np.zeros(len(T))                          # sum of rate x mark price (per coin held)
    for e in fr:
        ft = int(e["fundingTime"]) // 1000
        d = (ft - 1) // DAY * DAY                     # an event at 00:00 belongs to the day it closes
        if d in idx:
            i = idx[d]
            r = float(e["fundingRate"])
            mp = float(e.get("markPrice") or 0) or F[i]
            rate[i] += r
            cash[i] += r * mp
    mk = os.path.join(FD, f"{coin}USDT_mark_1d.json")
    FHm = FH.copy()
    if os.path.exists(mk):                           # Binance liquidates on the MARK price
        mh = {int(k[0]) // 1000: float(k[2]) for k in json.load(open(mk))}
        FHm = np.array([mh.get(t, h) for t, h in zip(days, FH)])
    return dict(T=T, S=S, F=F, FH=FH, FHm=FHm, rate=rate, cash=cash, n_events=len(fr))


def simulate(d, rule="S2", cost=1.0, t_from=T_START, t_to=None, liq="last"):
    T, S, F, rate, cash = d["T"], d["S"], d["F"], d["rate"], d["cash"]
    FH = d["FHm"] if liq == "mark" else d["FH"]
    fs, ff = (FEE_SPOT + SLIP) * cost, (FEE_FUT + SLIP) * cost
    i0 = int(np.searchsorted(T, t_from))
    i1 = len(T) if t_to is None else int(np.searchsorted(T, t_to))
    E, Q, on, liq, trades = 1.0, 0.0, False, 0, 0
    s_ref = f_ref = m_ref = fund_since = 0.0
    curve, days_on = [], 0
    for i in range(max(i0, 7), i1):
        if on:
            days_on += 1
            # liquidation check on the day's perpetual high, before today's close
            fut_eq_high = m_ref + Q * (f_ref - FH[i]) + fund_since
            if fut_eq_high <= MAINT * Q * FH[i]:
                liq += 1
                E = Q * S[i] + (E - Q * S[i - 1] - (m_ref + Q * (f_ref - F[i - 1]) + fund_since)) # spot + idle cash
                on, Q = False, 0.0
            else:
                E += Q * (S[i] - S[i - 1]) - Q * (F[i] - F[i - 1]) + Q * cash[i]
                fund_since += Q * cash[i]
        ann = rate[i - 6:i + 1].sum() * 365 / 7
        want = True if rule == "S1" else ((ann > ENTER) if not on else (ann >= EXIT_))
        if on and not want:
            E -= Q * (S[i] * fs + F[i] * ff)
            on, Q, trades = False, 0.0, trades + 1
        elif want and not on:
            Q = E / SIZE_DIV / S[i]
            E -= Q * (S[i] * fs + F[i] * ff)
            on, trades = True, trades + 1
            s_ref, f_ref, m_ref, fund_since = S[i], F[i], 0.5 * Q * F[i], 0.0
        elif on and abs(S[i] / s_ref - 1) > RESIZE:
            q2 = E / SIZE_DIV / S[i]
            E -= abs(q2 - Q) * (S[i] * fs + F[i] * ff)
            Q = q2
            s_ref, f_ref, m_ref, fund_since = S[i], F[i], 0.5 * Q * F[i], 0.0
        curve.append((int(T[i]), E))
    return dict(curve=curve, liq=liq, trades=trades, days_on=days_on)


def perf(curve):
    if len(curve) < 2:
        return dict(ann=float("nan"), total=0.0, dd=0.0)
    t = np.array([c[0] for c in curve])
    e = np.array([c[1] for c in curve])
    yrs = (t[-1] - t[0]) / DAY / 365
    dd = float((e / np.maximum.accumulate(e) - 1).min())
    return dict(ann=(e[-1] / e[0]) ** (1 / yrs) - 1 if yrs > 0 else float("nan"), total=e[-1] / e[0] - 1, dd=dd)


def portfolio(dd_, **kw):
    """50/50 BTC + ETH sub-accounts; returns the combined equity curve and the parts."""
    parts = {c: simulate(d, **kw) for c, d in dd_.items()}
    common = sorted(set.intersection(*(set(t for t, _ in p["curve"]) for p in parts.values())))
    vals = {c: dict(p["curve"]) for c, p in parts.items()}
    return [(t, sum(0.5 * vals[c][t] for c in parts)) for t in common], parts


def fmt(p):
    return f"{100 * p['ann']:+6.2f}%/yr, total {100 * p['total']:+7.1f}%, worst drop {100 * p['dd']:6.2f}%"


if __name__ == "__main__":
    say(__doc__.split("PRE-REGISTRATION")[1].rstrip())
    say("=" * 110)
    data = {c: load(c) for c in ("BTC", "ETH")}
    for c, d in data.items():
        say(f"{c}: {len(d['T'])} common days {datetime.fromtimestamp(int(d['T'][0]), UTC):%d/%m/%Y} -> "
            f"{datetime.fromtimestamp(int(d['T'][-1]), UTC):%d/%m/%Y}, {d['n_events']} funding events")
    say("\nFUNDING PAID TO SHORTS, annualised average by year (before any cost)")
    for c, d in data.items():
        row = []
        for y in range(2020, 2027):
            m = (d["T"] >= datetime(y, 1, 1, tzinfo=UTC).timestamp()) & (d["T"] < datetime(y + 1, 1, 1, tzinfo=UTC).timestamp())
            if m.any():
                row.append(f"{y} {100 * d['rate'][m].mean() * 365:+5.1f}%")
        neg = (d["rate"][d["T"] >= T_START] < 0).mean()
        say(f"  {c}: " + "  ".join(row) + f"   | days with negative funding {100 * neg:.0f}%")

    say("\nREGISTERED RULE S2 (open when 7-day funding > 8%/yr, close below 0), BTC + ETH 50/50")
    curve, parts = portfolio(data, rule="S2")
    P = perf(curve)
    say(f"  whole period: {fmt(P)}; liquidations {sum(p['liq'] for p in parts.values())}; "
        + ", ".join(f"{c} {p['trades']} trades, open {100 * p['days_on'] / max(1, len(p['curve'])):.0f}% of days"
                    for c, p in parts.items()))
    H1 = perf(portfolio(data, rule="S2", t_to=T_MID)[0])
    H2 = perf(portfolio(data, rule="S2", t_from=T_MID)[0])
    say(f"  01/2020-05/2023: {fmt(H1)}")
    say(f"  06/2023-end:     {fmt(H2)}")
    years = {}
    for y in range(2020, 2027):
        c0 = [e for t, e in curve if datetime.fromtimestamp(t, UTC).year == y]
        prev = [e for t, e in curve if datetime.fromtimestamp(t, UTC).year < y]
        if c0:
            years[y] = c0[-1] / (prev[-1] if prev else c0[0]) - 1
    say("  by year: " + "  ".join(f"{y} {100 * r:+.1f}%" for y, r in years.items()))
    C15 = perf(portfolio(data, rule="S2", cost=1.5)[0])
    say(f"  costs x1.5: {fmt(C15)}")
    last = datetime.fromtimestamp(curve[-1][0], UTC)
    L12 = perf(portfolio(data, rule="S2", t_from=last.timestamp() - 365 * DAY)[0])
    say(f"  last 12 months: {fmt(L12)}")
    for cap in (200, 1000):
        say(f"  ${cap}: about ${cap * P['ann']:.0f} per year on average; last 12 months ${cap * L12['total']:+.0f}")

    say("\nINFORMATION ONLY")
    S1 = perf(portfolio(data, rule="S1")[0])
    say(f"  S1 always open, BTC + ETH: {fmt(S1)}")
    for c, d in data.items():
        say(f"  {c} alone, S2: {fmt(perf(simulate(d, rule='S2')['curve']))} | S1: {fmt(perf(simulate(d, rule='S1')['curve']))}")
    try:
        f = json.load(open(os.path.join(FD, "filters.json")))
        for c, d in data.items():
            px = float(d["S"][-1])
            fut = f[f"{c}USDT"]
            q = max(fut["minQty"], fut["minNotional"] / px)
            q = np.ceil(q / fut["stepSize"] - 1e-9) * fut["stepSize"]
            say(f"  {c}: smallest perpetual order {q:g} {c} = ${q * px:.0f} -> smallest capital for this setup "
                f"about ${q * px * SIZE_DIV:.0f}")
    except (OSError, KeyError) as e:
        say(f"  (contract filters not available: {e})")

    crit = {"F1 >= 5% per year": P["ann"] >= 0.05,
            "F2 both halves positive": H1["total"] > 0 and H2["total"] > 0,
            "F3 >= 5 of 7 years positive": sum(r > 0 for r in years.values()) >= 5,
            "F4 worst drop <= 10%": P["dd"] >= -0.10,
            "F5 costs x1.5 >= 3% per year": C15["ann"] >= 0.03,
            "F6 no liquidation": sum(p["liq"] for p in parts.values()) == 0}
    say("\nCRITERIA (written before the data was downloaded)")
    for k, v in crit.items():
        say(f"  {k:32s} {'yes' if v else 'NO'}")
    say(f"  -> {'PASS' if all(crit.values()) else 'FAIL'}")

    say("\nCORRECTION (declared AFTER the run): the only liquidation was ETH on 13/03/2020, when the")
    say("perpetual's last price printed a $323 wick while ETH traded ~$110-134. Binance liquidates on the")
    say("MARK price (an index of spot exchanges), whose high that day was ~$139. Same rule, mark-price check:")
    cm, pm = portfolio(data, rule="S2", liq="mark")
    Pm = perf(cm)
    H1m = perf(portfolio(data, rule="S2", t_to=T_MID, liq="mark")[0])
    H2m = perf(portfolio(data, rule="S2", t_from=T_MID, liq="mark")[0])
    C15m = perf(portfolio(data, rule="S2", cost=1.5, liq="mark")[0])
    ym = {}
    for y in range(2020, 2027):
        c0 = [e for t, e in cm if datetime.fromtimestamp(t, UTC).year == y]
        prev = [e for t, e in cm if datetime.fromtimestamp(t, UTC).year < y]
        if c0:
            ym[y] = c0[-1] / (prev[-1] if prev else c0[0]) - 1
    say(f"  whole period: {fmt(Pm)}; liquidations {sum(p['liq'] for p in pm.values())}")
    say(f"  halves: {fmt(H1m)} | {fmt(H2m)}")
    say("  by year: " + "  ".join(f"{y} {100 * r:+.1f}%" for y, r in ym.items()))
    say(f"  costs x1.5: {fmt(C15m)}")
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print(f"\nsaved {OUT}")
