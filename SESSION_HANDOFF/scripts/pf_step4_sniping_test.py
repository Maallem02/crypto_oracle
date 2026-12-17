"""Pump.fun step 4: pre-registered paper test of sniping new coins (READ-ONLY on the database).

Rules: SESSION_HANDOFF/studies/pf_step4_sniping_rules.md (approved 30/11/2026, sections 1-8).
    python pf_step4_sniping_test.py --selftest   checks the engine on made-up candles (no real data)
    python pf_step4_sniping_test.py --run        the one real run; writes SESSION_HANDOFF/studies/pf_step4_sniping_results.md
"""
import bisect, hashlib, json, sqlite3, sys, zlib
from collections import defaultdict
from datetime import datetime, timedelta, timezone

sys.path.insert(0, ".")
sys.path.insert(0, "SESSION_HANDOFF/scripts")
from pf_step2_test import boot_ci, mean, listened_h, cnt   # generic helpers, self-tested there

DB = "data/pumpfun/pumpfun.db"
RULES = "SESSION_HANDOFF/studies/pf_step4_sniping_rules.md"
OUT = "SESSION_HANDOFF/studies/pf_step4_sniping_results.md"
LOCAL = timezone(timedelta(hours=1))
LO = int(datetime(2026, 11, 17, 5, 19, tzinfo=LOCAL).timestamp())
HI = int(datetime(2026, 11, 27, 0, 0, tzinfo=LOCAL).timestamp())

SIZE_SOL, NET_FEE_SOL, N_TX, PCT_FEE = 0.2, 0.0002, 3, 0.0125 + 0.005
BASE = dict(tp=1.00, sl=0.40, slip=0.01, notrade="costs")
NEARBY = [("target +50%", dict(tp=0.50)), ("target +200%", dict(tp=2.00)),
          ("stop -30%", dict(sl=0.30)), ("stop -60%", dict(sl=0.60))]
HOLD_S, S2_DELAY, ENTRY_WINDOW, PS_MISSING = 3600, 60, 3600, 300
SEED = 20261129


# ── engine ───────────────────────────────────────────────────────────────────
def net(entry_fill, exit_fill):
    return exit_fill / entry_fill * (1 - PCT_FEE) ** 2 - 1 - N_TX * NET_FEE_SOL / SIZE_SOL


def stop_loss(s):
    return net(1 + s["slip"], (1 - s["sl"]) * (1 - s["slip"]))


def no_trade(s):
    return stop_loss(s) if s["notrade"] == "stop" else net(1 + s["slip"], 1 - s["slip"])


def build_series(curve, amm, g):
    """-> (bars, grad_missing). Curve candles up to the graduation minute, then PumpSwap from that minute."""
    if g is None:
        return curve, False
    gm = g - g % 60
    cv = [b for b in curve if b[0] <= gm]
    ps = [b for b in (amm or []) if b[0] >= gm]
    missing = not ps or ps[0][0] > g + PS_MISSING
    return cv + ([] if missing else ps), missing


def simulate(bars, i, ref, s, grad_cut=None):
    tp, sl, slip = ref * (1 + s["tp"]), ref * (1 - s["sl"]), s["slip"]
    fill_in = ref * (1 + slip)
    t_e, (_, o, h, l, c, _v) = bars[i][0], bars[i]
    if l <= sl:                                     # entry candle: only the stop; its open came before our buy
        return net(fill_in, sl * (1 - slip)), "stop"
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
    if grad_cut is not None and grad_cut < t_e + HOLD_S:   # still open at a graduation with no PumpSwap data
        return stop_loss(s), "missing"
    return net(fill_in, last * (1 - slip)), "time"


