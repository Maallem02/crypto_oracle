# Pump.fun step 4: results of the pre-registered sniping paper test

- Run: 30/11/2026 00:35 local, once, read-only.
- Rules file sha256 at run time: 65bdf3c6f81cc4122e8228e84cc98dc32653434e7de8c3543adb391998dde408
- Sampled coins: 2611 (graduated: 35, fetch failed: 42)

| | Rule / filter | Trades | Win rate | Mean net | Interval | 1st half | 2nd half | Slip ×2 | TP+50 | TP+200 | SL−30 | SL−60 | No-trade = stop | 0.2 SOL/trade | PASS |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| S1 | First-minute sniper, worst price (high) | 2611 | 3% | -20.5% | -21.6% … -19.3% | -21.3% (1338) | -19.6% (1273) | -22.0% | -20.6% | -20.3% | -17.5% | -23.9% | -25.8% | -106.81 SOL | fail |
| S2 | One-minute-late sniper | 2611 | 4% | -9.0% | -9.9% … -8.1% | -8.8% (1338) | -9.2% (1273) | -10.8% | -9.2% | -8.7% | -8.4% | -9.9% | -25.7% | -47.16 SOL | fail |
| G1 | Dev buy >= 1 SOL | 545 | 4% | -31.4% | -33.7% … -28.8% | -31.5% (257) | -31.3% (288) | -32.8% | -31.3% | -31.2% | -26.6% | -35.7% | -31.5% | -34.22 SOL | fail |
| G2 | No dev buy | 555 | 0% | -9.8% | -11.2% … -8.5% | -10.1% (229) | -9.5% (326) | -11.6% | -9.2% | -9.8% | -9.0% | -10.8% | -32.6% | -10.87 SOL | fail |
| G3 | X link is a specific post | 1067 | 1% | -16.9% | -18.9% … -15.0% | -16.6% (498) | -17.1% (569) | -18.5% | -16.7% | -16.8% | -14.9% | -18.8% | -25.6% | -35.99 SOL | fail |
| G4 | No X link | 996 | 4% | -23.8% | -26.0% … -21.4% | -25.7% (560) | -21.3% (436) | -25.3% | -24.1% | -23.6% | -19.9% | -28.8% | -26.0% | -47.34 SOL | fail |
| G5 | Hot word in the name | 533 | 2% | -18.0% | -21.2% … -14.9% | -18.3% (299) | -17.5% (234) | -19.6% | -18.3% | -17.4% | -15.3% | -22.7% | -26.0% | -19.15 SOL | fail |
| G6 | Factory creator (>= 5 earlier coins) | 1453 | 2% | -20.1% | -22.1% … -18.2% | -21.0% (730) | -19.3% (723) | -21.7% | -20.4% | -19.9% | -17.0% | -23.7% | -27.9% | -58.55 SOL | fail |
| G7 | First-time creator | 814 | 3% | -21.8% | -23.9% … -19.6% | -23.2% (440) | -20.1% (374) | -23.3% | -21.6% | -21.6% | -18.9% | -25.2% | -24.2% | -35.45 SOL | fail |
| S0 | INFO ONLY: first trade of the creation minute (open) | 2611 | 10% | -8.9% | -10.4% … -7.4% | -9.3% (1338) | -8.4% (1273) | -10.7% | -10.2% | -7.0% | -7.9% | -10.2% | -14.2% | -46.39 SOL | info |

Interval: 97.5% for S1–S2 (and S0), 99.29% for G1–G7 (hour-block bootstrap, 10,000 resamples).

## Pass checks (1 = mean > 0 and interval above 0, 2 = both halves, 3 = slip ×2, 4 = ≥ 3 of 4 nearby, 5 = no-trade coins as stops)

- S1: 1 no, 2 no, 3 no, 4 no, 5 no
- S2: 1 no, 2 no, 3 no, 4 no, 5 no
- G1: 1 no, 2 no, 3 no, 4 no, 5 no
- G2: 1 no, 2 no, 3 no, 4 no, 5 no
- G3: 1 no, 2 no, 3 no, 4 no, 5 no
- G4: 1 no, 2 no, 3 no, 4 no, 5 no
- G5: 1 no, 2 no, 3 no, 4 no, 5 no
- G6: 1 no, 2 no, 3 no, 4 no, 5 no
- G7: 1 no, 2 no, 3 no, 4 no, 5 no

## For information only (does not change pass/fail)

- S1: exits {'stop': 855, 'missing': 42, 'no trades': 369, 'time': 1308, 'target': 37}; trades in coins that graduated: 35
- S2: exits {'no trades': 1148, 'missing': 42, 'time': 1125, 'target': 57, 'stop': 239}; trades in coins that graduated: 35
- G1: exits {'missing': 21, 'time': 238, 'stop': 273, 'target': 11, 'no trades': 2}; trades in coins that graduated: 10
- G2: exits {'no trades': 334, 'time': 179, 'stop': 40, 'missing': 2}; trades in coins that graduated: 5
- G3: exits {'no trades': 246, 'time': 576, 'stop': 233, 'target': 9, 'missing': 3}; trades in coins that graduated: 8
- G4: exits {'time': 433, 'stop': 479, 'target': 20, 'no trades': 58, 'missing': 6}; trades in coins that graduated: 10
- G5: exits {'no trades': 113, 'time': 245, 'stop': 169, 'target': 6}; trades in coins that graduated: 6
- G6: exits {'no trades': 296, 'time': 586, 'stop': 547, 'target': 22, 'missing': 2}; trades in coins that graduated: 11
- G7: exits {'stop': 221, 'missing': 29, 'time': 499, 'no trades': 53, 'target': 12}; trades in coins that graduated: 21
- S0: exits {'stop': 508, 'missing': 42, 'no trades': 369, 'time': 1529, 'target': 163}; trades in coins that graduated: 35

## Verdict

**FAIL.** No rule and no filter passed any of the 5 checks.
- As the pre-registration says: no sniping bot.
- Even S0 (the price of the very first trade, roughly what the fastest bots get) loses −8.9% per trade. Being faster would not fix it.
- The costs-only treatment of no-trade coins (44% of coins have no trade after the first minute) *helps* these numbers. Counting them as stops makes every line worse (−25% or so).
- Note: the entry-candle stop clarification (rules section 8) was made before the run, after the self-test found it.
