"""Pump.fun step 2: pre-registered paper test of graduation trading (READ-ONLY on the database).

Rules: SESSION_HANDOFF/studies/pf_step2_rules.md (approved 28/11/2026, sections 1-8).
    python pf_step2_test.py --selftest     checks the engine on made-up candles (no real data)
    python pf_step2_test.py --run          the one real run; writes SESSION_HANDOFF/studies/pf_step2_results.md
"""
import bisect, hashlib, json, random, sqlite3, sys, zlib
from collections import defaultdict
from datetime import datetime, timedelta, timezone

sys.path.insert(0, ".")
DB = "data/pumpfun/pumpfun.db"
RULES = "SESSION_HANDOFF/studies/pf_step2_rules.md"
OUT = "SESSION_HANDOFF/studies/pf_step2_results.md"
LOCAL = timezone(timedelta(hours=1))
LO = int(datetime(2026, 11, 17, 5, 19, tzinfo=LOCAL).timestamp())
HI = int(datetime(2026, 11, 27, 0, 0, tzinfo=LOCAL).timestamp())

SIZE_SOL, NET_FEE_SOL, PCT_FEE = 0.2, 0.0002, 0.0125 + 0.005
BASE = dict(tp=1.00, sl=0.40, slip=0.01)
NEARBY = [("target +50%", dict(tp=0.50)), ("target +200%", dict(tp=2.00)),
          ("stop -30%", dict(sl=0.30)), ("stop -60%", dict(sl=0.60))]
HOLD_S, B_AT, C_WINDOW, C_LEVEL, A_DELAY, MISSING_S = 4 * 3600, 1800, 3600, 0.5, 60, 300
N_BOOT, SEED = 10_000, 20261128


# ── engine ───────────────────────────────────────────────────────────────────
def net(entry_fill, exit_fill):
    return exit_fill / entry_fill * (1 - PCT_FEE) ** 2 - 1 - 2 * NET_FEE_SOL / SIZE_SOL


def missing_loss(s):
    return net(1 + s["slip"], (1 - s["sl"]) * (1 - s["slip"]))


def simulate(bars, i, ref, s):
    """bars [t,o,h,l,c,v] sorted; entry candle index i; reference price ref. -> (net, exit kind)."""
    tp, sl, slip = ref * (1 + s["tp"]), ref * (1 - s["sl"]), s["slip"]
    fill_in = ref * (1 + slip)
    t_e, (_, o, h, l, c, _v) = bars[i][0], bars[i]
    if l <= sl:                                     # entry candle: only the stop
        return net(fill_in, min(o, sl) * (1 - slip)), "stop"
    last = c
    for t, o, h, l, c, _v in bars[i + 1:]:
        if t >= t_e + HOLD_S:
            break
        if o <= sl:
            return net(fill_in, o * (1 - slip)), "stop"
        if l <= sl:
            return net(fill_in, sl * (1 - slip)), "stop"
        if h >= tp:
            return net(fill_in, tp * (1 - slip)), "target"
        last = c
    return net(fill_in, last * (1 - slip)), "time"


def p0_index(bars, g):
    gm = g - g % 60
    for k, b in enumerate(bars):
        if b[0] >= gm:
            return k if b[0] <= g + MISSING_S else None
    return None


def first_from(bars, k0, t):
    for k in range(k0, len(bars)):
        if bars[k][0] >= t:
            return k
    return None


def trade(rule, bars, g, s):
    """-> None (no trade) or (net, kind, entry_start)."""
    k0 = p0_index(bars, g) if bars else None
    if k0 is None:
        return missing_loss(s), "missing", g
    p0 = bars[k0][1]
    if rule == "A":
        i = first_from(bars, k0, g + A_DELAY)
        if i is None:
            return missing_loss(s), "missing", g
        return (*simulate(bars, i, bars[i][1], s), bars[i][0])
    if rule == "B":
        i = first_from(bars, k0, g + B_AT)
        if i is None or bars[i][1] < p0:
            return None
        return (*simulate(bars, i, bars[i][1], s), bars[i][0])
    lvl = C_LEVEL * p0
    for i in range(k0, len(bars)):
        if bars[i][0] >= g + C_WINDOW:
            return None
        if bars[i][3] <= lvl:
            return (*simulate(bars, i, lvl, s), bars[i][0])
    return None


