# Pump.fun step 2: results of the pre-registered paper test

- Run: 28/11/2026 01:49 local, once, read-only.
- Rules file sha256 at run time: a7dfca01a9d021d664a61a02298482632a5abc643eff89d19050483cbc65fc14
- Graduations in the window: 6878

| | Rule / filter | Trades | Win rate | Mean net | Interval | 1st half | 2nd half | Slip ×2 | TP+50 | TP+200 | SL−30 | SL−60 | 0.2 SOL/trade | PASS |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A | Buy the graduation (1 min after) | 6878 | 23% | -9.8% | -11.4% … -8.2% | -9.2% (3402) | -10.4% (3476) | -11.6% | -12.8% | -8.2% | -6.6% | -16.1% | -135.19 SOL | fail |
| B | Buy the survivors (+30 min, price >= P0) | 1907 | 16% | -19.5% | -22.3% … -16.5% | -18.5% (952) | -20.5% (955) | -21.1% | -18.9% | -22.8% | -14.2% | -29.1% | -74.31 SOL | fail |
| C | Buy the dump (-50% of P0 within 60 min) | 5958 | 5% | -36.4% | -37.4% … -35.5% | -36.5% (2909) | -36.4% (3049) | -37.7% | -36.8% | -36.4% | -28.9% | -51.4% | -434.15 SOL | fail |
| F1 | X link is a specific post | 1830 | 25% | -10.1% | -13.9% … -6.1% | -10.3% (892) | -9.9% (938) | -11.9% | -9.6% | -10.7% | -6.4% | -18.9% | -36.98 SOL | fail |
| F2 | Hot post (>= 5 earlier copies) | 118 | 23% | -11.2% | -24.0% … +4.8% | -6.2% (49) | -14.7% (69) | -12.9% | -12.6% | -10.7% | -6.6% | -20.2% | -2.64 SOL | fail |
| F3 | DexScreener boost before entry | 19 | 5% | -33.8% | -43.4% … -10.2% | -43.4% (6) | -29.3% (13) | -35.1% | -31.8% | -28.8% | -27.5% | -49.1% | -1.28 SOL | fail |
| F4 | Hot word in the name | 459 | 28% | -4.9% | -11.8% … +2.3% | -1.6% (227) | -8.0% (232) | -6.8% | -9.1% | -3.5% | -2.2% | -10.4% | -4.47 SOL | fail |
| F5 | >= 30 min to graduate (seen born) | 306 | 20% | -16.7% | -24.5% … -8.8% | -24.0% (130) | -11.2% (176) | -18.3% | -16.4% | -18.4% | -12.3% | -25.4% | -10.19 SOL | fail |
| F6 | Factory creator, >= 5 earlier coins (seen born) | 439 | 17% | -16.6% | -22.0% … -10.8% | -19.8% (186) | -14.2% (253) | -18.2% | -18.7% | -15.2% | -12.6% | -19.2% | -14.57 SOL | fail |
| F7 | Dev buy >= 1 SOL (seen born) | 495 | 24% | -11.6% | -18.2% … -4.9% | -17.3% (175) | -8.5% (320) | -13.4% | -8.7% | -11.5% | -6.3% | -19.0% | -11.51 SOL | fail |

Interval: 98.33% for A–C, 99.29% for F1–F7 (hour-block bootstrap, 10,000 resamples).

## Pass checks (1 = mean > 0 and interval above 0, 2 = both halves, 3 = slip ×2, 4 = ≥ 3 of 4 nearby)

- A: 1 no, 2 no, 3 no, 4 no
- B: 1 no, 2 no, 3 no, 4 no
- C: 1 no, 2 no, 3 no, 4 no
- F1: 1 no, 2 no, 3 no, 4 no
- F2: 1 no, 2 no, 3 no, 4 no
- F3: 1 no, 2 no, 3 no, 4 no
- F4: 1 no, 2 no, 3 no, 4 no
- F5: 1 no, 2 no, 3 no, 4 no
- F6: 1 no, 2 no, 3 no, 4 no
- F7: 1 no, 2 no, 3 no, 4 no

## For information only (does not change pass/fail)

- A: exits {'time': 1432, 'stop': 3353, 'target': 1428, 'missing': 665}; mean without missing-data coins -6.2% (6213 trades)
- B: exits {'stop': 680, 'time': 317, 'missing': 663, 'target': 247}; mean without missing-data coins -6.7% (1244 trades)
- C: exits {'stop': 4945, 'missing': 663, 'time': 47, 'target': 303}; mean without missing-data coins -35.6% (5295 trades)
- F1: exits {'stop': 1140, 'missing': 157, 'time': 91, 'target': 442}; mean without missing-data coins -7.0% (1673 trades)
- F2: exits {'target': 27, 'stop': 72, 'missing': 11, 'time': 8}; mean without missing-data coins -7.9% (107 trades)
- F3: exits {'stop': 16, 'target': 1, 'time': 2}; mean without missing-data coins -33.8% (19 trades)
- F4: exits {'stop': 252, 'target': 115, 'time': 72, 'missing': 20}; mean without missing-data coins -3.1% (439 trades)
- F5: exits {'stop': 203, 'missing': 18, 'target': 54, 'time': 31}; mean without missing-data coins -15.0% (288 trades)
- F6: exits {'time': 113, 'stop': 243, 'target': 65, 'missing': 18}; mean without missing-data coins -15.4% (421 trades)
- F7: exits {'stop': 313, 'time': 56, 'target': 103, 'missing': 23}; mean without missing-data coins -10.1% (472 trades)

## Verdict

**FAIL.** No rule and no filter passed any of the 4 checks.
- Every rule and filter loses money, even without the missing-data coins.
- As the pre-registration says: no graduation bot.

**Sanity check after the run (information only, prices relative to P0, coins with data):**
- The median price is 0.11 × P0 after 10 min, 0.05 × P0 after 60 min, and 0.05 × P0 after 4 h. Only 8% of coins are above P0 after 4 h.
- 85% of coins with data touch 0.5 × P0 within the first hour (rule C triggered on 5,295 of 6,213).
- P0 agrees with the last curve close for most coins (median ratio 1.08), so the drop is real, not a bad first print. About 10% of coins open PumpSwap far above the curve (90th percentile 4.4×), which only affects B and C.
- 1% slippage is generous for coins that had already crashed before entry (thin pools). If anything, rule A is flattered.
