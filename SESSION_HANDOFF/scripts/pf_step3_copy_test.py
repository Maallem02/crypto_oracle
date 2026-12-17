"""Pump.fun step 3: pre-registered paper test of copy-trading wallets (READ-ONLY on both databases).

Rules: SESSION_HANDOFF/studies/pf_step3_copy_rules.md (approved 01/12/2026; section 7 = implementation notes).
    python pf_step3_copy_test.py --selftest   checks the engine on made-up trades (no real data)
    python pf_step3_copy_test.py --datacheck  data validity only (completeness, ordering, graduation): no results
    python pf_step3_copy_test.py --run        the one real run; writes SESSION_HANDOFF/studies/pf_step3_copy_results.md
"""
import bisect, hashlib, json, os, sqlite3, sys, zlib
from collections import defaultdict
from datetime import datetime, timedelta, timezone

sys.path.insert(0, ".")
sys.path.insert(0, "SESSION_HANDOFF/scripts")
from pf_step2_test import boot_ci, mean   # generic helpers, self-tested there

DB = "data/pumpfun/pumpfun.db"
WDB = os.environ.get("PF_WALLETS_DB", "D:/crypto_oracle_pf/pf_wallets3.db")   # reader v3 (note 14)
RULES = "SESSION_HANDOFF/studies/pf_step3_copy_rules.md"
OUT = "SESSION_HANDOFF/studies/pf_step3_copy_results.md"
LOCAL = timezone(timedelta(hours=1))

LAM = 1_000_000_000
SIZE_SOL, NET_FEE_SOL, N_TX = 0.2, 0.0002, 3
PCT_FEE = 0.0125 + 0.005                  # pump.fun (or PumpSwap) 1.25% + PumpPortal 0.5%, per side
CURVE_FEE = 0.0125                        # the wallets' own fee (K3)
SIGNAL_WINDOW, HOLD_S, WINDOW = 3600, 3600, 7200
PS_DELAY, PS_LATE = 60, 360               # PumpSwap exit: first candle starting in [g+60, g+360]
VT0, VS0 = 1_073_000_000_000_000, 30 * LAM
VT_END = 279_900_000_000_000              # virtual token reserves of a full curve (1.073e15 - 7.931e14)
BASE = dict(delay=3, slip=0.01)
SETTINGS = [("base", BASE), ("slip x2", dict(BASE, slip=0.02)), ("delay 10 s", dict(BASE, delay=10)),
            ("delay 1 s", dict(BASE, delay=1))]
SEED = 20261130
CONF = 1 - 0.05 / 3
RULE_NAMES = {"K1": "Copyable wallets (>= 5 learn copies, mean > 0)",
              "K2": "Top 10 copyable (>= 10 learn copies)",
              "K3": "Smart money by own profit (>= 5 coins, total > 0, >= 60% of coins)"}


# ── engine ───────────────────────────────────────────────────────────────────
class Coin:
    """trades: [(ts, user, is_buy, sol, tok, vsol, vtok)] in chain order. graduated = the curve was full inside the
    2 h window; g = graduation time; ps_exit / ps_end = PumpSwap price ratios vs the curve's final price (None =
    missing)."""
    def __init__(self, cid, ts, trades, graduated=False, g=None, ps_exit=None, ps_end=None, failed_tx=False,
                 period="learn", part=1):
        self.id, self.ts, self.trades = cid, ts, trades
        self.times = [t[0] for t in trades]
        self.graduated, self.g, self.ps_exit, self.ps_end = graduated, g, ps_exit, ps_end
        self.failed_tx, self.period, self.part = failed_tx, period, part
        self.hour = ts // 3600
        self.last_ts = trades[-1][0] if trades else ts
        self.final_p = trades[-1][5] / trades[-1][6] if trades else None     # lamports per raw token unit

    def state(self, T):
        """Reserves after every trade with ts <= T."""
        k = bisect.bisect_right(self.times, T) - 1
        return (VS0, VT0) if k < 0 else (self.trades[k][5], self.trades[k][6])


