"""The user's MANUAL volume-profile method, written as exact rules (2026-10-26).

In the user's own words (26/10/2026):
  entry  "when price is around VAH or VAL I watch how price moves and wait for clear
          confirmations like engulfing, price rejection ... then I enter"
  win    "I exit when price approaches important levels like VAH, VAL and sometimes POC"
  loss   "when I sell from VAH and price goes clearly above VAH with big candles, a breakout
          or a BOS, I exit before things get worse"

Which profile: the user's 21 real entries (12-23/10/2026) sit closest to the edges of a
multi-day profile. "Last 3 days" put 38% of them within 1 ATR of the edge they traded vs 16%
at random times; the previous UTC day (the bot's profile) 29% vs 22%; short windows (6-12 h)
were no better than random. So the levels are a rolling 3-day profile (last 4,320 M1 bars
for crypto, last 4,140 for gold = about 3 trading days), recomputed every full hour, with the
bot's own profile maths (60 rows, 70% value area).

Rules on M5 candles (the user's entries were placed near M5 closes); A = M15 ATR(14):
  SELL at VAH (BUY at VAL is the mirror)
    touch      candle high >= VAH - 0.25 A
    held       candle close <= VAH, and close > POC
    confirm    bearish rejection: red, upper wick >= 50% of the range, range >= 0.2 A
               OR bearish engulfing: previous candle green, this one red, open >= previous
               close, close <= previous open
    entry      at the confirmation close (buys pay the spread at entry, sells at exit)
    stop       above the higher high of the last 2 candles + 0.1 A ("breakout beyond the
               level" = give up); skipped if the stop is < 0.25 A or > 2 A away
    target     the POC (the first important level); skipped if the POC is < 1R away
    time stop  24 h; one position at a time per symbol; levels frozen at entry
"""
import numpy as np

ROWS, VA = 60, 0.70
TOUCH, CONF_RANGE, WICK, SL_BUF, MIN_R, MAX_R, MIN_REWARD = 0.25, 0.20, 0.50, 0.10, 0.25, 2.0, 1.0


def vprofile(low, high, w, rows=ROWS, value_area=VA):
    """Same result as features.volume_profile.profile.compute_profile, vectorized.
    Returns (poc, vah, val) or None."""
    lo, hi = float(low.min()), float(high.max())
    if hi <= lo or w.sum() <= 0:
        return None
    step = (hi - lo) / rows
    keep = w > 0
    l, h, v = low[keep], high[keep], w[keep]
    hist = np.zeros(rows)
    flat = h <= l
    if flat.any():
        np.add.at(hist, np.minimum(((l[flat] - lo) / step).astype(int), rows - 1), v[flat])
    l, h, v = l[~flat], h[~flat], v[~flat]
    r_lo = lo + np.arange(rows) * step
    ov = np.minimum(h[:, None], r_lo[None, :] + step) - np.maximum(l[:, None], r_lo[None, :])
    hist += ((v / (h - l))[:, None] * np.clip(ov, 0, None)).sum(0)
    poc_i = int(hist.argmax())
    target = hist.sum() * value_area
    up = dn = poc_i
    acc = hist[poc_i]
    while acc < target and (up < rows - 1 or dn > 0):
        above = hist[up + 1:up + 3].sum() if up < rows - 1 else -1.0
        below = hist[max(dn - 2, 0):dn].sum() if dn > 0 else -1.0
        if above >= below:
            n = min(2, rows - 1 - up)
            acc += hist[up + 1:up + 1 + n].sum()
            up += n
        else:
            n = min(2, dn)
            acc += hist[dn - n:dn].sum()
            dn -= n
    return lo + (poc_i + 0.5) * step, lo + (up + 1) * step, lo + dn * step