# ── statistics ───────────────────────────────────────────────────────────────
def boot_ci(rows, conf, n=N_BOOT, seed=SEED):
    """rows [(hour, net)] -> (lo, hi) percentile interval of the mean, resampling whole hours."""
    by = defaultdict(list)
    for h, x in rows:
        by[h].append(x)
    blocks = [(sum(v), len(v)) for v in by.values()]
    rnd, means = random.Random(seed), []
    for _ in range(n):
        sm = cnt = 0
        for _k in range(len(blocks)):
            a, b = blocks[rnd.randrange(len(blocks))]
            sm += a; cnt += b
        means.append(sm / cnt)
    means.sort()
    a = (1 - conf) / 2
    return means[int(a * n)], means[min(n - 1, int((1 - a) * n))]


def mean(xs):
    return sum(xs) / len(xs) if xs else float("nan")


# ── self-test on made-up candles ─────────────────────────────────────────────
def selftest():
    g = 1_000_000_040                     # graduation 20 s into a minute (1e9 % 60 == 40)
    assert g % 60 == 20
    gm = g - 20
    B = lambda m, o, h, l, c: [gm + 60 * m, o, h, l, c, 1.0]
    s = dict(BASE)
    rt = lambda x: round(x, 6)
    # A: first candle starting >= g+60 = minute 2 (minute 1 starts at g+40); target 20 hit at minute 3
    bars = [B(0, 10, 10, 10, 10), B(1, 50, 50, 50, 50), B(2, 10, 12, 8, 11), B(3, 11, 21, 10, 20)]
    n, k, t = trade("A", bars, g, s)
    assert k == "target" and t == gm + 120 and rt(n) == rt(net(10.1, 20 * .99)), (n, k, t)
    # stop and target in the same (later) candle -> stop
    bars = [B(0, 10, 10, 10, 10), B(2, 10, 11, 9, 10), B(3, 10, 25, 5.9, 10)]
    n, k, _ = trade("A", bars, g, s)
    assert k == "stop" and rt(n) == rt(net(10.1, 6 * .99))
    # gap below the stop -> fill at open
    bars = [B(0, 10, 10, 10, 10), B(2, 10, 11, 9, 10), B(3, 3, 4, 2, 3)]
    n, k, _ = trade("A", bars, g, s)
    assert k == "stop" and rt(n) == rt(net(10.1, 3 * .99))
    # entry candle: target ignored, stop checked
    bars = [B(0, 10, 10, 10, 10), B(2, 10, 30, 9, 10), B(3, 10, 11, 9, 12)]
    n, k, _ = trade("A", bars, g, s)
    assert k == "time" and rt(n) == rt(net(10.1, 12 * .99))
    bars = [B(0, 10, 10, 10, 10), B(2, 10, 11, 5, 7)]
    n, k, _ = trade("A", bars, g, s)
    assert k == "stop" and rt(n) == rt(net(10.1, 6 * .99))
    # time exit: last candle starting before entry + 4 h; later candles ignored
    bars = [B(0, 10, 10, 10, 10), B(2, 10, 11, 9, 10), B(100, 10, 12, 9, 12), B(241, 12, 13, 11, 13),
            B(242, 13, 50, 13, 40)]
    n, k, _ = trade("A", bars, g, s)
    assert k == "time" and rt(n) == rt(net(10.1, 13 * .99)), (n, k)
    # missing data: no candles / first candle > 5 min / no candle after 60 s
    assert trade("A", [], g, s)[1] == "missing" and trade("B", [], g, s)[1] == "missing"
    assert trade("C", [B(6, 10, 10, 10, 10)], g, s)[1] == "missing"
    assert trade("A", [B(0, 10, 10, 10, 10)], g, s)[1] == "missing"
    assert rt(missing_loss(s)) == rt(net(1.01, 0.6 * 0.99))
    # candle before graduation minute ignored for P0
    bars = [B(-1, 99, 99, 99, 99), B(0, 10, 10, 10, 10), B(1, 10, 11, 9, 10)]
    assert trade("B", bars + [B(30, 9, 9, 9, 9)], g, s) is None          # 9 < P0 10 -> no B trade
    # B: first candle >= g+1800 is minute 30 (starts gm+1800 < g+1800) -> minute 31
    bars = [B(0, 10, 10, 10, 10), B(30, 12, 12, 12, 12), B(31, 10, 10, 10, 10), B(32, 10, 21, 10, 20)]
    n, k, t = trade("B", bars, g, s)
    assert t == gm + 31 * 60 and k == "target"
    bars = [B(0, 10, 10, 10, 10), B(31, 9.99, 10, 9, 10)]
    assert trade("B", bars, g, s) is None
    # C: touch 5 at minute 10, target = back to 10 (filled 9.9), entry at 5.05
    bars = [B(0, 10, 10, 10, 10), B(10, 7, 7, 4.9, 5), B(11, 5, 10.5, 5, 10)]
    n, k, t = trade("C", bars, g, s)
    assert k == "target" and rt(n) == rt(net(5.05, 9.9)) and t == gm + 600
    # C: touch after 60 min -> no trade; entry candle gaps under the stop (3) -> fill at open
    assert trade("C", [B(0, 10, 10, 10, 10), B(61, 5, 5, 4, 4)], g, s) is None
    n, k, _ = trade("C", [B(0, 10, 10, 10, 10), B(5, 2, 2, 1, 1)], g, s)
    assert k == "stop" and rt(n) == rt(net(5.05, 2 * .99))
    # nearby settings / doubled slippage are used
    s2 = dict(BASE, slip=0.02)
    assert rt(missing_loss(s2)) == rt(net(1.02, 0.6 * 0.98))
    bars = [B(0, 10, 10, 10, 10), B(2, 10, 11, 9, 10), B(3, 11, 15.5, 10, 15)]
    assert trade("A", bars, g, dict(BASE, tp=0.5))[1] == "target" and trade("A", bars, g, s)[1] == "time"
    # bootstrap: constant data -> zero-width interval; hours resampled as blocks
    lo, hi = boot_ci([(h, 0.05) for h in range(30)], 0.98, n=500)
    assert abs(lo - 0.05) < 1e-12 and abs(hi - 0.05) < 1e-12
    rows = [(0, 1.0)] * 99 + [(1, -1.0)]      # 2 hours: means are 1.0, -1.0 or 0.98
    lo, hi = boot_ci(rows, 0.98, n=2000)
    assert lo == -1.0 and hi == 1.0
    # fee arithmetic: flat trade costs 2*1.75% fees + 0.2% network
    assert abs(net(1, 1) - ((1 - .0175) ** 2 - 1 - .002)) < 1e-12
    # filters on made-up coins
    T = 200_000
    full = [(T - 90_000, T + 10)]
    coin = dict(mint="M", g=T, born=T - 1800, creator="cr", words={"cat"}, dev=1.0, xk="tweet", post=("h", "1"))
    posts = {("h", "1"): sorted([T - 900, T - 800, T - 700, T - 600, T - 500, T - 1800])}   # 5 others + itself
    words = {"cat": sorted([T - 100 * i for i in range(1, 9)] + [T - 4000 - 100 * i for i in range(16)])}
    creators = {"cr": [T - 9000, T - 8000, T - 7000, T - 6000, T - 5000, T - 1800]}
    f = filters(coin, T + 60, posts, {"M": T + 59}, words, creators, full)
    assert f == dict(F1=True, F2=True, F3=True, F4=True, F5=True, F6=True, F7=True), f
    posts[("h", "1")].remove(T - 900)                                   # only 4 others
    words["cat"] = sorted(words["cat"] + [T - 5000 - 100 * i for i in range(60)])   # 84 in 24 h -> x2.3
    f = filters(dict(coin, born=T - 1799, dev=0.99), T + 60, posts, {"M": T + 60}, words,
                {"cr": creators["cr"][1:5] + [T - 1799]}, full)   # 4 earlier + itself
    assert not any(f[k] for k in ("F2", "F3", "F4", "F5", "F6", "F7")) and f["F1"], f
    chain = dict(coin, born=None, creator=None, dev=None)                # read from Solana: own time = g
    f = filters(chain, T + 60, {("h", "1"): sorted([T - 9, T - 8, T - 7, T - 6, T - 5, T])}, {}, words, {}, full)
    assert f["F2"] and not (f["F5"] or f["F6"] or f["F7"]), f
    print("SELFTEST PASSED")