def signals(coin):
    """-> [(chain index, wallet, t first buy, u first sell after it or None)] for first buys within 60 min."""
    first_buy, first_sell = {}, {}
    for i, (ts, user, is_buy, *_r) in enumerate(coin.trades):
        if is_buy:
            if user not in first_buy:
                first_buy[user] = (i, ts)
        elif user in first_buy and user not in first_sell:
            first_sell[user] = ts
    return sorted((i, w, t, first_sell.get(w)) for w, (i, t) in first_buy.items() if t <= coin.ts + SIGNAL_WINDOW)


def net_of(proceeds_lam):
    return (proceeds_lam / LAM - SIZE_SOL - N_TX * NET_FEE_SOL) / SIZE_SOL


def copy(coin, t, u, s):
    """-> (net, kind), or (None, reason) when no trade is possible."""
    tb = t + s["delay"]
    if coin.graduated and tb >= coin.last_ts:
        return None, "graduated before our buy"
    vsol, vtok = coin.state(tb)
    sol_in = SIZE_SOL * LAM * (1 - PCT_FEE)
    got = vtok * sol_in / (vsol + sol_in)
    if vtok - got < VT_END:
        return None, "our buy would fill the curve"
    tokens = got * (1 - s["slip"])
    sell_t = min(u + s["delay"] if u is not None else float("inf"), tb + HOLD_S)
    kind = "wallet sold" if u is not None and u + s["delay"] <= tb + HOLD_S else "60 min"
    if coin.graduated and sell_t >= coin.last_ts:              # still holding when the curve filled
        if coin.ps_exit is None:
            return net_of(0.0), "graduated, PumpSwap data missing"
        return net_of(tokens * coin.final_p * coin.ps_exit * (1 - PCT_FEE) * (1 - s["slip"])), "graduated"
    vsol, vtok = coin.state(min(sell_t, coin.ts + WINDOW))
    return net_of(vsol * tokens / (vtok + tokens) * (1 - PCT_FEE) * (1 - s["slip"])), kind


def learn_copies(coins, s=BASE):
    per = defaultdict(list)
    for coin in coins:
        if coin.failed_tx:
            continue
        for _i, w, t, u in signals(coin):
            n, _k = copy(coin, t, u, s)
            if n is not None:
                per[w].append(n)
    return per


def own_profit(coins):
    """-> {wallet: [profit SOL per coin bought]} (K3)."""
    out = defaultdict(list)
    for coin in coins:
        if coin.failed_tx:
            continue
        acc = {}
        for ts, user, is_buy, sol, tok, *_r in coin.trades:
            a = acc.setdefault(user, [0.0, 0.0, 0, False])          # sol in, sol out, tokens held, bought
            if is_buy:
                a[0] += sol * (1 + CURVE_FEE); a[2] += tok; a[3] = True
            else:
                a[1] += sol * (1 - CURVE_FEE); a[2] -= tok
        if coin.graduated:
            p_end = coin.final_p * coin.ps_end if coin.ps_end is not None else 0.0
        else:
            p_end = coin.final_p or 0.0
        for user, (sin, sout, held, bought) in acc.items():
            if bought:
                out[user].append((sout + max(held, 0) * p_end * (1 - CURVE_FEE) - sin) / LAM)
    return out


def choose(coins):
    per, prof = learn_copies(coins), own_profit(coins)
    k1 = {w for w, xs in per.items() if len(xs) >= 5 and mean(xs) > 0}
    elig = sorted(((mean(xs), len(xs), w) for w, xs in per.items() if len(xs) >= 10),
                  key=lambda r: (-r[0], -r[1], r[2]))
    k2 = {w for _m, _n, w in elig[:10]}
    k3 = {w for w, ps in prof.items()
          if len(ps) >= 5 and sum(ps) > 0 and sum(p > 0 for p in ps) >= 0.6 * len(ps)}
    return {"K1": k1, "K2": k2, "K3": k3}