def trade(rule, coin, s):
    """-> (net, exit kind)."""
    if coin["failed"]:
        return stop_loss(s), "missing"
    bars, ts = coin["bars"], coin["ts"]
    m = ts - ts % 60
    cut = coin["g"] if coin["grad_missing"] else None
    k = None
    if rule in ("S1", "S0"):
        k = next((j for j, b in enumerate(bars) if b[0] == m), None)
        if k is not None:
            return simulate(bars, k, bars[k][2] if rule == "S1" else bars[k][1], s, cut)
        k = next((j for j, b in enumerate(bars) if m < b[0] < ts + ENTRY_WINDOW), None)
    else:
        k = next((j for j, b in enumerate(bars) if ts + S2_DELAY <= b[0] < ts + ENTRY_WINDOW), None)
    if k is None:
        if cut is not None and cut < ts + ENTRY_WINDOW:     # entry would be on PumpSwap, data missing
            return stop_loss(s), "missing"
        return no_trade(s), "no trades"
    return simulate(bars, k, bars[k][1], s, cut)


def filters(coin, word_times, creator_times, sessions):
    ts = coin["ts"]
    hrs = listened_h(sessions, ts - 86400, ts)
    hot = False
    for w in coin["words"]:
        lst = word_times.get(w, [])
        n1, n24 = cnt(lst, ts - 3600, ts + 1), cnt(lst, ts - 86400, ts + 1)
        if n1 >= 8 and n1 >= 3 * max(n24 / max(hrs, 1e-9), 0.5):
            hot = True
            break
    earlier = bisect.bisect_left(creator_times.get(coin["creator"], []), ts) if coin["creator"] else None
    return dict(G1=coin["dev"] is not None and coin["dev"] >= 1,
                G2=coin["dev"] is not None and coin["dev"] == 0,
                G3=coin["xk"] == "tweet", G4=coin["xk"] == "none", G5=hot,
                G6=earlier is not None and earlier >= 5, G7=earlier is not None and earlier == 0)


