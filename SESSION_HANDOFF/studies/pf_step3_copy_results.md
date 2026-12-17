# Pump.fun step 3: results of the pre-registered copy-trading paper test

- Run: 03/12/2026 17:02 local, once, read-only.
- Rules file sha256 at run time: 62762748a220723116974bb3b1dba91016c0a8888bd58b330c1b956f963ca1a9
- Coins: 2569 fully read (learn 17–21/11: 1322, test 22–26/11: 1247); reader status {'done': 2569, 'nocurve': 42}; coins with unreadable transactions: 0
- Trades read: 250435

| | Rule | Wallets chosen | Used in test | Test trades | Win rate | Mean net | 98.33% interval | 22–24/11 | 25–26/11 | Slip ×2 | Delay 10 s | Delay 1 s (info) | 0.2 SOL/trade | PASS |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| K1 | Copyable wallets (>= 5 learn copies, mean > 0) | 93 | 43 | 227 | 25% | -3.9% | -12.7% … +7.2% | -7.4% (134) | +1.1% (93) | -5.9% | -8.9% | -3.8% | -1.79 SOL | fail |
| K2 | Top 10 copyable (>= 10 learn copies) | 10 | 7 | 65 | 29% | -0.7% | -26.7% … +38.3% | -7.2% (36) | +7.4% (29) | -2.7% | -11.3% | -0.7% | -0.09 SOL | fail |
| K3 | Smart money by own profit (>= 5 coins, total > 0, >= 60% of coins) | 69 | 34 | 370 | 22% | -6.6% | -11.1% … -1.6% | -5.5% (232) | -8.3% (138) | -8.4% | -9.7% | -6.7% | -4.85 SOL | fail |

## Pass checks (1 = mean > 0 and interval above 0, 2 = both parts, 3 = slip ×2, 4 = delay 10 s, 5 = ≥ 30 trades)

- K1: 1 no, 2 no, 3 no, 4 no, 5 yes
- K2: 1 no, 2 no, 3 no, 4 no, 5 yes
- K3: 1 no, 2 no, 3 no, 4 no, 5 yes

## For information only (does not change pass/fail)

- K1: exits {'wallet sold': 216, '60 min': 9, 'graduated': 2}
- K2: exits {'wallet sold': 41, '60 min': 21, 'graduated': 3}
- K3: exits {'wallet sold': 353, '60 min': 17}
- Reverse direction (wallets chosen on 22–26/11, copied on 17–21/11):
  - K1: 125 wallets, 252 trades, win 21%, mean -12.6%
  - K2: 10 wallets, 86 trades, win 29%, mean -1.8%
  - K3: 80 wallets, 467 trades, win 25%, mean -6.7%
