# Pump.fun step 4: paper test of sniping new coins. Pre-registered rules

- **Status:** APPROVED by the user on 30/11/2026 ("ok appreoved"). Sections 1–7 are the draft exactly as written (draft sha256 2346ba0115578d856ea0713d1bd97fbc1d0b5079f21d8a096f463a46124b0c74). Section 8 was added on 30/11, before the run.
- **Written:** 29/11/2026, before looking at any price of the sampled coins. Only the completeness of the data was checked (counts and timings, no prices).
- **Change rule:** once approved, these rules are frozen. The test runs once. Any new idea after seeing the results is a new test on new coins only.

## 1. Data

- **Coins:** the recorder's fixed 3% random sample of new coins seen by the feed. The sample is chosen by a hash of the coin's address when the coin is created, so it is not biased by what happens later.
  - Created from 17/11/2026 05:19 to 27/11/2026 00:00 local (UTC+1): **2,611 coins**, 35 of which graduated.
- **Prices:** GeckoTerminal 1-minute USD candles of the coin's bonding curve, from 1 min before creation to 2 h after. For coins that graduate during a trade, the PumpSwap candles after graduation are used too.
- **Creation time** = when the recorder received the coin's "create" message (within about 1 s of the real creation).
- **Two halves:**
  - First half: coins created 17/11–21/11.
  - Second half: coins created 22/11–26/11.
- **Data check (no prices):**
  - **2,569 coins** have a candle set and 42 fetches failed.
  - **366 sets are empty.** 25 empty coins were checked on the public Solana server: 20 had only their creation transaction (nobody traded them), 3 had 5 transactions, and 2 showed none.
  - So "empty" mostly means **no trades at all**.
  - The coins with candles include 2,151 with a candle in the creation minute.

**What this test cannot see:** the first seconds. Candles are 1 minute long, so the test cannot show what the fastest bots (which buy in the same second) get. The rules below therefore assume we are NOT first.

## 2. Costs and fills (the same for every rule)

**Trade size:** 0.2 SOL per trade, one trade per coin per rule.

**Fees per side (buy and sell each):**

| Cost | Per side | Source |
|---|---|---|
| Bonding-curve fee | 1.25% (0.95% protocol + 0.30% creator, fixed) | pump.fun fee docs, updated 16/11/2026 |
| After graduation (PumpSwap) | 1.25% (highest tier) | as in step 2 |
| PumpPortal | 0.5% | Local API |
| Solana network and priority fee | 0.0002 SOL | |
| Slippage | 1% | Price impact of 0.2 SOL on a new curve is about 1% |
| **Total** | **≈2.85%** | **≈5.7% per round trip** |

Also counted: one extra 0.0002 SOL per trade to close the empty token account after selling. Closing it gets back its deposit of about 0.002 SOL.

**Fill rules (same as step 2):**
- **Buy:** at the entry price +1%.
- **Target:** filled at the target −1%.
- **Stop:** filled at the stop −1%. If a candle opens below the stop, the fill is that open −1%.
- **Time exit:** filled at the close of the last candle −1%.
- **Stop and target in the same candle:** the stop is assumed to come first.
- **Entry candle:** only the stop is checked.
- **Minutes with no candle** had no trades, so the price stayed the same.

**Special cases:**
- **No trades after we buy:** if nobody trades a coin during the trade (no candles), we sell back to the curve at the price we paid. The loss is the costs only: buy +1%, sell −1%, and fees.
- **Coins whose candle fetch failed (no data):** counted as a stop-loss loss.
- **Graduation during a trade:** curve candles are used until the graduation minute, then PumpSwap candles from the first PumpSwap candle on. If the PumpSwap candles are missing, the trade counts as a stop-loss loss.

## 3. The two rules

| | Rule | Entry | Exit (first one hit) |
|---|---|---|---|
| S1 | **First-minute sniper, worst price.** Buy every new coin in the minute it is created, assuming the worst price of that minute. | The **high** of the curve candle of the creation minute. If that minute has no candle, the open of the first later candle (within 60 min). If there is none, there were no trades, so the loss is the costs only. | Target +100%, stop −40%, or 60 min after entry |
| S2 | **One-minute-late sniper.** | The open of the first candle starting ≥ 60 s after creation (within 60 min). If there is none, there were no trades, so the loss is the costs only. | Target +100%, stop −40%, or 60 min after entry |

**For information only (cannot pass):** S0, the entry at the **open** of the creation-minute candle. This is roughly what the fastest bots get, and shows how much speed is worth.

## 4. Filters (tested on S1 trades only)

Each filter uses only what is known when the coin is created: the "create" message and the coin's own info file.

| | Filter |
|---|---|
| G1 | The dev buy was ≥ 1 SOL |
| G2 | There was no dev buy (0 SOL) |
| G3 | The coin's X link is a specific post |
| G4 | The coin has no X link at all |
| G5 | Hot word in the name. Same formula as step 2 F4: ≥ 8 coins in the previous hour and ≥ 3× the normal rate. |
| G6 | Coin-factory creator: ≥ 5 earlier coins since 17/11. Expected to be worse. |
| G7 | First-time creator: no earlier coin since 17/11 |