# ── self-test on made-up candles ─────────────────────────────────────────────
def selftest():
    ts = 1_000_000_040 + 7                       # created 27 s into a minute
    m = ts - ts % 60
    assert ts % 60 == 27
    B = lambda k, o, h, l, c: [m + 60 * k, o, h, l, c, 1.0]
    s = dict(BASE)
    rt = lambda x: round(x, 6)
    C = lambda bars, **kw: dict(dict(failed=False, bars=bars, ts=ts, g=None, grad_missing=False), **kw)
    # S1 buys at the HIGH of the creation-minute candle; S0 at its open; S2 at the next minute's open
    bars = [B(0, 10, 20, 13, 18), B(1, 18, 30, 18, 25), B(2, 25, 41, 24, 40)]
    n, k = trade("S1", C(bars), s)                                        # entry 20, target 40 at minute 2
    assert k == "target" and rt(n) == rt(net(20.2, 40 * .99)), (n, k)
    n, k = trade("S0", C(bars), s)
    assert k == "target" and rt(n) == rt(net(10.1, 20 * .99))           # entry 10, target 20 hit at minute 1
    n, k = trade("S2", C(bars), s)              # minute 1 starts ts+33 < ts+60 -> entry at minute 2 open 25
    assert k == "time" and rt(n) == rt(net(25.25, 40 * .99)), (n, k)
    # S1 entry candle: stop if its low <= 60% of its high
    n, k = trade("S1", C([B(0, 11, 20, 11, 12)]), s)                   # open 11 below stop 12: still the stop
    assert k == "stop" and rt(n) == rt(net(20.2, 12 * .99)), (n, k)
    n, k = trade("S1", C([B(0, 15, 20, 15, 16), B(1, 5, 6, 4, 5)]), s)   # later candle gaps under -> its open
    assert k == "stop" and rt(n) == rt(net(20.2, 5 * .99)), (n, k)
    # no candle in creation minute -> first later candle open; none within 60 min -> costs only
    n, k = trade("S1", C([B(3, 10, 10, 10, 10), B(4, 10, 21, 10, 20)]), s)
    assert k == "target" and rt(n) == rt(net(10.1, 20 * .99))
    assert trade("S1", C([]), s) == (net(1.01, 0.99), "no trades")
    assert trade("S1", C([B(-1, 10, 10, 10, 10)]), s)[1] == "no trades"
    assert trade("S2", C([B(0, 10, 10, 10, 10), B(61, 10, 30, 10, 30)]), s)[1] == "no trades"
    assert trade("S2", C([]), dict(s, notrade="stop")) == (stop_loss(s), "no trades")
    # S2: first candle starting >= ts+60 (minute 1 starts at ts+33 -> minute 2)
    n, k = trade("S2", C([B(0, 9, 9, 9, 9), B(1, 50, 50, 50, 50), B(2, 10, 11, 9, 10)]), s)
    assert k == "time" and rt(n) == rt(net(10.1, 10 * .99))
    # failed fetch -> stop loss
    assert trade("S1", C([], failed=True), s) == (stop_loss(s), "missing")
    # time exit 60 min after entry candle; later candles ignored
    bars = [B(0, 10, 10, 10, 10), B(30, 10, 12, 9, 12), B(59, 12, 13, 11, 13), B(60, 13, 99, 13, 90)]
    n, k = trade("S1", C(bars), s)
    assert k == "time" and rt(n) == rt(net(10.1, 13 * .99))
    # graduation: curve up to graduation minute, then PumpSwap; target reached on PumpSwap
    g = m + 60 * 5 + 10
    curve = [B(0, 10, 10, 10, 10), B(5, 15, 16, 15, 16), B(6, 99, 99, 99, 99)]   # minute 6 is after graduation
    amm = [B(4, 1, 1, 1, 1), B(5, 16, 17, 16, 17), B(7, 17, 21, 17, 20)]
    bars, miss = build_series(curve, amm, g)
    assert not miss and [b[0] for b in bars] == [m, m + 300, m + 300, m + 420]
    n, k = trade("S1", C(bars, g=g), s)
    assert k == "target" and rt(n) == rt(net(10.1, 20 * .99))
    # graduation with missing PumpSwap data: open trade -> stop loss; target before graduation still counts
    bars, miss = build_series(curve, [], g)
    assert miss and [b[0] for b in bars] == [m, m + 300]
    assert trade("S1", C(bars, g=g, grad_missing=True), s) == (stop_loss(s), "missing")
    bars2, _ = build_series([B(0, 10, 10, 10, 10), B(3, 10, 21, 10, 20)], [], g)
    assert trade("S1", C(bars2, g=g, grad_missing=True), s)[1] == "target"
    _, miss = build_series(curve, [B(11, 1, 1, 1, 1)], g)                    # first PumpSwap > 5 min late
    assert miss
    # S2 entry would be after a graduation with missing PumpSwap data -> stop loss
    gq = m + 40
    bq, mq = build_series([B(0, 10, 10, 10, 10)], [], gq)
    assert trade("S2", C(bq, g=gq, grad_missing=mq), s) == (stop_loss(s), "missing")
    # graduation after the hold: no effect
    bars, miss = build_series([B(0, 10, 10, 10, 10), B(1, 10, 11, 10, 11)], [], m + 7000)
    assert trade("S1", C(bars, g=m + 7000, grad_missing=miss), s)[1] == "time"
    # costs: flat trade = 2 x 1.75% fees + 3 x 0.0002 SOL on 0.2 SOL
    assert abs(net(1, 1) - ((1 - .0175) ** 2 - 1 - .003)) < 1e-12
    # filters
    full = [(ts - 90_000, ts + 10)]
    coin = dict(ts=ts, dev=1.0, xk="tweet", creator="cr", words={"cat"})
    words = {"cat": sorted([ts - 100 * i for i in range(0, 8)] + [ts - 4000 - 100 * i for i in range(16)])}
    creators = {"cr": [ts - 900, ts - 800, ts - 700, ts - 600, ts - 500, ts]}
    f = filters(coin, words, creators, full)
    assert f == dict(G1=True, G2=False, G3=True, G4=False, G5=True, G6=True, G7=False), f
    words["cat"] = [x for x in words["cat"] if x != ts]                        # without itself only 7 in 1 h
    f = filters(dict(coin, dev=0.0, xk="none", creator="new"), words, {"new": [ts]}, full)
    assert f == dict(G1=False, G2=True, G3=False, G4=True, G5=False, G6=False, G7=True), f
    f = filters(dict(coin, dev=None, xk=None, creator=None, words=set()), {}, {}, full)
    assert not any(f.values()), f
    print("SELFTEST PASSED")