def copy_period(coins, chosen, s):
    """One trade per coin: the first chosen wallet's first buy. -> [(hour, part, net, kind, wallet)]"""
    rows = []
    for coin in coins:
        first = next(((i, w, t, u) for i, w, t, u in signals(coin) if w in chosen), None)
        if first is None:
            continue
        _i, w, t, u = first
        n, k = copy(coin, t, u, s)
        if n is None:
            continue
        if coin.failed_tx:
            n, k = -1.0, "missing transactions"
        rows.append((coin.hour, coin.part, n, k, w))
    return rows


def evaluate(by):
    base = by["base"]
    xs = [r[2] for r in base]
    if not xs:
        return None
    lo, hi = boot_ci([(r[0], r[2]) for r in base], CONF, seed=SEED)
    parts = [mean([r[2] for r in base if r[1] == p]) for p in (1, 2)]
    m = {lab: mean([r[2] for r in by[lab]]) for lab, _ in SETTINGS}
    ok = [mean(xs) > 0 and lo > 0, all(p > 0 for p in parts), m["slip x2"] > 0, m["delay 10 s"] > 0, len(xs) >= 30]
    kinds = defaultdict(int)
    for r in base:
        kinds[r[3]] += 1
    return dict(n=len(xs), win=100 * sum(x > 0 for x in xs) / len(xs), mean=mean(xs), lo=lo, hi=hi, parts=parts,
                n_parts=[sum(r[1] == p for r in base) for p in (1, 2)], m=m, ok=ok, passed=all(ok),
                sol=sum(xs) * SIZE_SOL, kinds=dict(kinds), wallets_used=len({r[4] for r in base}))


# ── self-test on made-up trades ──────────────────────────────────────────────
def mk(ts0, events, vs=VS0, vt=VT0):
    """events [(dt, user, 'b', lamports) | (dt, user, 's', tokens)] -> consistent trade tuples."""
    out, held = [], defaultdict(float)
    for dt, user, side, amt in events:
        if side == "b":
            tok = vt * amt / (vs + amt); vs += amt; vt -= tok
            held[user] += tok
            out.append((ts0 + dt, user, 1, amt, tok, vs, vt))
        else:
            assert amt <= held[user], f"test data: {user} sells more than it holds"
            held[user] -= amt
            sol = vs * amt / (vt + amt); vs -= sol; vt += amt
            out.append((ts0 + dt, user, 0, sol, amt, vs, vt))
    return out