# ── real run ─────────────────────────────────────────────────────────────────
def load(c):
    from features.pumpfun.social import _words
    grads = c.execute("SELECT mint, MIN(ts) g FROM pf_migrations GROUP BY mint HAVING MIN(ts)>=? AND MIN(ts)<? "
                      "ORDER BY g", (LO, HI)).fetchall()
    coins = []
    for mint, g in grads:
        r = c.execute("SELECT data FROM pf_fetch WHERE mint=? AND kind='amm' AND status='done'", (mint,)).fetchone()
        bars = json.loads(zlib.decompress(r[0])) if r and r[0] else []
        t = c.execute("SELECT ts, creator, name, symbol, dev_sol FROM pf_tokens WHERE mint=?", (mint,)).fetchone()
        ch = c.execute("SELECT name, symbol FROM pf_chain WHERE mint=? AND status='done'", (mint,)).fetchone()
        so = c.execute("SELECT x_kind, x_handle, x_post_id FROM pf_social WHERE mint=? AND status='done'",
                       (mint,)).fetchone()
        coins.append(dict(mint=mint, g=g, bars=bars, born=t[0] if t else None, creator=t[1] if t else None,
                          words=_words(*(t[2:4] if t else (ch or (None, None)))), dev=t[4] if t else None,
                          xk=so[0] if so else None, post=(so[1], so[2]) if so and so[0] == "tweet" else None))
    # F2 post copies: feed coins (creation) + Solana-read graduates (first migration), as in the app
    post_times = defaultdict(list)
    for h, p, ts in c.execute("SELECT s.x_handle, s.x_post_id, t.ts FROM pf_social s JOIN pf_tokens t ON t.mint=s.mint "
                              "WHERE s.status='done' AND s.x_kind='tweet'"):
        post_times[(h, p)].append(ts)
    for h, p, ts in c.execute("SELECT s.x_handle, s.x_post_id, (SELECT MIN(m.ts) FROM pf_migrations m WHERE "
                              "m.mint=s.mint) FROM pf_social s JOIN pf_chain ch ON ch.mint=s.mint WHERE "
                              "ch.status='done' AND s.status='done' AND s.x_kind='tweet' AND "
                              "s.mint NOT IN (SELECT mint FROM pf_tokens)"):
        if ts is not None:
            post_times[(h, p)].append(ts)
    for v in post_times.values():
        v.sort()
    # F3 boosts, F4 words, F6 creators
    boost = {m: ts for m, ts in c.execute("SELECT mint, MIN(seen_ts) FROM pf_dex WHERE kind='boost' GROUP BY mint")}
    word_times, creator_times = defaultdict(list), defaultdict(list)
    for ts, cr, nm, sy in c.execute("SELECT ts, creator, name, symbol FROM pf_tokens ORDER BY ts"):
        for w in _words(nm, sy):
            word_times[w].append(ts)
        creator_times[cr].append(ts)
    sessions = [(a, b if b is not None else a) for a, b in c.execute("SELECT start_ts, end_ts FROM pf_sessions")]
    return coins, post_times, boost, word_times, creator_times, sessions