# ── real run ─────────────────────────────────────────────────────────────────
def load(c):
    from features.pumpfun.social import _words
    grad = {m: g for m, g in c.execute("SELECT mint, MIN(ts) FROM pf_migrations GROUP BY mint")}
    coins = []
    for mint, ts, creator, name, symbol, dev, st, data in c.execute(
            "SELECT t.mint, t.ts, t.creator, t.name, t.symbol, t.dev_sol, f.status, f.data FROM pf_tokens t "
            "JOIN pf_fetch f ON f.mint=t.mint AND f.kind='sample' WHERE t.ts>=? AND t.ts<? ORDER BY t.ts", (LO, HI)):
        so = c.execute("SELECT x_kind FROM pf_social WHERE mint=? AND status='done'", (mint,)).fetchone()
        g = grad.get(mint)
        failed = st != "done"
        curve = json.loads(zlib.decompress(data)) if not failed and data else []
        amm = None
        if g is not None:
            r = c.execute("SELECT data FROM pf_fetch WHERE mint=? AND kind='amm' AND status='done'", (mint,)).fetchone()
            amm = json.loads(zlib.decompress(r[0])) if r and r[0] else []
        bars, gmiss = build_series(curve, amm, g)
        coins.append(dict(mint=mint, ts=ts, creator=creator, words=_words(name, symbol), dev=dev,
                          xk=so[0] if so else None, failed=failed, bars=bars, g=g, grad_missing=gmiss,
                          graduated=g is not None))
    word_times, creator_times = defaultdict(list), defaultdict(list)
    for ts, cr, nm, sy in c.execute("SELECT ts, creator, name, symbol FROM pf_tokens ORDER BY ts"):
        for w in _words(nm, sy):
            word_times[w].append(ts)
        creator_times[cr].append(ts)
    sessions = [(a, b if b is not None else a) for a, b in c.execute("SELECT start_ts, end_ts FROM pf_sessions")]
    return coins, word_times, creator_times, sessions


SETTINGS = [("base", dict(BASE)), ("slip x2", dict(BASE, slip=0.02))] + \
           [(lab, dict(BASE, **ch)) for lab, ch in NEARBY] + [("no-trade as stop", dict(BASE, notrade="stop"))]


def evaluate(by, conf):
    base = by["base"]
    xs = [t[2] for t in base]
    lo, hi = boot_ci([(t[0], t[2]) for t in base], conf, seed=SEED)
    halves = [mean([t[2] for t in base if t[1] == k]) for k in (1, 2)]
    near = {lab: mean([t[2] for t in by[lab]]) for lab, _ in NEARBY}
    slip2, nt = mean([t[2] for t in by["slip x2"]]), mean([t[2] for t in by["no-trade as stop"]])
    ok = [mean(xs) > 0 and lo > 0, all(h > 0 for h in halves), slip2 > 0,
          sum(v > 0 for v in near.values()) >= 3, nt > 0]
    kinds = defaultdict(int)
    for t in base:
        kinds[t[3]] += 1
    return dict(n=len(xs), win=100 * sum(x > 0 for x in xs) / len(xs), mean=mean(xs), lo=lo, hi=hi,
                halves=halves, n_halves=[sum(t[1] == k for t in base) for k in (1, 2)], slip2=slip2, near=near,
                notrade_stop=nt, ok=ok, passed=all(ok), sol=sum(xs) * SIZE_SOL, kinds=dict(kinds),
                grad=sum(t[4] for t in base))