def selftest():
    T0 = 1_000_000_000
    close = lambda a, b: abs(a - b) < 1e-9
    s = dict(BASE)
    sol_in = SIZE_SOL * LAM * (1 - PCT_FEE)
    # A: wallet W buys at +10, others buy at +12 and +13 (before our buy at +13), W sells at +100 -> we sell at +103
    tr = mk(T0, [(0, "dev", "b", 1 * LAM), (10, "W", "b", 2 * LAM), (12, "X", "b", 1 * LAM), (13, "Y", "b", LAM),
                 (14, "Z", "b", 5 * LAM), (100, "W", "s", 1e13), (103, "Q", "b", LAM), (104, "R", "b", 9 * LAM)])
    c = Coin(1, T0, tr)
    sg = signals(c)
    assert [(w, t - T0, None if u is None else u - T0) for _i, w, t, u in sg] == \
        [("dev", 0, None), ("W", 10, 100), ("X", 12, None), ("Y", 13, None), ("Z", 14, None), ("Q", 103, None),
         ("R", 104, None)], sg
    vs, vt = tr[3][5], tr[3][6]                                   # after Y at +13 (our buy goes after it)
    tok = vt * sol_in / (vs + sol_in) * 0.99
    vs2, vt2 = tr[6][5], tr[6][6]                                  # after Q at +103 (our sell goes after it)
    want = net_of(vs2 * tok / (vt2 + tok) * (1 - PCT_FEE) * 0.99)
    n, k = copy(c, T0 + 10, T0 + 100, s)
    assert k == "wallet sold" and close(n, want), (n, want, k)
    # delay 10 s: buy after Z (+14) ... state at +20; sell at +110 after R
    tok10 = tr[4][6] * sol_in / (tr[4][5] + sol_in) * 0.99
    n, k = copy(c, T0 + 10, T0 + 100, dict(s, delay=10))
    assert close(n, net_of(tr[7][5] * tok10 / (tr[7][6] + tok10) * (1 - PCT_FEE) * 0.99)), n
    # same-second sell -> buy and sell in the same state: costs + impact only
    n, k = copy(c, T0 + 200, T0 + 200, s)
    vs, vt = tr[-1][5], tr[-1][6]
    tk = vt * sol_in / (vs + sol_in) * 0.99
    assert close(n, net_of(vs * tk / (vt + tk) * (1 - PCT_FEE) * 0.99)) and n < -0.05, n
    # never sells -> 60 min after our buy; a sell after 60 min is ignored
    tr2 = mk(T0, [(0, "W", "b", LAM), (1000, "A", "b", 20 * LAM), (3602, "B", "b", 10 * LAM), (3700, "W", "s", 1e12)])
    c2 = Coin(2, T0, tr2)
    n, k = copy(c2, T0, None, s)
    t3 = tr2[0][6] * sol_in / (tr2[0][5] + sol_in) * 0.99
    # our buy at +3 -> sell at +3603, after B (+3602)
    assert k == "60 min" and close(n, net_of(tr2[2][5] * t3 / (tr2[2][6] + t3) * (1 - PCT_FEE) * 0.99)), (n, k)
    n2, k2 = copy(c2, T0, T0 + 3700, s)
    assert k2 == "60 min" and close(n2, n)
    # signal window: first buy after 60 min is not a signal
    c3 = Coin(3, T0, mk(T0, [(0, "dev", "b", LAM), (3601, "L", "b", LAM)]))
    assert [w for _i, w, _t, _u in signals(c3)] == ["dev"]
    # window end clamp: state after the last trade <= ts + 7200
    tr4 = mk(T0, [(3500, "W", "b", LAM), (7100, "A", "b", 30 * LAM), (7202, "B", "b", 30 * LAM)])
    c4 = Coin(4, T0, tr4)
    n, k = copy(c4, T0 + 3500, None, s)                            # sell at 7103 -> after A
    t4 = tr4[0][6] * sol_in / (tr4[0][5] + sol_in) * 0.99
    assert close(n, net_of(tr4[1][5] * t4 / (tr4[1][6] + t4) * (1 - PCT_FEE) * 0.99))
    n, k = copy(c4, T0 + 3600, None, dict(s, delay=10))            # buy at 3610 after W; sell 7210 -> 7200 -> after A
    t5 = tr4[0][6] * sol_in / (tr4[0][5] + sol_in) * 0.99
    assert close(n, net_of(tr4[1][5] * t5 / (tr4[1][6] + t5) * (1 - PCT_FEE) * 0.99))
    # graduation: curve full at +500
    lam_full = VS0 * VT0 / VT_END - (VS0 + LAM)                    # SOL that fills the curve exactly after W
    tr5 = mk(T0, [(0, "W", "b", LAM), (500, "BIG", "b", lam_full)])
    assert abs(tr5[-1][6] - VT_END) < 1e3
    c5 = Coin(5, T0, tr5, graduated=True, g=T0 + 520, ps_exit=1.5, ps_end=0.5)
    n, k = copy(c5, T0, None, s)                                   # held through graduation -> PumpSwap
    t6 = tr5[0][6] * sol_in / (tr5[0][5] + sol_in) * 0.99
    assert k == "graduated" and close(n, net_of(t6 * c5.final_p * 1.5 * (1 - PCT_FEE) * 0.99)), (n, k)
    c5m = Coin(5, T0, tr5, graduated=True, g=T0 + 520, ps_exit=None)
    assert copy(c5m, T0, None, s) == (net_of(0.0), "graduated, PumpSwap data missing")
    assert close(net_of(0.0), -1.003)
    n, k = copy(c5, T0, T0 + 100, s)                               # sold before graduation -> curve price
    assert k == "wallet sold"
    assert copy(c5, T0 + 498, None, s) == (None, "graduated before our buy")   # buy at +501, curve full at +500
    assert copy(c5, T0 + 497, None, s)[0] is None                  # buy at +500 goes after the filling trade
    assert copy(c5, T0 + 496, None, s)[1] == "graduated"           # buy at +499, held through graduation
    # a buy that would itself fill the curve -> no trade
    tr6 = mk(T0, [(0, "W", "b", LAM), (1, "BIG", "b", lam_full - 0.1 * LAM)])
    assert copy(Coin(6, T0, tr6), T0, None, s) == (None, "our buy would fill the curve")
    # choose: K1/K2/K3 on toy learn coins
    coins = []
    for j in range(12):                                            # GOOD buys early in 12 coins, then whales pump
        tr = mk(T0 + j * 10_000, [(0, "dev", "b", LAM), (5, "GOOD", "b", LAM), (9, "BAD", "b", LAM),
                                  (20, "WHALE", "b", 30 * LAM), (30, "LOSER", "b", 2 * LAM), (40, "BAD", "s", 1e12),
                                  (60, "GOOD", "s", 1e13), (70, "LOSER", "s", 1e13)])
        coins.append(Coin(10 + j, T0 + j * 10_000, tr))
    per = learn_copies(coins)
    assert len(per["GOOD"]) == 12 and mean(per["GOOD"]) > 0.5 and len(per["WHALE"]) == 12, mean(per["GOOD"])
    ch = choose(coins)
    assert {"GOOD", "BAD"} <= ch["K1"] and "WHALE" not in ch["K1"] and "LOSER" not in ch["K1"], ch
    # K3 values unsold tokens at the last curve price (as the rules say), so the whale's bag counts as profit
    assert {"GOOD", "BAD", "WHALE"} <= ch["K3"] and "LOSER" not in ch["K3"], ch
    prof = own_profit(coins)
    assert all(p < 0 for p in prof["LOSER"]) and len(prof["LOSER"]) == 12
    # K2 only takes >= 10 copies and at most 10 wallets
    assert all(len(per[w]) >= 10 for w in ch["K2"]) and len(ch["K2"]) <= 10
    # copy_period: first chosen wallet only; failed coin -> -100%
    tr = mk(T0, [(0, "A", "b", LAM), (5, "GOOD", "b", LAM), (7, "GOOD2", "b", LAM), (20, "W", "b", 30 * LAM)])
    ct = Coin(50, T0, tr, period="test", part=2)
    rows = copy_period([ct], {"GOOD2", "GOOD"}, s)
    assert len(rows) == 1 and rows[0][4] == "GOOD" and rows[0][1] == 2, rows
    rows = copy_period([Coin(51, T0, tr, failed_tx=True)], {"GOOD"}, s)
    assert rows[0][2] == -1.0 and rows[0][3] == "missing transactions"
    assert copy_period([ct], {"NOBODY"}, s) == []
    # learn ignores coins with missing transactions
    assert learn_copies([Coin(52, T0, tr, failed_tx=True)]) == {}
    # own profit: buy 1 SOL, hold to end (no sells), graduated coin with PumpSwap end ratio missing -> loses all
    pr = own_profit([Coin(53, T0, tr5, graduated=True, g=T0 + 520, ps_end=None)])
    assert close(pr["W"][0], -1 * (1 + CURVE_FEE)), pr["W"]
    print("SELFTEST PASSED")


