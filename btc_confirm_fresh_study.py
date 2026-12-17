"""BTC "confirm + 3R" on FRESH data (2026-10-26). Read-only. Output: data/btc_confirm_fresh_out.txt.

Why: the VP walk-forward (vp_walkforward_study.py, FAIL overall) chose, in all 4 BTC folds, the
user's confirmation setup with a 3R target, and it made +0.069R per trade on BTC's unseen
months (790 trades, range -0.028..+0.164, not proven). That hint was found by searching, so it
may only be judged on data no study has used: Binance BTCUSDT 1m, 10/2019 -> 09/2023
(downloaded 26/10/2026 into data/binance_1m_2019/, sha256-verified, AFTER this text was written).

PRE-REGISTRATION (written before the old data was downloaded or looked at)
  Rule     exactly as in vp_walkforward_study.py, BTC:
           previous UTC day profile (production compute_profile, 60 rows, 70%, weighted by
           Binance trade count); M15 candles, A = ATR(14) M15;
           CONFIRM setup: SELL when the candle's high >= VAH - 0.25 A, POC < close <= VAH, and it
           is a bearish rejection (red, upper wick >= 50% of range, range >= 0.2 A) or a bearish
           engulfing; BUY = the mirror at VAL; stop beyond the extreme of the last 2 candles
           + 0.1 A, only if 0.25-4 A away; filter: spread < 10% of the stop;
           target 3R, no breakeven, 96 h max; entry at the confirmation close; buys pay the
           spread at entry, sells at exit; stop first when both share a minute; gaps fill at the
           open; one position at a time.
  Costs    0.0119% of price per round trip (the same as every BTC study), x1.5 for P4.
  Period   01/10/2019 -> 30/09/2023, halves split at 01/10/2021.
  PASS only if ALL hold:
           P1 at least 200 trades
           P2 average R > 0 with the 90% bootstrap range above 0
           P3 total R positive in BOTH halves
           P4 average R still > 0 with costs x 1.5
  Information only (not used to pass): the other BTC choice of the walk-forward
           (re-entry + confirm, first per edge, 3R, breakeven at +1R); confirm with no filter;
           the live VP settings (re-entry + POC bounce, spread + first, 2R); results by year.
"""
import os
import sys
from datetime import datetime, timezone

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vp_long_history_study as VLH
import vp_walkforward_study as WF

UTC = timezone.utc
OUT = os.path.join(HERE, "data", "btc_confirm_fresh_out.txt")
T0, MID, T1 = (datetime(y, 10, 1, tzinfo=UTC) for y in (2019, 2021, 2023))
lines = []


def say(s=""):
    print(s, flush=True)
    lines.append(s)


def summary(rs, label):
    R = np.array([r for _, r in rs])
    if not len(R):
        say(f"  {label}: no trades")
        return None
    boot = np.random.default_rng(7).choice(R, (4000, len(R))).mean(1)
    eq = np.cumsum(R)
    dd = float((eq - np.maximum.accumulate(np.r_[0, eq])[1:]).min())
    w = R[R > 0]
    say(f"  {label}: {len(R)} trades, avg {R.mean():+.3f}R (90% range {np.percentile(boot, 5):+.3f}.."
        f"{np.percentile(boot, 95):+.3f}), total {R.sum():+.1f}R, win {100 * len(w) / len(R):.0f}%, max DD {dd:.1f}R")
    return dict(n=len(R), avg=R.mean(), lo=np.percentile(boot, 5), total=R.sum())


if __name__ == "__main__":
    say(__doc__.split("PRE-REGISTRATION")[1].rstrip())
    say("=" * 110)
    VLH.DATA = os.path.join(HERE, "data", "binance_1m_2019")
    m1 = WF.binance_m1("BTCUSDT", 0.000119)
    m1 = m1[m1["time"] < T1.timestamp()]
    say(f"data: {len(m1):,} M1 bars {datetime.fromtimestamp(int(m1['time'][0]), UTC):%d/%m/%Y} -> "
        f"{datetime.fromtimestamp(int(m1['time'][-1]), UTC):%d/%m/%Y %H:%M}, gaps > 5 min: {int((np.diff(m1['time']) > 300).sum())}")
    WF.START = T0
    sig = WF.gen_signals(m1, False)
    R1, X1 = WF.outcomes(m1, sig, 1.0)
    R15, X15 = WF.outcomes(m1, sig, 1.5)
    t = np.array([s["t"] for s in sig])
    si = np.array([s["si"] for s in sig])
    fm = WF.masks(sig)
    a, b = T0.timestamp(), T1.timestamp()
    say(f"{len(sig)} signals ({', '.join(f'{WF.SETUPS[k]} {int((si == k).sum())}' for k in range(4))})")
    V3 = WF.VARS.index((0.0, 3.0, False))
    SPREAD = WF.FILTERS.index("spread<10%")
    main = WF.run(t, si, fm, R1, X1, {3}, SPREAD, V3, a, b)
    say("\nREGISTERED RULE: confirm, spread < 10%, 3R")
    res = summary(main, "all")
    h1 = summary([x for x in main if x[0] < MID.timestamp()], "  10/2019-09/2021")
    h2 = summary([x for x in main if x[0] >= MID.timestamp()], "  10/2021-09/2023")
    c15 = summary(WF.run(t, si, fm, R15, X15, {3}, SPREAD, V3, a, b), "costs x1.5")
    for y in range(2019, 2024):
        summary([x for x in main if datetime.fromtimestamp(x[0], UTC).year == y], f"  {y}")
    say("\nINFORMATION ONLY")
    summary(WF.run(t, si, fm, R1, X1, {0, 3}, WF.FILTERS.index("first per edge"), WF.VARS.index((0.0, 3.0, True)), a, b),
            "re-entry + confirm, first per edge, 3R, BE@1R")
    summary(WF.run(t, si, fm, R1, X1, {3}, 0, V3, a, b), "confirm, no filter, 3R")
    summary(WF.run(t, si, fm, R1, X1, WF.SETS[WF.LIVE[0]][1], WF.LIVE[1], WF.LIVE[2], a, b), "live VP settings (re-entry+POC, spread+first, 2R)")
    crit = {"P1 >= 200 trades": res is not None and res["n"] >= 200,
            "P2 avg > 0, range above 0": res is not None and res["lo"] > 0,
            "P3 both halves positive": bool(h1 and h2 and h1["total"] > 0 and h2["total"] > 0),
            "P4 costs x1.5 still positive": c15 is not None and c15["avg"] > 0}
    say("\nCRITERIA (written before the data was downloaded)")
    for k, v in crit.items():
        say(f"  {k:30s} {'yes' if v else 'NO'}")
    say(f"  -> {'PASS' if all(crit.values()) else 'FAIL'}")
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print(f"\nsaved {OUT}")