def run():
    rules_sha = hashlib.sha256(open(RULES, "rb").read()).hexdigest()
    c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    coins, word_times, creator_times, sessions = load(c)
    rows = {}
    for rule in ("S1", "S2", "S0"):
        by = {lab: [] for lab, _ in SETTINGS}
        for coin in coins:
            hour, half = coin["ts"] // 3600, 1 if datetime.fromtimestamp(coin["ts"], LOCAL).day <= 21 else 2
            for lab, s in SETTINGS:
                n, k = trade(rule, coin, s)
                by[lab].append((hour, half, n, k, coin["graduated"]))
        rows[rule] = by
    res = {r: evaluate(rows[r], 1 - 0.05 / 2) for r in ("S1", "S2")}
    info = evaluate(rows["S0"], 1 - 0.05 / 2)
    fl = [filters(coin, word_times, creator_times, sessions) for coin in coins]
    fres = {}
    for gk in ("G1", "G2", "G3", "G4", "G5", "G6", "G7"):
        by = {lab: [t for t, f in zip(rows["S1"][lab], fl) if f[gk]] for lab, _ in SETTINGS}
        fres[gk] = evaluate(by, 1 - 0.05 / 7) if by["base"] else None
    write_report(res, fres, info, coins, rules_sha)


NAMES = {"S1": "First-minute sniper, worst price (high)", "S2": "One-minute-late sniper",
         "S0": "INFO ONLY: first trade of the creation minute (open)",
         "G1": "Dev buy >= 1 SOL", "G2": "No dev buy", "G3": "X link is a specific post", "G4": "No X link",
         "G5": "Hot word in the name", "G6": "Factory creator (>= 5 earlier coins)",
         "G7": "First-time creator"}


def write_report(res, fres, info, coins, rules_sha):
    P = lambda x: f"{100 * x:+.1f}%"
    L = ["# Pump.fun step 4: results of the pre-registered sniping paper test", "",
         f"- Run: {datetime.now(LOCAL):%d/%m/%Y %H:%M} local, once, read-only.",
         f"- Rules file sha256 at run time: {rules_sha}",
         f"- Sampled coins: {len(coins)} (graduated: {sum(c['graduated'] for c in coins)}, "
         f"fetch failed: {sum(c['failed'] for c in coins)})", "",
         "| | Rule / filter | Trades | Win rate | Mean net | Interval | 1st half | 2nd half | Slip ×2 | "
         "TP+50 | TP+200 | SL−30 | SL−60 | No-trade = stop | 0.2 SOL/trade | PASS |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    allr = list(res.items()) + list(fres.items()) + [("S0", info)]
    for k, r in allr:
        if r is None:
            L.append(f"| {k} | {NAMES[k]} | 0 | | | | | | | | | | | | | no trades |")
            continue
        nv = [P(r["near"][lab]) for lab, _ in NEARBY]
        verdict = "info" if k == "S0" else ("**PASS**" if r["passed"] else "fail")
        L.append(f"| {k} | {NAMES[k]} | {r['n']} | {r['win']:.0f}% | {P(r['mean'])} | {P(r['lo'])} … {P(r['hi'])} | "
                 f"{P(r['halves'][0])} ({r['n_halves'][0]}) | {P(r['halves'][1])} ({r['n_halves'][1]}) | "
                 f"{P(r['slip2'])} | {' | '.join(nv)} | {P(r['notrade_stop'])} | {r['sol']:+.2f} SOL | {verdict} |")
    L += ["", "Interval: 97.5% for S1–S2 (and S0), 99.29% for G1–G7 (hour-block bootstrap, 10,000 resamples).", "",
          "## Pass checks (1 = mean > 0 and interval above 0, 2 = both halves, 3 = slip ×2, 4 = ≥ 3 of 4 nearby, "
          "5 = no-trade coins as stops)", ""]
    for k, r in list(res.items()) + list(fres.items()):
        if r:
            L.append(f"- {k}: " + ", ".join(f"{i + 1} {'yes' if v else 'no'}" for i, v in enumerate(r["ok"])))
    L += ["", "## For information only (does not change pass/fail)", ""]
    for k, r in allr:
        if r:
            L.append(f"- {k}: exits {r['kinds']}; trades in coins that graduated: {r['grad']}")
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
