# Pump.fun step 2: paper test of graduation trading. Pre-registered rules

- **Status:** APPROVED by the user on 28/11/2026 ("start with current rules"). Sections 1–7 are the draft exactly as written (draft sha256 c80b654f60b560669a6cd9cb04c182784338373d80b521694edf8f3bada68657). Section 8 was added on 28/11, before the run.
- **Written:** 27/11/2026, before looking at any price result. Nothing in the recorded prices was opened to choose these numbers.
- **Change rule:** once approved, these rules are frozen. The test runs once. Any new idea after seeing the results is a new test on new data only.

## 1. Data

- **Coins:** every graduation recorded from 17/11/2026 05:19 to 27/11/2026 00:00 (local time, UTC+1). Every 1,000-minute PumpSwap window is complete by the time of the run.
- **Prices:** GeckoTerminal 1-minute candles in USD, already saved by the recorder. This covers the PumpSwap pool from 2 min before graduation to 1,000 min after, plus the curve candles.
- **Two halves:**
  - First half: graduations on 17/11–21/11.
  - Second half: graduations on 22/11–26/11.
- **Graduation time:** when the recorder received the "migrate" message.
- **Graduation price (P0):** the open of the first PumpSwap candle that starts in the graduation minute or later.

## 2. Costs and fills (the same for every rule)

**Trade size:** 0.2 SOL per trade, one trade per coin per rule.

**Fees per side (buy and sell each):**

| Cost | Per side | Source |
|---|---|---|
| PumpSwap fee | 1.25% | Highest tier, used just after graduation (pump.fun fee schedule: 1.25% at 0–420 SOL market cap, falling as market cap rises). The highest tier is used for the whole trade. |
| PumpPortal | 0.5% | Local API, where the user keeps the key |
| Solana network and priority fee | 0.0002 SOL (≈0.1%) | |
| Slippage | 1% | Covers price impact and the price moving while the order lands |
| **Total** | **≈2.85%** | **≈5.7% per round trip** |

**Fill rules:**
- **Buy:** at the open of the entry candle, +1% slippage. For rule C, at the trigger level +1%.
- **Target:** filled at the target price −1%.
- **Stop:** filled at the stop price −1%. If a candle opens below the stop, the fill is that open −1%.
- **Time exit:** filled at the close of the last candle −1%.
- **Stop and target in the same candle:** the stop is assumed to come first.
- **Entry candle:** only the stop is checked.

**Missing data never helps:** a coin with no PumpSwap candle within 5 minutes after graduation, or no candles at all, is counted as a stop-loss loss.

## 3. The three rules

| | Rule | Entry | Exit (first one hit) |
|---|---|---|---|
| A | **Buy the graduation** | Open of the first candle starting ≥ 60 s after graduation (our delay) | Target +100%, stop −40%, or 4 h after entry |
| B | **Buy the survivors** | 30 min after graduation, only if the price is ≥ P0 (otherwise no trade) | Target +100%, stop −40%, or 4 h after entry |
| C | **Buy the dump** | Within the first 60 min, if the price touches 50% of P0: buy at that level | Target +100% (= back to P0), stop −40%, or 4 h after entry |

## 4. Filters (extra questions, tested on rule A trades only)

Each filter uses only information known at the moment of entry.

| | Filter | Coins |
|---|---|---|
| F1 | The coin's X link is a specific post | all |
| F2 | That post was already copied by ≥ 5 other coins before this graduation (a "hot post") | all |
| F3 | A paid DexScreener boost was seen before entry | all |
| F4 | The coin's name has a hot word: in ≥ 8 new coins in the previous hour and ≥ 3× its normal hourly rate over the previous 24 h | all |
| F5 | The coin took ≥ 30 min from creation to graduation (organic rather than engineered) | seen born only (~22%) |
| F6 | The creator had already made ≥ 5 coins (a coin factory). Expected to be worse. | seen born only |
| F7 | The dev buy was ≥ 1 SOL | seen born only |

## 5. Pass criteria

A rule passes only if ALL four are true:

1. The average net result per trade is > 0, and its confidence interval is entirely above 0.
   - For the rules, the interval is 98.3%: 95% split over 3 rules.
   - For the filters, the interval is 99.3%: 95% split over 7 filters.
   - Bootstrap by resampling whole hours, because coins in the same hour move together.
2. The average is > 0 in BOTH halves.
3. The average is still > 0 with slippage doubled (2% per side).
4. The average is > 0 in at least 3 of these 4 nearby settings, changed one at a time:
   - target +50%
   - target +200%
   - stop −30%
   - stop −60%

A filter passes if rule A restricted to that filter passes all four.

## 6. What happens next