# ── data ─────────────────────────────────────────────────────────────────────
def load():
    w = sqlite3.connect(f"file:{WDB}?mode=ro", uri=True)
    r = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    grad = {m: g for m, g in r.execute("SELECT mint, MIN(ts) FROM pf_migrations GROUP BY mint")}
    failed_tx = {cid for (cid,) in w.execute("SELECT DISTINCT coin FROM failed")}
    st = dict(w.execute("SELECT status, COUNT(*) FROM coins GROUP BY status").fetchall())
    coins = []
    for cid, mint, ts in w.execute("SELECT id, mint, ts FROM coins WHERE status='done' ORDER BY ts").fetchall():
        tr = w.execute("SELECT ts, user, is_buy, sol, tok, vsol, vtok FROM trades WHERE coin=? ORDER BY slot, pos, ix",
                       (cid,)).fetchall()
        tr = [t for t in tr if t[0] <= ts + WINDOW]
        full = bool(tr) and tr[-1][6] <= VT_END
        g = grad.get(mint, tr[-1][0] if tr else None) if full else None
        ps_exit = ps_end = None
        if full:
            fc = r.execute("SELECT data FROM pf_fetch WHERE mint=? AND kind='sample' AND status='done'", (mint,)).fetchone()
            fa = r.execute("SELECT data FROM pf_fetch WHERE mint=? AND kind='amm' AND status='done'", (mint,)).fetchone()
            curve = json.loads(zlib.decompress(fc[0])) if fc and fc[0] else []
            amm = json.loads(zlib.decompress(fa[0])) if fa and fa[0] else []
            last_c = [b for b in curve if b[0] <= g]
            usd = last_c[-1][4] if last_c else None
            if usd:
                ex = next((b for b in amm if g + PS_DELAY <= b[0] <= g + PS_LATE), None)
                en = [b for b in amm if g - g % 60 <= b[0] <= ts + WINDOW]
                ps_exit = ex[1] / usd if ex else None
                ps_end = en[-1][4] / usd if en else None
        d = datetime.fromtimestamp(ts, LOCAL).day
        coins.append(Coin(cid, ts, tr, graduated=full, g=g, ps_exit=ps_exit, ps_end=ps_end,
                          failed_tx=cid in failed_tx, period="learn" if d <= 21 else "test",
                          part=1 if d <= 24 else 2))
    return coins, st, len(failed_tx)