def listened_h(sessions, a, b):
    return sum(max(0, min(e, b) - max(s, a)) for s, e in sessions) / 3600


def cnt(ts_list, a, b):                   # count of a <= t < b
    return bisect.bisect_left(ts_list, b) - bisect.bisect_left(ts_list, a)


def filters(coin, entry_t, post_times, boost, word_times, creator_times, sessions):
    f = {}
    f["F1"] = coin["xk"] == "tweet"
    if coin["post"]:
        n = bisect.bisect_left(post_times.get(coin["post"], []), coin["g"])
        if coin["born"] is not None:
            n -= 1                         # this coin itself (created before its graduation)
        f["F2"] = n >= 5
    else:
        f["F2"] = False
    f["F3"] = coin["mint"] in boost and boost[coin["mint"]] < entry_t
    hrs = listened_h(sessions, entry_t - 86400, entry_t)
    hot = False
    for w in coin["words"]:
        lst = word_times.get(w, [])
        n1, n24 = cnt(lst, entry_t - 3600, entry_t), cnt(lst, entry_t - 86400, entry_t)
        if n1 >= 8 and n1 >= 3 * max(n24 / max(hrs, 1e-9), 0.5):
            hot = True
            break
    f["F4"] = hot
    f["F5"] = coin["born"] is not None and coin["g"] - coin["born"] >= 1800
    f["F6"] = coin["born"] is not None and \
        bisect.bisect_left(creator_times.get(coin["creator"], []), coin["born"]) >= 5
    f["F7"] = coin["dev"] is not None and coin["dev"] >= 1
    return f