- **Nothing passes:** no graduation bot. The result is reported as it is.
- **Something passes:** the bot runs live on paper for 3 weeks, with real-time prices and our real delay measured. It must stay positive after costs.
  - Before that, a limit on how many trades can be open at once is set, because rule A alone would mean ~700 trades a day.
  - Only after that comes any talk of real money: step 5, the user's own wallet, started by the user.

## 7. Report

For each rule and filter, the report will show:
- number of trades
- win rate
- average net % per trade, with its interval
- each half
- the four nearby settings
- doubled slippage
- what 0.2 SOL per trade would have made

The result goes to the user in plain language, whatever it is.

## 8. Implementation notes (written 28/11/2026, BEFORE the run)

These notes settle the details the rules above leave open. They were fixed before any trade result was computed. The only data looked at was how complete the data is (no prices).

**Data check (no prices):**
- 6,878 graduations in the window.
- 631 have no PumpSwap pool on GeckoTerminal ("no PumpSwap pool listed yet" after all tries), and 3 have empty candle sets.
- 28 coins' first PumpSwap candle starts more than 5 min after graduation.
- These coins are all "missing data" and are counted as stop losses, as section 2 says.

**Prices and costs:**
1. **Graduation time** = the first "migrate" message for the coin (115 coins have two).
2. **P0** = the open of the first PumpSwap candle starting at or after the graduation minute (graduation time rounded down to the minute).
   - "Within 5 minutes" means that candle starts no later than graduation time + 300 s. If not, the coin is missing data.
3. **Missing data** is a stop-loss loss in all three rules, and in every filter the coin meets. The loss uses the stop and slippage of the setting being tested.
   - Rule A with no candle at all from 60 s after graduation is also missing data.
4. **Reference price** for target and stop = the entry candle open (rules A and B) or the trigger level (rule C), before slippage.
5. **Entries:**
   - **A:** the first candle starting ≥ graduation + 60 s.
   - **B:** the first candle starting ≥ graduation + 1,800 s. Trade only if its open ≥ P0. If there is no such candle, no trade.
   - **C:** scan the candles from the P0 candle to those starting before graduation + 3,600 s. The first one with low ≤ 0.5 × P0 is the entry candle, and the entry is at 0.5 × P0 (+ slippage).
6. **Exits:**
   - **Entry candle:** if low ≤ stop, exit at the stop (or at the open if the open is below the stop) − slippage. Nothing else is checked on it.
   - **Each later candle starting before entry candle start + 14,400 s:**
     - If open ≤ stop, exit at the open − slippage.
     - Else if low ≤ stop, exit at the stop − slippage.
     - Else if high ≥ target, exit at the target − slippage.
   - **Otherwise (time exit):** the close of the last such candle − slippage, or the entry candle close if there is none.
   - Minutes with no candle had no trades.
7. **Net result per trade** = (exit fill ÷ entry fill) × (1 − 0.0175)² − 1 − 2 × 0.0002 SOL ÷ 0.2 SOL.
   - 0.0175 = 1.25% PumpSwap + 0.5% PumpPortal.
   - Prices are in USD. SOL's own move during the trade is ignored.
8. **Halves** are by local date (UTC+1) of graduation.

**Statistics:**
9. **Bootstrap:** 10,000 resamples of whole UTC graduation hours, with seed 20261128, using percentile intervals.
   - Two-sided 98.33% for the rules and 99.29% for the filters.
   - Pass needs the lower end > 0.
10. **Win rate** = the share of trades with net > 0.
11. **SOL result** = the sum of net × 0.2 SOL.

**Filters (applied to rule A trades):**
- **F1:** the coin's pf_social x_kind = 'tweet'.
- **F2:** the same (handle, post id) is linked by ≥ 5 other coins whose time is before this graduation.
  - A coin's time is its creation time for feed coins, and its graduation time for coins read from Solana. This is the same as the app's hot-post count.
- **F3:** a DexScreener 'boost' row was seen before the entry candle start.
- **F4:** a word comes from the app's own word splitter (`social._words(name, symbol)`). It is hot if both are true:
  - ≥ 8 feed coins (pf_tokens) created in the hour before entry contain it;
  - that count is ≥ 3 × max(count in the 24 h before entry ÷ hours listened in those 24 h, 0.5). This is the app's "× normal" formula.
  - The coin's name comes from pf_tokens or pf_chain.
- **F5:** graduation − creation ≥ 1,800 s. Feed coins only.
- **F6:** the creator has ≥ 5 earlier feed coins, created before this one. Only coins recorded since 17/11 are known.
- **F7:** dev_sol ≥ 1.
- Unknown information means the filter is false.

**Extra lines, for information only:** the results without the missing-data coins, and the count of each exit type. These extra lines never change pass or fail.
