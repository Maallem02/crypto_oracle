# Pump.fun step 3: paper test of copy-trading wallets. Pre-registered rules

- **Status:** APPROVED by the user on 01/12/2026 ("approuved"). Sections 1–6 are the draft exactly as written (draft sha256 1dfd4b1a91c7a9b7554cdab4a4d656b15b069d48d909d8da0f3142e322627792). Implementation notes (section 7) are added before the run.
- **Written:** 30/11/2026, while the wallet reader was still collecting data. No wallet result had been looked at.
- **Change rule:** once approved, these rules are frozen. The test runs once, when the reader has finished. Any new idea after seeing the results is a new test on new coins only.

## 1. Data

- **Coins:** the same random 3% sample as step 4. 2,611 coins were created 17/11 05:19 to 27/11 00:00 local; 42 have no curve address and are left out.
- **Trades:** every successful bonding-curve trade in each coin's first 2 h, read from the public Solana server (`SESSION_HANDOFF/scripts/pf_wallet_reader.py`).
  - Each trade gives the wallet, buy or sell, SOL, tokens, time, and the curve's reserves just after it. So prices are exact, to the second, with no candles.
  - The decoding was checked: 11 of 11 trades matched the real token balance changes.
- **Learn period:** coins created 17/11–21/11. Wallets are chosen here only.
- **Test period:** coins created 22/11–26/11. The chosen wallets are copied here only.
  - The test is fully out of sample: the wallets are judged on coins they were not chosen on.

## 2. How one copy trade works (same everywhere)

1. **Signal:** a wallet's first buy of a coin, at time t, within 60 min of the coin's creation.
2. **Our buy:** at t + 3 s (our delay: see their trade, send ours). We buy 0.2 SOL into the curve as it is after every trade up to that second, so the others who bought in the same seconds go before us.
   - The curve maths gives our exact price, including our own price impact.
   - If the coin has already graduated, no trade.
3. **Our sell:** at the earliest of:
   - 3 s after the wallet's first sell of that coin;
   - 60 min after our buy.
   - We sell all our tokens into the curve as it is at that second.
4. **If the coin graduates while we hold:** we sell on PumpSwap at the first price 1 minute after graduation. This uses the step 2 PumpSwap candles, scaled from the curve's final price. If those candles are missing, our tokens count as worth 0.

**Costs per side:** 1.25% pump.fun fee, plus 0.5% PumpPortal, plus 1% extra slippage. Network: 3 × 0.0002 SOL per trade (buy, sell, close the token account).

## 3. The three ways of choosing wallets (learn period only)

| | Rule | Wallets chosen |
|---|---|---|
| K1 | **Copyable wallets** | ≥ 5 copy trades in the learn period, and copying them made money on average there |
| K2 | **Top 10 copyable** | The 10 wallets with the best average copy result among those with ≥ 10 copy trades in the learn period |
| K3 | **"Smart money" by their own profit** (what copy-trading apps show) | Traded ≥ 5 learn-period coins; their own profit is positive in total and in ≥ 60% of those coins |

- **K3 own profit per coin:** SOL from sells − SOL into buys, with the 1.25% fee.
- **Tokens still held at the end of the 2 h window** are valued at the last curve price. For coins that graduated, the price is scaled by PumpSwap at the window end; if that is missing, they are worth 0.

**In the test period,** every buy by a chosen wallet is copied. Only one trade is made per coin per rule: if several chosen wallets buy the same coin, only the first is copied.

## 4. Pass criteria (test-period trades only)

A rule passes only if ALL five are true:

1. The average net result per trade is > 0, and its 98.33% confidence interval is entirely above 0.
   - 95% is split over 3 rules.
   - Bootstrap by resampling whole hours of coin creation (10,000 resamples, seed 20261130).
2. The average is > 0 in both parts of the test period: coins created 22–24/11 and 25–26/11.
3. The average is still > 0 with slippage doubled (2% per side).
4. The average is still > 0 with a 10 s delay instead of 3 s.
5. There are at least 30 test trades.

**For information only:**
- the same with a 1 s delay;
- the reverse direction (choose on 22–26/11, copy on 17–21/11);
- how many wallets each rule chose.

## 5. What happens next

- **Nothing passes:** no copy-trading bot. The result is reported as it is.
- **Something passes:** a live paper copier runs for 3 weeks first, on wallets chosen the same way, with our real delay measured.
  - That needs the PumpPortal trade stream: your key, your wallet with 0.02 SOL, and a small SOL cost per message. You set these up.
  - Only after that comes any talk of real money: step 5, your own wallet, started by you.

## 6. Report

For each rule, the report will show:
- wallets chosen
- test trades
- win rate
- average net %, with its interval
- each part of the test period
- doubled slippage
- 10 s delay
- 1 s delay
- reverse direction
- what 0.2 SOL per trade would have made

The result goes to the user in plain language, whatever it is.

## 7. Implementation notes (written 01/12/2026, BEFORE the run)

These notes settle details the rules leave open. They were fixed before any copy result or wallet result was computed. Script: `SESSION_HANDOFF/scripts/pf_step3_copy_test.py` (its self-test on made-up trades passed first).

**Data:**
1. **Source:** `data/pumpfun/pf_wallets.db`, written by the reader (v2).
   - Coins = those the reader finished.
   - A coin whose signature list could not be read after 5 tries is left out of both periods (reported).
   - A coin with any transaction unreadable after 5 tries is left out of learning. In the test period, a copy trade on it counts as **−100%** (missing data never helps).
