# VP upgrade: HVN / LVN test. Pre-registered rules

- **Status:** APPROVED by the user on 14/12/2026 ("approuved"). Sections 1–7 are the draft exactly as written (draft sha256 e9d2014597234322ff11436ac48a7a3eb899d85ffb7a43a73ec7fd46752e8cc3). Implementation notes (section 8) are added before the run.
- **Why:** the user wants the VP bot to use high-volume nodes (HVN) and low-volume nodes (LVN). Source: a course video on auction theory and volume profile, pasted by the user on 13/12.
- **Change rule:** once approved, these rules are frozen. The test runs once. Any new idea after seeing the results is a new test.

## 1. What the video says, and what is tested

- The market moves from value area to value area. Each value area has a peak, the **HVN** (most accepted price).
- Between two value areas there is a thin zone with little trading, the **LVN**.
- **Video's main claim:** LVNs are good levels to **fade**. Coming up from the lower value area, an LVN acts as a ceiling. Coming down from the upper one, it acts as a floor. This is **rule F**.
- **Other reading of the same picture** (the video's "breaks it, holds it, moves higher", and common VP teaching): once price is accepted past an LVN, it travels fast to the next HVN. This is **rule A**.
- Not tested: the video's real entries read the order book (price ladder). Exness CFDs have no order book. Our Binance order-flow tests in October failed.

## 2. Data

| Symbol | Data | Period |
|---|---|---|
| BTC | Binance spot 1m (`data/binance_1m_2019/`, `data/binance_1m/`), volume = number of trades | 09/2019 – 10/2026 |
| ETH | Binance spot 1m (`data/binance_1m/`) | 10/2023 – 10/2026 |
| Gold | Exness XAUUSDm M1 from the demo MT5, tick volume, each bar's own spread | about 3 years, as far as MT5 serves it |

- **Costs:** BTC spread 0.0119% of price, ETH 0.043% (as in the October studies). Gold uses each bar's own spread. Buys pay the spread at entry, sells pay it at exit.

## 3. HVN and LVN, mechanically

The profile is rebuilt every day at 00:00 UTC from the **previous 5 days that have data**, so nothing from the current day is used.

1. **Bins:** bin size = 0.05 × daily ATR(14). Each 1m bar's volume is spread evenly over the bins between its low and high.
2. **Smoothing:** a 1-2-3-2-1 weighted average over 5 bins.
3. **HVN:** a bin that is the highest within ±3 bins, with volume ≥ 30% of the profile's highest bin.
4. **LVN:** the lowest bin between two neighbouring HVNs, if its volume is ≤ 50% of the smaller of those two HVNs.

Each LVN has a lower HVN and an upper HVN.

## 4. The two rules

Signals are checked on M15 bars of the current UTC day. Stops and targets are then followed on 1m bars.
- If the stop and the target fall in the same 1m bar, the stop counts first.
- One open trade per symbol per rule at a time.
- Gold skips the broker's closed windows (Monday before 02:00, 23:45–00:30).

### Rule F: fade at the LVN (the video)

- **Sell:**
  - An M15 bar opens below the LVN, its high reaches the LVN, and it closes back below the LVN (rejection).
  - Sell at that bar's close.
  - Stop = that bar's high + 0.1 × M15 ATR(14).
  - Target = the lower HVN.
- **Buy:** the mirror image, from above, with the target at the upper HVN.
- **Conditions:**
  - Skip if the target is less than 1R away.
  - One trade per LVN per side per day.
  - Exit after 24 h if neither the stop nor the target is hit.

### Rule A: accepted past the LVN, go to the next HVN

- **Buy:**
  - Two M15 bars in a row close above the LVN, after price was below it.
  - Buy at the second close.
  - Stop = the LVN − 0.1 × M15 ATR(14).
  - Target = the upper HVN.
- **Sell:** the mirror image.
- **Conditions:** the same as rule F (target ≥ 1R, one per LVN per side per day, 24 h exit).

## 5. Pass criteria (each rule separately; 2 rules, so 97.5% intervals)

A rule passes only if ALL are true:

1. Average R per trade after costs > 0, with its 97.5% interval entirely above 0.
   - All symbols pooled.
   - Bootstrap by resampling whole weeks (10,000 resamples, seed 20261213).
2. Average > 0 in both halves of time: trades before vs after the middle trade date.
3. Average > 0 on every symbol with at least 100 trades.
4. Average still > 0 with costs doubled.
5. At least 200 trades.

**For information only:** a 1-day profile instead of 5 days, a fixed 2R target instead of the HVN, and rule F entered at the touch without waiting for the close.

## 6. What happens next

- **A rule passes:**
  - It becomes a new VP / co-pilot setup on the **demo** only.
  - Sizing is a real % of the balance; a trade is skipped when the smallest lot risks too much.
  - Its live results are compared with the test.
- **Nothing passes:**
  - No HVN/LVN setup in the bot.
  - The HVN/LVN levels can still be shown on the app's chart and in co-pilot alerts as information, with no claim that they work.

## 7. Report

For each rule, by symbol and in total:
- trades
- win rate
- average R with its interval
- each half
- doubled costs
- the information-only variants

The result goes to the user in plain language.

## 8. Implementation notes (written 14/12/2026, BEFORE the run)

These notes settle details the rules leave open. They were fixed before any trade result was computed. Script: `vp_lvn_study.py` in the backend folder. Its self-test on made-up data must pass first.

**Data and days**
1. **Sources:**
   - BTC = `data/binance_1m_2019/` + `data/binance_1m/` joined, duplicates dropped.
   - ETH = `data/binance_1m/`.
   - Gold = MT5 `XAUUSDm` M1 from 01/01/2022 to now, read in 30-day pieces. The script stops if the terminal is not on the demo account.
2. **Volume and spread:**
   - Volume = Binance trade count / MT5 tick volume.
   - Spread: BTC = close × 0.000119, ETH = close × 0.00043, gold = the bar's spread × point.
3. **Days:**
   - A day = a UTC calendar day. It "has data" if it has ≥ 60 one-minute bars.
   - Day D's profile uses the 5 most recent days with data before D.
   - Daily ATR(14) = the simple mean of the true ranges of the 14 most recent days with data before D. Each true range uses the previous data day's close.
   - D is traded only if 14 such days exist.

**Profile**

4. **Bins:**
   - Bin size b = 0.05 × daily ATR.
   - The grid starts at floor(lowest low of the 5 days ÷ b) × b.
   - Each bar's volume is split equally over the bins from the bin of its low to the bin of its high, inclusive.
   - A bin's price is its centre.
5. **Smoothing:** weights 1, 2, 3, 2, 1, divided by 9. Outside the grid counts as 0.
6. **HVN:** a bin with smoothed volume > 0 that is ≥ 30% of the highest bin, and that is:
   - strictly higher than the 3 bins below it, and
   - at least as high as the 3 bins above it.
   - Windows are clipped at the grid edges, so equal neighbours give one HVN, at the lowest bin.
7. **LVN:** between two HVNs that are next to each other by price, take the bin with the smallest smoothed volume strictly between them (lowest bin on ties). It is an LVN if that volume ≤ 50% of the smaller of the two HVN volumes.

**Signals**

8. **M15 bars:**
   - Built from 1m bars by floor(time ÷ 900): first open, highest high, lowest low, last close. Spread = that of the last 1m bar.
   - M15 ATR(14) = the simple mean of the true ranges of the 14 M15 bars ending with the signal bar. The series is continuous across days.
   - The signal bar must start in day D.
   - Signal time = the bar's close (start + 900 s).
   - The trade's 1m path starts at the first 1m bar at or after the signal time.
9. **Rule F:**
   - Sell: open < LVN, high ≥ LVN, close < LVN.
   - Buy: open > LVN, low ≤ LVN, close > LVN.
10. **Rule A:** the signal bar is k.
    - Buy: close[k−2] ≤ LVN < close[k−1], and close[k] > LVN.
    - Sell: the mirror image.
    - Bars k−1 and k must both start in day D.
11. **1R check (both rules):**
    - |target − close| ≥ |stop − close|, using the signal bar's close before spread.
    - The target must be on the profit side of the close, and the stop on the loss side.

**Trades**

12. **Outcomes,** with the same mechanics as the October studies (`vp_walkforward_study.outcomes`, without breakeven):
    - Buys pay the spread at entry, sells at exit.
    - The stop counts first when the stop and the target fall in the same 1m bar.
    - A bar that opens beyond the stop fills at its open.
    - Exit at the close of the last 1m bar before entry + 24 h (sells add that bar's spread).
    - R = P&L ÷ the distance from the fill (including a buy's spread) to the stop.
    - A trade whose 24 h would pass the end of the data is dropped.
13. **Order of checks:** signals are walked in time order, per symbol and rule.
    - A signal is skipped if gold's closed window (`vp_walkforward_study.forbidden`) covers its signal time.
    - It is skipped if a trade is still open (exit time = the exit bar + 60 s).
    - It is skipped if that day + LVN + side has already been traded.
    - A signal skipped because a trade was open does not use up its LVN.

**Statistics**

14. **Bootstrap:**
    - Weeks = Monday-based UTC weeks of the entry time.
    - 10,000 resamples of whole weeks, with replacement, seed 20261213.
    - The statistic is the average R of all trades in the resampled weeks.
    - Interval = the 1.25th to 98.75th percentiles.
15. **Halves:** the rule's pooled trades sorted by entry time. The first ⌈n/2⌉ trades vs the rest.
16. **Costs doubled:** every spread × 2, with the whole simulation run again, so trade overlaps can change.

**Information-only variants**

17. Each changes one thing:
    - (a) the profile uses the 1 most recent data day;
    - (b) the same trades exit at a fixed 2R target instead of the HVN;
    - (c) rule F entered at the touch:
      - A sell limit at the LVN fills in the first 1m bar of an M15 bar that opened below the LVN and whose high reaches it. Buys are the mirror image.
      - Stop = LVN ± 1 × M15 ATR(14) of the previous M15 bar.
      - The same HVN target and 1R check apply.
      - The path starts at the fill bar, so a fill bar that also reaches the stop counts as a stop.
18. **`--datacheck`** may show only data facts: bars, days, gaps, HVN and LVN counts per day, and signal counts. It shows no R, profit or win rate.
19. **Ties and the touch variant** (settled while writing the script, before any data was loaded):
    - Signals in the same minute are taken in order of LVN price, buys before sells.
    - In variant (c), the fill bar can count a stop but not a target: we cannot know whether the target came before the fill inside that minute.
    - Self-test passed 14/12 before the data check.

## 9. Result (run once, 14/12/2026 01:10 UTC, rules sha256 c75d6d6c…)

- **Both rules FAIL.** Full output: `data/vp_lvn_out.txt`.
- **Rule F** (fade at the LVN): 1,460 trades, −0.112R per trade, 97.5% interval −0.240..+0.026, 20% wins. Negative on every symbol and in both halves.
- **Rule A** (through the LVN): 1,415 trades, −0.069R per trade, interval −0.221..+0.097. ETH −0.32R (significant); BTC +0.06R (not proven).
- **Both:** 2026 positive (+0.33R / +0.28R), 2024–2025 the worst years. All information-only variants negative.
- **So:** no HVN/LVN setup in the bot.

## 10. After the result (14/12/2026)

- Told the user both rules failed. They asked: "show hvn and lvn on the chart and alerts and use them in take decisions and open trades", then chose "Add LVN trades" (rule F) over filtering the VAH/VAL alerts.
- **Built on demo, at the user's request, knowing the result:**
  - `features/vp_copilot/nodes.py` = this test's maths. Every co-pilot alert stores the day's HVN/LVN (`cp_alerts.nodes`), which are shown on the app chart, in the alert card, in "Levels now" and on Telegram.
  - Rule F is a second co-pilot alert family (`cp_alerts.setup = 'lvn'`), with its own one-at-a-time limit, separate from VAH/VAL. The VP bot trades it as setup `lvn`, with MT5 comment `VP-LVN buy #id`, the alert stop, the HVN target and a 24 h exit.
- **Checks:** `SESSION_HANDOFF/scripts/test_cp_lvn.py`.
  - The live code reproduces this test on the gold data exactly: 446 trades, the same times and R (−0.131).
  - MT5 M15 bars equal the M15 bars built from M1 (gold and BTC, 30 days).
  - Live signals equal the study's signals on Exness BTC and gold.
- **Known deviation:** live BTC uses Exness tick volume; this test used Binance trade counts.
