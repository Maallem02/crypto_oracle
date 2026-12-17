"""Tests de l'enregistreur pump.fun (features/pumpfun/recorder.py) — base temporaire,
GeckoTerminal simulé. Option --live : 60 s d'écoute réelle de PumpPortal + une vraie
lecture GeckoTerminal, toujours dans une base temporaire.
Lancer : PYTHONIOENCODING=utf-8 venv/Scripts/python.exe SESSION_HANDOFF/scripts/test_pumpfun_recorder.py [--live]
"""
import json
import os
import sys
import tempfile
import threading
import time
import zlib

BK = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, BK)
os.chdir(BK)
import features.pumpfun.recorder as R

TMP = tempfile.mkdtemp(prefix="pf_test_")
R.DATA_DIR = TMP
R.DB_PATH = os.path.join(TMP, "pf.db")
R._STATE_FILE = os.path.join(TMP, "pf_state.json")
R._ready = False
R.GT_MIN_GAP = 0.0
R.init_db()
FAILS = []


def check(name, cond, info=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  [{info}]" if info and not cond else ""))
    if not cond:
        FAILS.append(name)


def create_msg(mint, curve="CURVE" , **kw):
    d = {"signature": "sig" + mint, "mint": mint, "traderPublicKey": "DEV", "txType": "create",
         "initialBuy": 1000.0, "solAmount": 0.5, "bondingCurveKey": curve, "vTokensInBondingCurve": 1.07e9,
         "vSolInBondingCurve": 30.5, "marketCapSol": 28.5, "name": "Test", "symbol": "TST",
         "uri": "https://x", "is_mayhem_mode": False, "pool": "pump"}
    d.update(kw)
    return d


# ── 1. messages du flux ──────────────────────────────────────────────────────
print("\n== 1. stream messages")
mints = [f"M{i:04d}pump" for i in range(2000)]
sample_m = next(m for m in mints if R.in_sample(m))
plain_m = next(m for m in mints if not R.in_sample(m))
share = sum(R.in_sample(m) for m in mints) / len(mints)
check("sample share ≈ 3 %", 0.015 < share < 0.05, f"{share:.3f}")
check("sample draw is fixed (same mint, same answer)", R.in_sample(sample_m) and R.in_sample(sample_m))

c = R._db()
now = int(time.time()) - 5 * 86400          # 5 jours plus tôt : tout est « dû »
check("create -> 'create'", R.handle_message(c, create_msg(plain_m, newField=7), now) == "create")
row = c.execute("SELECT * FROM pf_tokens WHERE mint=?", (plain_m,)).fetchone()
check("token stored with fields", row and row["creator"] == "DEV" and row["dev_sol"] == 0.5
      and row["curve_key"] == "CURVE" and row["mayhem"] == 0 and row["sample"] == 0)
check("unknown fields kept in extra", row and json.loads(row["extra"]) == {"newField": 7})
check("not in sample -> no candle job",
      c.execute("SELECT COUNT(*) FROM pf_fetch WHERE mint=?", (plain_m,)).fetchone()[0] == 0)
R.handle_message(c, create_msg(plain_m, name="Other"), now + 5)
check("duplicate create ignored",
      c.execute("SELECT name FROM pf_tokens WHERE mint=?", (plain_m,)).fetchone()[0] == "Test")

R.handle_message(c, create_msg(sample_m, curve="CURVE2"), now)
f = c.execute("SELECT * FROM pf_fetch WHERE mint=?", (sample_m,)).fetchone()
check("sample token -> curve candles job at +2 h", f and f["kind"] == "sample" and f["pool"] == "CURVE2"
      and f["t1"] == now + R.SAMPLE_WINDOW and f["due_ts"] == now + R.SAMPLE_WINDOW + 120)

check("subscription confirmation ignored",
      R.handle_message(c, {"message": "Successfully subscribed to token creation events."}, now) == "ignored")
check("trade message ignored", R.handle_message(c, {"txType": "buy", "mint": plain_m}, now) == "ignored")

mig_t = now + 3600
check("migrate -> 'migrate'",
      R.handle_message(c, {"signature": "msig", "mint": plain_m, "txType": "migrate", "pool": "pump-amm"},
                       mig_t) == "migrate")
m = c.execute("SELECT * FROM pf_migrations WHERE mint=?", (plain_m,)).fetchone()
check("migration stored with raw message", m and m["ts"] == mig_t and m["pool"] == "pump-amm"
      and json.loads(m["raw"])["signature"] == "msig")
fc = c.execute("SELECT * FROM pf_fetch WHERE mint=? AND kind='curve'", (plain_m,)).fetchone()
check("graduation -> curve job (known curve, from creation to graduation)",
      fc and fc["pool"] == "CURVE" and fc["t0"] == now - 60 and fc["t1"] == mig_t + 120
      and fc["due_ts"] == mig_t + R.CURVE_DELAY)
fa = c.execute("SELECT * FROM pf_fetch WHERE mint=? AND kind='amm'", (plain_m,)).fetchone()
check("graduation -> PumpSwap job (first 1,000 min, read ~17 h later)",
      fa and fa["pool"] is None and fa["t1"] == mig_t + R.AMM_WINDOW and fa["due_ts"] == mig_t + R.AMM_DELAY)
R.handle_message(c, {"mint": "UNSEENpump", "txType": "migrate"}, mig_t)
fu = c.execute("SELECT * FROM pf_fetch WHERE mint='UNSEENpump' AND kind='curve'").fetchone()
check("graduation of a token created before recording: pool looked up later",
      fu and fu["pool"] is None and fu["t0"] is None)
R.handle_message(c, {"mint": plain_m, "txType": "migrate"}, mig_t + 10)
check("second migration message: no duplicate candle jobs",
      c.execute("SELECT COUNT(*) FROM pf_fetch WHERE mint=?", (plain_m,)).fetchone()[0] == 2)
c.close()

# ── 2. GeckoTerminal (simulé) ────────────────────────────────────────────────
print("\n== 2. candles (fake GeckoTerminal)")
calls = []


def fake_series(start, n):
    return [[start + 60 * i, 1.0, 2.0, 0.5, 1.5, 10.0] for i in range(n)]


SERIES = {"CURVE": fake_series(now - 60, 2500), "AMMPOOL": fake_series(mig_t, 1200),
          "CURVE2": fake_series(now - 60, 50)}
MODE = {"429": False, "pools": True}


def fake_get(path, params=None):
    calls.append((path, dict(params or {})))
    if MODE["429"]:
        R.status["gt_paused_until"] = time.time() + R.GT_PAUSE_429
        raise R._RateLimited()
    if path.startswith("/tokens/"):
        if not MODE["pools"]:
            return {"data": []}
        return {"data": [{"attributes": {"address": "AMMPOOL"}, "relationships": {"dex": {"data": {"id": "pumpswap"}}}},
                         {"attributes": {"address": "CURVEX"}, "relationships": {"dex": {"data": {"id": "pump-fun"}}}},
                         {"attributes": {"address": "RAY"}, "relationships": {"dex": {"data": {"id": "raydium"}}}}]}
    pool = path.split("/")[2]
    before = params["before_timestamp"]
    rows = [b for b in SERIES.get(pool, []) if b[0] < before]
    rows = rows[-params["limit"]:][::-1]            # le plus récent d'abord, comme l'API
    return {"data": {"attributes": {"ohlcv_list": rows}}}


R._gt_get = fake_get
check("find_pools keeps pump-fun and pumpswap only", R.find_pools("X") == {"pumpswap": "AMMPOOL", "pump-fun": "CURVEX"})
calls.clear()
b = R.fetch_minutes("CURVE", now - 60, mig_t + 120)
check("pages back until the window start", len(calls) == 1 and len(b) == 63, f"{len(calls)} calls {len(b)} bars")
b = R.fetch_minutes("CURVE", None, now - 60 + 60 * 2500)
check("pages stop at MAX_PAGES", len(b) == 2500 and len(calls) == 1 + 3)
check("oldest to newest, no duplicates", [x[0] for x in b] == sorted({x[0] for x in b}))
b = R.fetch_minutes("CURVE", now + 600, now + 1200)
check("window filter t0 <= t < t1", b and b[0][0] >= now + 600 and b[-1][0] < now + 1200 and len(b) == 10)

R.status["gt_paused_until"] = 0
c = R._db()
c.execute("UPDATE pf_fetch SET due_ts=0 WHERE kind IN ('curve','amm')")
c.execute("UPDATE pf_fetch SET due_ts=? WHERE mint=?", (int(time.time()) + 3600, sample_m))
c.commit()
c.close()
n = R.process_due(budget_s=30)
c = R._db()
fc = c.execute("SELECT * FROM pf_fetch WHERE mint=? AND kind='curve'", (plain_m,)).fetchone()
fa = c.execute("SELECT * FROM pf_fetch WHERE mint=? AND kind='amm'", (plain_m,)).fetchone()
check("due jobs processed", n >= 2 and fc["status"] == "done" and fa["status"] == "done", f"n={n}")
check("curve bars = creation to graduation", fc["n_bars"] == 63)
check("PumpSwap pool found and its first 1,000 minutes stored", fa["pool"] == "AMMPOOL" and fa["n_bars"] == 1000)
bars = json.loads(zlib.decompress(fa["data"]))
check("stored bars decode", bars[0][0] == mig_t and len(bars[0]) == 6)
check("load_bars helper", R.load_bars(plain_m, "amm") == bars and R.load_bars("nope", "amm") is None)
uns = c.execute("SELECT * FROM pf_fetch WHERE mint='UNSEENpump' AND kind='curve'").fetchone()
check("unseen token: curve pool from GeckoTerminal", uns["pool"] == "CURVEX")
check("not-yet-due jobs untouched",
      c.execute("SELECT status FROM pf_fetch WHERE mint=?", (sample_m,)).fetchone()[0] == "due")

# pool introuvable : nouvel essai plus tard, puis abandon
c.execute("INSERT INTO pf_fetch (mint, kind, t0, t1, due_ts) VALUES ('NOPOOL','amm',0,100,0)")
c.commit()
c.close()
MODE["pools"] = False
R.process_due(budget_s=30)
c = R._db()
r = c.execute("SELECT * FROM pf_fetch WHERE mint='NOPOOL'").fetchone()
check("no pool yet -> retry later", r["status"] == "due" and r["tries"] == 1 and r["due_ts"] > time.time() + 500
      and "no PumpSwap pool" in r["error"])
c.execute("UPDATE pf_fetch SET tries=?, due_ts=0 WHERE mint='NOPOOL'", (R.MAX_TRIES - 1,))
c.commit()
c.close()
R.process_due(budget_s=30)
c = R._db()
check("gives up after MAX_TRIES", c.execute("SELECT status FROM pf_fetch WHERE mint='NOPOOL'").fetchone()[0] == "failed")

# 429 : pause, rien n'est marqué en échec
c.execute("UPDATE pf_fetch SET due_ts=0 WHERE mint=?", (sample_m,))
c.commit()
c.close()
MODE.update({"429": True, "pools": True})
R.process_due(budget_s=30)
c = R._db()
r = c.execute("SELECT * FROM pf_fetch WHERE mint=?", (sample_m,)).fetchone()
check("429 -> job stays due, no try counted", r["status"] == "due" and r["tries"] == 0)
check("429 -> pause", R.status["gt_paused_until"] > time.time() + 60)
calls.clear()
check("while paused, nothing is called", R.process_due(budget_s=30) == 0 and not calls)
MODE["429"] = False
R.status["gt_paused_until"] = 0
R.process_due(budget_s=30)
check("after the pause the job is done",
      c.execute("SELECT status, n_bars FROM pf_fetch WHERE mint=?", (sample_m,)).fetchone()[:] == ("done", 50))
c.close()

# ── 3. statut ────────────────────────────────────────────────────────────────
print("\n== 3. status")
c = R._db()
t = int(time.time())
for i in range(100):                                  # 100 jetons nés il y a 2 jours, 2 gradués
    R.handle_message(c, create_msg(f"OLD{i}pump", curve=f"C{i}"), t - 2 * 86400)
for i in range(2):
    R.handle_message(c, {"mint": f"OLD{i}pump", "txType": "migrate"}, t - 2 * 86400 + 1800)
R.handle_message(c, create_msg("NEWpump"), t - 60)
c.execute("INSERT INTO pf_sessions (start_ts, end_ts) VALUES (?,?)", (t - 7200, t - 3600))
c.commit()
c.close()
s = R.pf_status()
check("status: graduation rate on tokens older than 24 h",
      s["graduation_rate"]["tokens_older_than_24h"] == 102 and s["graduation_rate"]["graduated"] == 3,
      json.dumps(s["graduation_rate"]))
check("status: last 24 h counts", s["last_24h"]["new_tokens"] == 1 and s["last_24h"]["graduations"] == 0)
check("status: hours listened from sessions", s["last_24h"]["hours_listened"] == 1.0, s["last_24h"])
check("status: recent graduations with minutes to graduate",
      any(r["minutes_to_graduate"] == 30.0 for r in s["recent_graduations"]))
check("status: candle counters", s["candles"]["done"] >= 4 and s["candles"]["failed"] == 1)
check("status is JSON", bool(json.dumps(s)))

# ── 4. sécurité ──────────────────────────────────────────────────────────────
print("\n== 4. safety")
src = open(R.__file__, encoding="utf-8").read().lower()
for word in ("private", "keypair", "secret", "sign_transaction", "sendtransaction", "trade-local", "api/trade",
             "metatrader", "order_send"):
    check(f"recorder has no '{word}'", word not in src)
check("only the free streams are subscribed",
      src.count('"method"') == 2 and "subscribenewtoken" in src and "subscribemigration" in src
      and "subscribetokentrade" not in src and "subscribeaccounttrade" not in src)
check("one websocket connection only (single thread guarded by a lock)", src.count("ws_connect(") == 1)
main_src = open(os.path.join(BK, "main.py"), encoding="utf-8").read()
check("main.py schedules pf_job and includes the router",
      "pf_job" in main_src and "pumpfun_router" in main_src)
gi = open(os.path.join(BK, ".gitignore"), encoding="utf-8").read()
check(".gitignore covers the state file", "features/pumpfun/pf_state.json" in gi)

# ── 5. réel (option) ─────────────────────────────────────────────────────────
if "--live" in sys.argv:
    print("\n== 5. live (60 s, temporary database)")
    import importlib
    import requests
    importlib.reload(R)
    R.DATA_DIR = TMP
    R.DB_PATH = os.path.join(TMP, "live.db")
    R._STATE_FILE = os.path.join(TMP, "pf_state.json")
    R._persist = lambda: None
    R._ready = False
    R.init_db()
    R.ensure_stream()
    time.sleep(60)
    R._stop.set()
    time.sleep(3)
    c = R._db()
    n_tok = c.execute("SELECT COUNT(*) FROM pf_tokens").fetchone()[0]
    sess = c.execute("SELECT * FROM pf_sessions").fetchall()
    tok = c.execute("SELECT * FROM pf_tokens ORDER BY ts LIMIT 1").fetchone()
    c.close()
    check("live: tokens received", n_tok > 0, f"{n_tok}")
    check("live: session recorded and closed", len(sess) == 1 and sess[0]["end_ts"] >= sess[0]["start_ts"])
    if tok:
        for _ in range(4):                        # l'index jeton -> pools a quelques minutes de retard
            time.sleep(30)
            p = R.find_pools(tok["mint"])
            if p:
                break
        check("live: GeckoTerminal knows the new token's curve", p.get("pump-fun") == tok["curve_key"], str(p))
        bars = R.fetch_minutes(tok["curve_key"], tok["ts"] - 60, int(time.time()) + 60)
        check("live: curve candles readable", isinstance(bars, list), str(len(bars)))
        print(f"   {n_tok} tokens in 60 s; first: {tok['symbol']} curve bars so far: {len(bars)}")

print("\nALL PASSED" if not FAILS else f"\n{len(FAILS)} FAILED: {FAILS}")