def resample(m1, sec):
    g = m1["time"] // sec
    s = np.r_[0, np.nonzero(np.diff(g))[0] + 1]
    e = np.r_[s[1:] - 1, len(m1) - 1]
    out = np.zeros(len(s), dtype=[("time", "i8"), ("open", "f8"), ("high", "f8"), ("low", "f8"),
                                  ("close", "f8"), ("spread", "f8")])
    out["time"] = g[s] * sec
    out["open"], out["close"] = m1["open"][s], m1["close"][e]
    out["high"], out["low"] = np.maximum.reduceat(m1["high"], s), np.minimum.reduceat(m1["low"], s)
    out["spread"] = m1["spread"][e]
    return out


def hourly_levels(m1, n_bars):
    """{hour start: (poc, vah, val)} from the last n_bars M1 bars that ENDED before that hour."""
    hours = np.unique(m1["time"] // 3600 * 3600)
    out = {}
    for H in hours:
        j = int(np.searchsorted(m1["time"], H))           # bars strictly before H
        if j < n_bars:
            continue
        w = m1[j - n_bars:j]
        p = vprofile(w["low"], w["high"], w["w"])
        if p is not None:
            out[int(H)] = p
    return out


def signals(m5, atr_at, levels, confirm=True, forbidden=None):
    """Candidate entries. m5: M5 bars; atr_at(t_close) -> M15 ATR; levels: hourly_levels output.
    Returns dicts with t (bar close), side, entry (bid close), stop, poc, vah, val, A, spread."""
    out = []
    O, H, L, C = m5["open"], m5["high"], m5["low"], m5["close"]
    for k in range(1, len(m5)):
        tc = int(m5["time"][k]) + 300
        lv = levels.get(tc // 3600 * 3600)
        if lv is None:
            continue
        if forbidden is not None and forbidden(tc):
            continue
        poc, vah, val = lv
        A = atr_at(tc)
        if not A or A <= 0:
            continue
        o, h, l, c, rng = O[k], H[k], L[k], C[k], H[k] - L[k]
        po, pc = O[k - 1], C[k - 1]
        # SELL at VAH
        if h >= vah - TOUCH * A and poc < c <= vah:
            rej = c < o and (h - max(o, c)) >= WICK * rng and rng >= CONF_RANGE * A
            eng = pc > po and c < o and o >= pc and c <= po
            if rej or eng or not confirm:
                out.append(dict(t=tc, side=-1, entry=c, stop=max(h, H[k - 1]) + SL_BUF * A, poc=poc, vah=vah,
                                val=val, A=A, spread=float(m5["spread"][k]), kind="rejection" if rej else "engulfing" if eng else "touch"))
                continue
        # BUY at VAL
        if l <= val + TOUCH * A and val <= c < poc:
            rej = c > o and (min(o, c) - l) >= WICK * rng and rng >= CONF_RANGE * A
            eng = pc < po and c > o and o <= pc and c >= po
            if rej or eng or not confirm:
                out.append(dict(t=tc, side=1, entry=c, stop=min(l, L[k - 1]) - SL_BUF * A, poc=poc, vah=vah,
                                val=val, A=A, spread=float(m5["spread"][k]), kind="rejection" if rej else "engulfing" if eng else "touch"))
    return out


def geometry(s, target="poc"):
    """Fill price, risk and target for a signal; None if the trade is skipped by the rules."""
    buy = s["side"] == 1
    fill = s["entry"] + (s["spread"] if buy else 0.0)          # buys at the ask
    risk = (fill - s["stop"]) if buy else (s["stop"] - fill)
    if risk < MIN_R * s["A"] or risk > MAX_R * s["A"]:
        return None
    if target == "poc":
        tgt = s["poc"]
    elif target == "edge":
        tgt = s["vah"] if buy else s["val"]
    else:                                                     # fixed multiple of R
        tgt = fill + float(target) * risk if buy else fill - float(target) * risk
    reward = (tgt - fill) if buy else (fill - tgt)
    if reward < MIN_REWARD * risk:
        return None
    return fill, risk, tgt