def datacheck():
    """Validity only, no results: chain consistency, first trade, graduation level. Safe before the run."""
    coins, st, nf = load()
    links = ok = 0
    starts = defaultdict(int)
    for c in coins:
        if c.trades:
            t0 = c.trades[0]
            starts["first trade starts from a fresh curve" if t0[6] + (t0[4] if t0[2] else -t0[4]) == VT0
                   else "first trade NOT from a fresh curve"] += 1
        for a, b in zip(c.trades, c.trades[1:]):
            links += 1
            ok += b[6] == a[6] - (b[4] if b[2] else -b[4])
    print(f"coins by reader status {st}; coins with unreadable transactions {nf}")
    print(f"done coins {len(coins)} (learn {sum(c.period == 'learn' for c in coins)}, test "
          f"{sum(c.period == 'test' for c in coins)}); trades {sum(len(c.trades) for c in coins)}")
    print(f"chain links {links}, consistent {ok} ({100 * ok / max(links, 1):.3f}%) | {dict(starts)}")
    gr = [c for c in coins if c.graduated]
    print(f"curve full inside 2 h: {len(gr)}; PumpSwap exit price known {sum(c.ps_exit is not None for c in gr)}, "
          f"window-end price known {sum(c.ps_end is not None for c in gr)}")