def evaluate(trades_by_setting, conf):
    """trades_by_setting: {label: [(hour, half, net, kind)]} with 'base' and 'slip x2' and nearby."""
    base = trades_by_setting["base"]
    xs = [t[2] for t in base]
    lo, hi = boot_ci([(t[0], t[2]) for t in base], conf) if base else (float("nan"),) * 2
    halves = [mean([t[2] for t in base if t[1] == k]) for k in (1, 2)]
    slip2 = mean([t[2] for t in trades_by_setting["slip x2"]])
    near = {lab: mean([t[2] for t in trades_by_setting[lab]]) for lab, _ in NEARBY}
    ok = [bool(xs) and mean(xs) > 0 and lo > 0, all(h > 0 for h in halves), slip2 > 0,
          sum(v > 0 for v in near.values()) >= 3]
    kinds = defaultdict(int)
    for t in base:
        kinds[t[3]] += 1
    no_missing = [t[2] for t in base if t[3] != "missing"]
    return dict(n=len(xs), win=100 * sum(x > 0 for x in xs) / len(xs) if xs else float("nan"),
                mean=mean(xs), lo=lo, hi=hi, halves=halves, n_halves=[sum(t[1] == k for t in base) for k in (1, 2)],
                slip2=slip2, near=near, ok=ok, passed=all(ok), sol=sum(xs) * SIZE_SOL, kinds=dict(kinds),
                mean_no_missing=mean(no_missing), n_no_missing=len(no_missing))