2. **Trade order and time:**
   - Order: slot, then the transaction's place in the coin's signature list, then the event number.
   - Time = the event's timestamp (block time, seconds).
   - Only trades up to creation + 7,200 s are used.
   - Creation = the recorder's "create" time.
3. **Periods:**
   - Learn = local (UTC+1) creation date 17–21/11. Test = 22–26/11.
   - Test parts: 22–24/11 and 25–26/11.
   - Bootstrap blocks = UTC creation hours.

**One copy trade:**

4. **Signal:** a wallet's (the event's `user`) first buy event in the coin, with time ≤ creation + 3,600 s. Its "first sell" = its first sell event after that buy.
5. **Our buy** at T = t + delay:
   - Curve state = the reserves after the last trade with time ≤ T.
   - SOL into the curve x = 0.2 × (1 − 1.75%). Tokens = vtok × x ÷ (vsol + x), then × (1 − slippage).
   - **No trade** if the curve was already full at or before T, or if our buy would fill it (virtual tokens left < 279.9M).
6. **Our sell** at S = min(first sell + delay, T + 3,600 s):
   - State = the reserves after the last trade with time ≤ min(S, creation + 7,200 s).
   - Proceeds = vsol × tokens ÷ (vtok + tokens) × (1 − 1.75%) × (1 − slippage).
   - Net = (proceeds − 0.2 − 3 × 0.0002) ÷ 0.2.
   - The sell uses the real curve without our own earlier buy in it. This slightly *understates* our proceeds.
7. **Graduation inside the 2 h** means the last trade leaves virtual tokens ≤ 279.9M (the curve is full).
   - g = the first "migrate" message time, else that last trade's time.
   - If S ≥ that last trade's time, we exit on PumpSwap at: the curve's final price (vsol ÷ vtok of its last trade) × (open of the first PumpSwap candle starting in [g + 60 s, g + 360 s]) ÷ (close of the last curve candle starting ≤ g).
   - Proceeds = tokens × that price × (1 − 1.75%) × (1 − slippage).
   - No such PumpSwap candle, or no curve candle: the tokens are worth 0.

**Choosing wallets (learn coins only, base settings: 3 s, 1%):**

8. **K1 and K2:**
   - Every signal on a learn coin is one learn copy. A signal with no possible trade (note 5) does not count.
   - K2 ties: more copies first, then wallet number. K2 takes the top 10 even if some of their means are ≤ 0.
9. **K3:** for each wallet and each coin it bought at least once inside the window:
   - profit = SOL out × (1 − 1.25%) + max(tokens held, 0) × end price × (1 − 1.25%) − SOL in × (1 + 1.25%).
   - End price = the last curve price within 2 h.
   - For a graduated coin, the end price = the curve's final price × (close of the last PumpSwap candle starting from the graduation minute to creation + 7,200 s) ÷ (close of the last curve candle ≤ g). Missing → 0.
   - Unsold tokens are valued at that price with no price impact, as the rules say. This flatters big unsold bags: the self-test showed a whale that never sold counted as "smart money". That is the approved rule, and it is reported as is.

**Test and report:**

10. **Test period:** in each test coin, the chosen wallet whose signal comes first in chain order is the one copied. If that copy has no possible trade, the coin has no trade for that rule.
11. **Variants** (slip 2%, delay 10 s, delay 1 s) change only the test trades. The wallets are chosen once, with base settings.
12. **Reverse direction** (information only): the same three ways, applied to test coins and copied on learn coins, with base settings.
13. **Before the run, only a data validity check is allowed** (`--datacheck`):
    - Do the trades link up? Each trade's virtual token reserve must equal the previous one's ∓ the tokens traded.
    - Does each coin start from a fresh curve?
    - How many graduated coins have PumpSwap prices?
    - It shows no profit, copy or wallet result.
14. **Data source change (02/12/2026, before any result, replaces the source in note 1 and the order in note 2):**
    - Why: v2 listed **4.37 million** successful transactions in the coins' windows. About 40 bot-heavy coins hold 85% of them. At the public server's ~1 per second that is about 50 days.
    - The trades are now read by reader v3 (`SESSION_HANDOFF/scripts/pf_wallet_reader3.py`) into `D:/crypto_oracle_pf/pf_wallets3.db`. It uses Helius `getTransactionsForAddress`: the same on-chain transactions, same coins, same window, same decoding, up to 1,000 per call.
    - Order inside a slot = the transaction's index in its slot. This is the exact chain order and replaces "place in the signature list".
    - Each coin's transaction count must equal the count v2 got from the public server. A coin with fewer is treated like note 1's coin with an unreadable transaction.
    - Before reading everything, a check compares coins v2 already read, trade by trade.
    - Nothing else changes.
15. **Wrong curve addresses (03/12/2026, found while reading, before any result):**
    - 39 sampled coins had a shared account (`BwWK17cb…`) stored as their curve, as PumpPortal sent it. These are all "Mayhem mode" coins; 2,597 of the recorder's 38,325 Mayhem coins have it. 3.7M of v2's 4.37M listed transactions came through that account, mostly trades of other coins.
    - 42 sampled coins had no curve address at all and were left out in note 1.
    - Fix: every coin's curve = its true bonding-curve address, the program-derived address of ["bonding-curve", mint] under the pump program. That address equals the stored one for the other 2,530 coins.
    - The 39 coins are read again from their true address. Their public-server count is listed again with v2's method, so the count check of note 14 still applies. Trades read through the wrong address are deleted.
    - The 42 no-address coins turned out to be **bonk.fun coins** (Raydium LaunchLab, recorder pool "bonk"), not pump.fun coins. Their pump curve address has never had a transaction. They stay **left out**, as in note 1.