# ── real run ─────────────────────────────────────────────────────────────────
def run():
    rules_sha = hashlib.sha256(open(RULES, "rb").read()).hexdigest()
    coins, st, nf = load()
    assert not st.get("todo"), f"reader not finished: {st}"
    learn = [c for c in coins if c.period == "learn"]
    test = [c for c in coins if c.period == "test"]
    chosen = choose(learn)
    res = {}
    for k in ("K1", "K2", "K3"):
        by = {lab: copy_period(test, chosen[k], s) for lab, s in SETTINGS}
        res[k] = evaluate(by)
    rev_chosen = choose([Coin(c.id, c.ts, c.trades, c.graduated, c.g, c.ps_exit, c.ps_end, c.failed_tx, "test",
                              1) for c in test])
    rev = {k: copy_period(learn, rev_chosen[k], BASE) for k in ("K1", "K2", "K3")}
    write_report(res, rev, chosen, rev_chosen, coins, st, nf, rules_sha)


def write_report(res, rev, chosen, rev_chosen, coins, st, nf, rules_sha):
    P = lambda x: f"{100 * x:+.1f}%"
    L = ["# Pump.fun step 3: results of the pre-registered copy-trading paper test", "",
         f"- Run: {datetime.now(LOCAL):%d/%m/%Y %H:%M} local, once, read-only.",
         f"- Rules file sha256 at run time: {rules_sha}",
         f"- Coins: {len(coins)} fully read (learn 17–21/11: {sum(c.period == 'learn' for c in coins)}, test "
         f"22–26/11: {sum(c.period == 'test' for c in coins)}); reader status {st}; coins with unreadable "
         f"transactions: {nf}",
         f"- Trades read: {sum(len(c.trades) for c in coins)}", "",
         "| | Rule | Wallets chosen | Used in test | Test trades | Win rate | Mean net | 98.33% interval | "
         "22–24/11 | 25–26/11 | Slip ×2 | Delay 10 s | Delay 1 s (info) | 0.2 SOL/trade | PASS |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for k, r in res.items():
        if r is None:
            L.append(f"| {k} | {RULE_NAMES[k]} | {len(chosen[k])} | 0 | 0 | | | | | | | | | | fail (no trades) |")
            continue
        L.append(f"| {k} | {RULE_NAMES[k]} | {len(chosen[k])} | {r['wallets_used']} | {r['n']} | {r['win']:.0f}% | "
                 f"{P(r['mean'])} | {P(r['lo'])} … {P(r['hi'])} | {P(r['parts'][0])} ({r['n_parts'][0]}) | "
                 f"{P(r['parts'][1])} ({r['n_parts'][1]}) | {P(r['m']['slip x2'])} | {P(r['m']['delay 10 s'])} | "
                 f"{P(r['m']['delay 1 s'])} | {r['sol']:+.2f} SOL | {'**PASS**' if r['passed'] else 'fail'} |")
    L += ["", "## Pass checks (1 = mean > 0 and interval above 0, 2 = both parts, 3 = slip ×2, 4 = delay 10 s, "
          "5 = ≥ 30 trades)", ""]
    for k, r in res.items():
        if r:
            L.append(f"- {k}: " + ", ".join(f"{i + 1} {'yes' if v else 'no'}" for i, v in enumerate(r["ok"])))
    L += ["", "## For information only (does not change pass/fail)", ""]
    for k, r in res.items():
        if r:
            L.append(f"- {k}: exits {r['kinds']}")
    L.append("- Reverse direction (wallets chosen on 22–26/11, copied on 17–21/11):")
    for k, rows in rev.items():
        xs = [x[2] for x in rows]
        L.append(f"  - {k}: {len(rev_chosen[k])} wallets, {len(xs)} trades, " +
                 (f"win {100 * sum(x > 0 for x in xs) / len(xs):.0f}%, mean {P(mean(xs))}" if xs else "no trades"))
    open(OUT, "w", encoding="utf-8", newline="\n").write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    elif "--datacheck" in sys.argv:
        datacheck()
    elif "--run" in sys.argv:
        selftest()
        run()
    else:
        print(__doc__)