def run():
    rules_sha = hashlib.sha256(open(RULES, "rb").read()).hexdigest()
    c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    coins, post_times, boost, word_times, creator_times, sessions = load(c)
    settings = [("base", dict(BASE)), ("slip x2", dict(BASE, slip=0.02))] + \
               [(lab, dict(BASE, **ch)) for lab, ch in NEARBY]
    res = {}
    a_rows = []                                       # (coin, {setting: trade}) for filters
    for rule in "ABC":
        by = {lab: [] for lab, _ in settings}
        for coin in coins:
            hour, half = coin["g"] // 3600, 1 if datetime.fromtimestamp(coin["g"], LOCAL).day <= 21 else 2
            per = {}
            for lab, s in settings:
                tr = trade(rule, coin["bars"], coin["g"], s)
                if tr is not None:
                    by[lab].append((hour, half, tr[0], tr[1]))
                    per[lab] = (hour, half, tr[0], tr[1], tr[2])
            if rule == "A" and "base" in per:
                a_rows.append((coin, per))
        res[rule] = evaluate(by, 1 - 0.05 / 3)
    fres, fcount = {}, {}
    for fk in ("F1", "F2", "F3", "F4", "F5", "F6", "F7"):
        by = {lab: [] for lab, _ in settings}
        for coin, per in a_rows:
            if filters(coin, per["base"][4], post_times, boost, word_times, creator_times, sessions)[fk]:
                for lab in by:
                    if lab in per:
                        by[lab].append(per[lab][:4])
        fres[fk] = evaluate(by, 1 - 0.05 / 7) if by["base"] else None
    write_report(res, fres, len(coins), rules_sha)


NAMES = {"A": "Buy the graduation (1 min after)", "B": "Buy the survivors (+30 min, price >= P0)",
         "C": "Buy the dump (-50% of P0 within 60 min)",
         "F1": "X link is a specific post", "F2": "Hot post (>= 5 earlier copies)", "F3": "DexScreener boost before entry",
         "F4": "Hot word in the name", "F5": ">= 30 min to graduate (seen born)",
         "F6": "Factory creator, >= 5 earlier coins (seen born)", "F7": "Dev buy >= 1 SOL (seen born)"}


def write_report(res, fres, n_coins, rules_sha):
    P = lambda x: f"{100 * x:+.1f}%"
    L = ["# Pump.fun step 2: results of the pre-registered paper test", "",
         f"- Run: {datetime.now(LOCAL):%d/%m/%Y %H:%M} local, once, read-only.",
         f"- Rules file sha256 at run time: {rules_sha}",
         f"- Graduations in the window: {n_coins}", "",
         "| | Rule / filter | Trades | Win rate | Mean net | Interval | 1st half | 2nd half | Slip ×2 | "
         "TP+50 | TP+200 | SL−30 | SL−60 | 0.2 SOL/trade | PASS |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for k, r in list(res.items()) + list(fres.items()):
        if r is None:
            L.append(f"| {k} | {NAMES[k]} | 0 | | | | | | | | | | | | no trades |")
            continue
        nv = [P(r["near"][lab]) for lab, _ in NEARBY]
        L.append(f"| {k} | {NAMES[k]} | {r['n']} | {r['win']:.0f}% | {P(r['mean'])} | {P(r['lo'])} … {P(r['hi'])} | "
                 f"{P(r['halves'][0])} ({r['n_halves'][0]}) | {P(r['halves'][1])} ({r['n_halves'][1]}) | "
                 f"{P(r['slip2'])} | {' | '.join(nv)} | {r['sol']:+.2f} SOL | "
                 f"{'**PASS**' if r['passed'] else 'fail'} |")
    L += ["", "Interval: 98.33% for A–C, 99.29% for F1–F7 (hour-block bootstrap, 10,000 resamples).", "",
          "## Pass checks (1 = mean > 0 and interval above 0, 2 = both halves, 3 = slip ×2, 4 = ≥ 3 of 4 nearby)", ""]
    for k, r in list(res.items()) + list(fres.items()):
        if r:
            L.append(f"- {k}: " + ", ".join(f"{i + 1} {'yes' if v else 'no'}" for i, v in enumerate(r["ok"])))
    L += ["", "## For information only (does not change pass/fail)", ""]
    for k, r in list(res.items()) + list(fres.items()):
        if r:
            L.append(f"- {k}: exits {r['kinds']}; mean without missing-data coins {P(r['mean_no_missing'])} "
                     f"({r['n_no_missing']} trades)")
    open(OUT, "w", encoding="utf-8", newline="\n").write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    elif "--run" in sys.argv:
        selftest()
        run()
    else:
        print(__doc__)