Unknown information means the filter is false.

## 5. Pass criteria

A rule passes only if ALL five are true:

1. The average net result per trade is > 0, and its confidence interval is entirely above 0.
   - For the rules, the interval is 97.5%: 95% split over 2 rules.
   - For the filters, the interval is 99.29%: 95% split over 7 filters.
   - Bootstrap by resampling whole hours of creation (10,000 resamples, seed 20261129).
2. The average is > 0 in BOTH halves.
3. The average is still > 0 with slippage doubled (2% per side).
4. The average is > 0 in at least 3 of these 4 nearby settings, changed one at a time:
   - target +50%
   - target +200%
   - stop −30%
   - stop −60%
5. The average is still > 0 if the coins with no trades count as full stop losses instead of costs-only losses.

A filter passes if S1 restricted to that filter passes all five.

## 6. What happens next

- **Nothing passes:** no sniping bot. The result is reported as it is. Step 3 (copy-trading on paper) is drafted next, as the user asked.
- **Something passes:** a live paper sniper runs for 3 weeks. It uses real-time prices read from the curve itself and measures our real delay. It must stay positive after costs.
  - Snipe-all means about 8,000 coins a day, so a limit on trades per day and on open trades is set first.
  - Only after that comes any talk of real money: step 5, the user's own wallet, started by the user.

## 7. Report

For each rule and filter, the report will show:
- number of trades
- win rate
- average net % per trade, with its interval
- each half
- the four nearby settings
- doubled slippage
- no-trade coins as full losses
- what 0.2 SOL per trade would have made
- S0, for information

The result goes to the user in plain language, whatever it is.

## 8. Implementation notes (written 30/11/2026, BEFORE the run)

These notes settle details the rules leave open. They were fixed before any trade result was computed.

**Times and candles:**
1. **Message minute** m = creation time rounded down to the minute.
2. **Price series:** the coin's curve candles in order. If the coin graduated within 2 h of creation, the series is:
   - the curve candles starting at or before the graduation minute (graduation = first "migrate" message),
   - then the PumpSwap candles starting at or after the graduation minute.
3. **PumpSwap data missing:** this means no PumpSwap candles, or none starting within 300 s of graduation. In that case, a trade still open when the coin graduates (graduation before the time limit) is a stop-loss loss.

**Entries:**
4. **S1:**
   - If a curve candle starts at m, the reference price = its high, and that is the entry candle.
   - Else, the first candle starting after m and before creation + 3,600 s; reference = its open.
   - Else, a no-trade coin: costs-only loss = net(1 + slippage, 1 − slippage).
5. **S2:** the first candle starting ≥ creation + 60 s and before creation + 3,600 s; reference = its open. Else a no-trade coin, costs-only.
6. **S0** (information only): like S1, but using the open of the candle at m instead of its high.
7. **Coins whose candle fetch failed:** a stop-loss loss in every rule and setting.

**Exits and costs:**
8. **Exits:** same engine as step 2, with a 3,600 s limit. The entry candle checks only the stop. Later candles starting before entry candle start + 3,600 s check, in this order:
   - open ≤ stop: exit at the open,
   - low ≤ stop: exit at the stop,
   - high ≥ target: exit at the target.
   - Otherwise, the time exit is the close of the last such candle (or of the entry candle).
9. **Net result per trade** = (exit fill ÷ entry fill) × (1 − 0.0175)² − 1 − 3 × 0.0002 SOL ÷ 0.2 SOL.

**Checks and statistics:**
10. **Check 5:** no-trade coins count as stop-loss losses (net(1 + slippage, (1 − stop) × (1 − slippage))) instead of costs-only.
11. **Halves** are by local (UTC+1) creation date. The bootstrap resamples UTC creation hours.

**Filters:**
12. **G1:** dev_sol ≥ 1.
13. **G2:** dev_sol = 0.
14. **G3:** pf_social read, and x_kind = 'tweet'.
15. **G4:** pf_social read, and x_kind = 'none'.
16. **G5:** the app's `_words(name, symbol)`. Feed coins created in [creation − 3,600 s, creation] (this coin included) give the 1 h count, and [creation − 86,400 s, creation] gives the 24 h count. The word is hot if the 1 h count is ≥ 8 and ≥ 3 × max(24 h count ÷ hours listened in that 24 h, 0.5).
17. **G6 / G7:** the creator's feed coins created strictly before this one are ≥ 5 (G6) or = 0 (G7).

**Extra lines, for information only:** the exit types, and S0. These never change pass or fail.

**Clarification of note 8 (30/11, still before the run, found by the engine's self-test):**
- On the **entry candle**, a stop fills at the stop − slippage.
- The "candle opens below the stop → fill at the open" rule applies only to later candles. On the entry candle, the open came *before* our buy: S1 buys at the high, and the others buy at the open itself, so it cannot be a gap against us.
