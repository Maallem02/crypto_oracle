"""READ-ONLY reader of pump.fun bonding-curve trades (who bought/sold, when, how much) for step 3 (copy-trading).

Coins: the recorder's fixed 3% random sample created 17/11/2026 05:19 - 27/11/2026 00:00 local, read in a random
order (seed 20261130) so that the coins finished at any moment are still a random subset.
Window: each coin's first 2 h (creation - 60 s to creation + 7 200 s), curve trades only.

Source: the public Solana RPC, methods getSignaturesForAddress and getTransaction ONLY. No keys, no signing,
never sends a transaction. Paced under the public limits. Resumable: progress lives in data/pumpfun/pf_wallets.db.
The recorder database is opened read-only.

Storage is compact (v2, 01/12/2026, after v1 filled the disk): only successful transactions are listed, a listed
signature is deleted once its transaction is read, wallets are stored once and referred to by number.
A second thread lists the coins' signatures while the main thread reads transactions.

    python SESSION_HANDOFF/scripts/pf_wallet_reader.py --check     decode a few real trades and verify them
    python SESSION_HANDOFF/scripts/pf_wallet_reader.py --run       read everything (resumes where it stopped)
    python SESSION_HANDOFF/scripts/pf_wallet_reader.py --status    progress
    python SESSION_HANDOFF/scripts/pf_wallet_reader.py --migrate OLD NEW   convert a v1 database to v2
"""
import base64, hashlib, os, random, sqlite3, struct, sys, threading, time
from datetime import datetime, timedelta, timezone

import requests

RPC = "https://api.mainnet-beta.solana.com"
METHODS = ("getSignaturesForAddress", "getTransaction")                # the only methods ever called (read-only)
SRC = "data/pumpfun/pumpfun.db"
DST = "data/pumpfun/pf_wallets.db"
LOG = "data/pumpfun/pf_wallets.log"
PUMP = "6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P"
EVT = hashlib.sha256(b"event:TradeEvent").digest()[:8]
CPI_TAG = bytes.fromhex("e445a52e51cb9a1d")                            # Anchor emit_cpi! instruction tag
LOCAL = timezone(timedelta(hours=1))
LO = int(datetime(2026, 11, 17, 5, 19, tzinfo=LOCAL).timestamp())
HI = int(datetime(2026, 11, 27, 0, 0, tzinfo=LOCAL).timestamp())
WINDOW, BEFORE, ORDER_SEED = 7200, 60, 20261130
MAX_TRIES = 5                                                           # per transaction and per coin listing
MIN_FREE_MB = 300                                                       # pause if the disk gets this low

SCHEMA = """
CREATE TABLE IF NOT EXISTS coins (id INTEGER PRIMARY KEY, mint TEXT UNIQUE, curve TEXT, ts INTEGER, ord INTEGER,
    sig_status TEXT DEFAULT 'todo', n_sigs INTEGER, n_ok INTEGER, status TEXT DEFAULT 'todo', error TEXT,
    tries INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS sigs (coin INTEGER, pos INTEGER, sig BLOB, slot INTEGER, tries INTEGER DEFAULT 0,
    PRIMARY KEY (coin, pos)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS failed (coin INTEGER, pos INTEGER, sig TEXT, slot INTEGER, error TEXT,
    PRIMARY KEY (coin, pos));
CREATE TABLE IF NOT EXISTS wallets (id INTEGER PRIMARY KEY, addr TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS trades (coin INTEGER, slot INTEGER, pos INTEGER, ix INTEGER, user INTEGER,
    is_buy INTEGER, sol INTEGER, tok INTEGER, ts INTEGER, vsol INTEGER, vtok INTEGER, payer INTEGER,
    PRIMARY KEY (coin, slot, pos, ix)) WITHOUT ROWID;
"""
# trades: one row per pump TradeEvent of the coin in a successful transaction. (slot, pos) = the transaction's place
# in the coin's time-ordered signature list; ix = event number inside the transaction. payer = the transaction's fee
# payer when it differs from the trading wallet (else NULL).

_A = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_AI = {ch: i for i, ch in enumerate(_A)}


def b58d(s):
    n = 0
    for ch in s:
        n = n * 58 + _AI[ch]
    b = n.to_bytes((n.bit_length() + 7) // 8, "big") if n else b""
    return b"\0" * (len(s) - len(s.lstrip("1"))) + b


def b58e(b):
    n, out = int.from_bytes(b, "big"), ""
    while n:
        n, r = divmod(n, 58)
        out = _A[r] + out
    return "1" * (len(b) - len(b.lstrip(b"\0"))) + out


def parse_trade(b):
    """pump TradeEvent (first stable fields) from bytes starting at the event discriminator."""
    if b[:8] != EVT or len(b) < 8 + 105:
        return None
    p = 8
    mint = b58e(b[p:p + 32]); p += 32
    sol, tok = struct.unpack_from("<QQ", b, p); p += 16
    is_buy = b[p]; p += 1
    user = b58e(b[p:p + 32]); p += 32
    ts, vsol, vtok = struct.unpack_from("<qQQ", b, p)
    return dict(mint=mint, sol=sol, tok=tok, is_buy=int(bool(is_buy)), user=user, ts=ts, vsol=vsol, vtok=vtok)


def trade_events(tx):
    meta = tx.get("meta") or {}
    msg = (tx.get("transaction") or {}).get("message") or {}
    keys = list(msg.get("accountKeys") or [])
    la = meta.get("loadedAddresses") or {}
    keys += list(la.get("writable") or []) + list(la.get("readonly") or [])
    out = []
    for grp in meta.get("innerInstructions") or []:
        for ix in grp.get("instructions") or []:
            k = ix.get("programIdIndex")
            if k is None or k >= len(keys) or keys[k] != PUMP:
                continue
            d = b58d(ix.get("data") or "")
            if d[:8] == CPI_TAG:
                e = parse_trade(d[8:])
                if e:
                    out.append(e)
    if not out:                                                          # older style: events in the logs
        for line in meta.get("logMessages") or []:
            if line.startswith("Program data: "):
                try:
                    e = parse_trade(base64.b64decode(line[14:]))
                except Exception:
                    e = None
                if e:
                    out.append(e)
    return out


class RpcError(Exception):
    pass


class Pacer:
    """Global pace for one method, shared by all threads. Slows down 30% on each 429, speeds up 0.5% per success."""
    def __init__(self, interval, fastest, slowest):
        self.interval, self.fastest, self.slowest = interval, fastest, slowest
        self.next, self.lock = 0.0, threading.Lock()

    def wait(self):
        with self.lock:
            now = time.time()
            t = max(self.next, now)
            self.next = t + self.interval
        if t > now:
            time.sleep(t - now)

    def ok(self):
        with self.lock:
            self.interval = max(self.fastest, self.interval * 0.995)

    def hit(self):
        with self.lock:
            self.interval = min(self.slowest, self.interval * 1.3)


# measured 01/12/2026: the public server allows about 1 getTransaction per second (faster -> mostly 429s)
PACE = {"getSignaturesForAddress": Pacer(0.5, 0.5, 10.0), "getTransaction": Pacer(1.1, 0.8, 30.0)}
WORKERS = 4                                                             # getTransaction requests in flight
_tl = threading.local()
calls = {"n": 0, "429": 0}


def rpc(method, params):
    assert method in METHODS                                            # read-only methods only
    if not hasattr(_tl, "s"):
        _tl.s = requests.Session()
    pace = PACE[method]
    for attempt in range(8):
        pace.wait()
        calls["n"] += 1
        try:
            r = _tl.s.post(RPC, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, timeout=30)
        except requests.RequestException:
            time.sleep(5 * (attempt + 1))
            continue
        if r.status_code == 429:
            calls["429"] += 1
            pace.hit()
            time.sleep(5 * (attempt + 1))
            continue
        if r.status_code != 200:
            time.sleep(5 * (attempt + 1))
            continue
        j = r.json()
        if "error" in j:
            if j["error"].get("code") in (429, -32429):
                calls["429"] += 1
                pace.hit()
                time.sleep(5 * (attempt + 1))
                continue
            raise RpcError(str(j["error"])[:200])
        pace.ok()
        return j.get("result")
    raise RpcError(f"{method}: gave up after retries")


def db(path=DST):
    c = sqlite3.connect(path, timeout=60)
    c.execute("PRAGMA journal_mode=WAL")
    c.executescript(SCHEMA)
    c.commit()
    return c


def seed_coins(c):
    if c.execute("SELECT COUNT(*) FROM coins").fetchone()[0]:
        return
    src = sqlite3.connect(f"file:{SRC}?mode=ro", uri=True)
    rows = src.execute("SELECT t.mint, COALESCE(t.curve_key, f.pool), t.ts FROM pf_tokens t JOIN pf_fetch f ON "
                       "f.mint=t.mint AND f.kind='sample' WHERE t.ts>=? AND t.ts<? ORDER BY t.ts", (LO, HI)).fetchall()
    order = list(range(len(rows)))
    random.Random(ORDER_SEED).shuffle(order)
    c.executemany("INSERT INTO coins (mint, curve, ts, ord) VALUES (?,?,?,?)",
                  [(m, cv, ts, o) for (m, cv, ts), o in zip(rows, order)])
    c.execute("UPDATE coins SET sig_status='nocurve', status='nocurve' WHERE curve IS NULL")
    c.commit()


def jump_sig(c, ts):
    """A known signature from a sampled coin created >= 12 min after this coin's window end (so every signature of
    that coin is after the window), or None. The server lists backwards from any known transaction, which skips
    the millions of later transactions some busy curve accounts get."""
    k = c.execute("SELECT k.id FROM coins k WHERE k.ts >= ? AND EXISTS (SELECT 1 FROM sigs s WHERE s.coin=k.id) "
                  "ORDER BY k.ts LIMIT 1", (ts + WINDOW + 720,)).fetchone()
    if not k:
        return None
    r = c.execute("SELECT sig FROM sigs WHERE coin=? ORDER BY pos LIMIT 1", (k[0],)).fetchone()
    return b58e(r[0]) if r else None


def window_sigs(curve, ts, jump=None):
    """All signatures touching the curve account in [ts-60, ts+7200], oldest first (pages of 1 000, newest first)."""
    got, before = [], jump
    if jump:
        res = rpc("getSignaturesForAddress", [curve, {"limit": 1, "before": jump, "commitment": "confirmed"}]) or []
        if res and (res[0].get("blockTime") or 0) <= ts + WINDOW:
            before = None                                               # guard: never start inside the window
    while True:
        opt = {"limit": 1000, "commitment": "confirmed"}
        if before:
            opt["before"] = before
        res = rpc("getSignaturesForAddress", [curve, opt]) or []
        stop = False
        for s in res:
            bt = s.get("blockTime")
            if bt is None or bt > ts + WINDOW:
                continue
            if bt < ts - BEFORE:
                stop = True
                break
            got.append(s)
        if stop or len(res) < 1000:
            break
        before = res[-1]["signature"]
    got.reverse()
    return got


def list_sigs(c, cid, curve, ts):
    save_sigs(c, cid, window_sigs(curve, ts))


def save_sigs(c, cid, got):
    ok = [(cid, i, b58d(s["signature"]), s.get("slot")) for i, s in enumerate(got) if s.get("err") is None]
    c.executemany("INSERT OR IGNORE INTO sigs (coin, pos, sig, slot) VALUES (?,?,?,?)", ok)
    c.execute("UPDATE coins SET sig_status='done', n_sigs=?, n_ok=? WHERE id=?", (len(got), len(ok), cid))
    c.commit()


_wid = {}


def wallet(c, addr):
    i = _wid.get(addr)
    if i is None:
        c.execute("INSERT OR IGNORE INTO wallets (addr) VALUES (?)", (addr,))
        i = _wid[addr] = c.execute("SELECT id FROM wallets WHERE addr=?", (addr,)).fetchone()[0]
    return i


def get_tx(sig):
    """Worker thread: the transaction, or the RpcError (no database work here)."""
    try:
        tx = rpc("getTransaction", [b58e(sig), {"encoding": "json", "maxSupportedTransactionVersion": 1,
                                                "commitment": "confirmed"}])
        return tx if tx is not None else RpcError("transaction not found")
    except RpcError as e:
        return e
    except Exception as e:                                              # e.g. bad JSON: retried like an RPC error
        return RpcError(repr(e)[:200])


def store_tx(c, cid, mint, pos, slot, tx):
    payer = (((tx.get("transaction") or {}).get("message") or {}).get("accountKeys") or [None])[0]
    rows = []
    for i, e in enumerate(e for e in trade_events(tx) if e["mint"] == mint):
        p = None if payer in (None, e["user"]) else wallet(c, payer)
        rows.append((cid, slot, pos, i, wallet(c, e["user"]), e["is_buy"], e["sol"], e["tok"], e["ts"], e["vsol"],
                     e["vtok"], p))
    c.executemany("INSERT OR IGNORE INTO trades VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    c.execute("DELETE FROM sigs WHERE coin=? AND pos=?", (cid, pos))
    return len(rows)


def log(msg):
    line = f"{datetime.now(LOCAL):%d/%m %H:%M:%S} {msg}"
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def free_mb(path=DST):
    import shutil
    return shutil.disk_usage(os.path.dirname(os.path.abspath(path))).free / 2 ** 20


def status(c=None):
    c = c or db()
    q = lambda s: c.execute(s).fetchone()
    n, listed, done, failed, nok = q("SELECT COUNT(*), SUM(sig_status='done'), SUM(status='done'), "
                                     "SUM(status='failed'), SUM(n_ok) FROM coins WHERE status!='nocurve'")
    listed, done, failed, nok = listed or 0, done or 0, failed or 0, nok or 0
    todo = q("SELECT COUNT(*) FROM sigs")[0]
    nf = q("SELECT COUNT(*) FROM failed")[0]
    nt, nw = q("SELECT COUNT(*) FROM trades")[0], q("SELECT COUNT(*) FROM wallets")[0]
    unlisted = n - listed - failed
    est = todo + (unlisted * nok / listed if listed else 0)
    print(f"coins {n} (+{q('SELECT COUNT(*) FROM coins')[0] - n} without curve): listed {listed}, fully read {done}, "
          f"failed {failed} | transactions to read {todo} (+~{est - todo:.0f} not listed yet), failed {nf} | "
          f"trades {nt}, wallets {nw} | about {est / 1.0 / 86400:.1f} days left at 1/s | disk free {free_mb():.0f} MB")


def _lister(stop):
    c = db()
    while not stop.is_set():
        row = c.execute("SELECT id, mint, curve, ts, tries FROM coins WHERE status='todo' AND sig_status='todo' "
                        "ORDER BY (tries>0), ord LIMIT 1").fetchone()
        if not row:
            return
        cid, mint, curve, ts, tries = row
        try:
            try:
                got = window_sigs(curve, ts, jump_sig(c, ts))           # network outside any write
            except RpcError as e:
                c.execute("UPDATE coins SET tries=tries+1, error=?, status=CASE WHEN tries+1>=? THEN 'failed' "
                          "ELSE status END WHERE id=?", (str(e)[:200], MAX_TRIES, cid))
                c.commit()
                log(f"coin {mint[:8]} listing error ({tries + 1}/{MAX_TRIES}): {e}")
                time.sleep(60)
                continue
            save_sigs(c, cid, got)
        except Exception as e:                                          # e.g. database busy: never die
            try:
                c.rollback()
            except Exception:
                pass
            log(f"lister error: {e!r} - waiting 60 s")
            time.sleep(60)


def run():
    c = db()
    seed_coins(c)
    _wid.update({a: i for i, a in c.execute("SELECT id, addr FROM wallets")})
    log(f"reader v2 started, disk free {free_mb():.0f} MB")
    stop = threading.Event()
    th = threading.Thread(target=_lister, args=(stop,), daemon=True)
    th.start()
    from concurrent.futures import ThreadPoolExecutor
    pool = ThreadPoolExecutor(WORKERS)
    t0, ntx, nev, last_log = time.time(), 0, 0, 0
    try:
        while True:
            if free_mb() < MIN_FREE_MB:
                log(f"disk free {free_mb():.0f} MB < {MIN_FREE_MB} MB - paused, checking again in 10 min")
                time.sleep(600)
                continue
            # coins in random order; a batch can span coins. Failed reads stay in the table and come back later.
            batch = c.execute("SELECT s.coin, k.mint, s.pos, s.sig, s.slot, s.tries FROM coins k JOIN sigs s "
                              "ON s.coin=k.id WHERE k.status='todo' AND k.sig_status='done' "
                              "ORDER BY k.ord, s.pos LIMIT 120").fetchall()
            if not batch:
                c.execute("UPDATE coins SET status='done' WHERE status='todo' AND sig_status='done' "
                          "AND NOT EXISTS (SELECT 1 FROM sigs WHERE sigs.coin=coins.id)")
                c.commit()
                if th.is_alive():
                    time.sleep(5)
                    continue
                break
            got = list(pool.map(get_tx, [b[3] for b in batch]))       # network first, then one short write
            for (cid, mint, pos, sig, slot, tries), res in zip(batch, got):
                if isinstance(res, RpcError):
                    if tries + 1 >= MAX_TRIES:
                        c.execute("INSERT OR REPLACE INTO failed VALUES (?,?,?,?,?)",
                                  (cid, pos, b58e(sig), slot, str(res)[:200]))
                        c.execute("DELETE FROM sigs WHERE coin=? AND pos=?", (cid, pos))
                    else:
                        c.execute("UPDATE sigs SET tries=tries+1 WHERE coin=? AND pos=?", (cid, pos))
                else:
                    nev += store_tx(c, cid, mint, pos, slot, res)
                ntx += 1
            c.execute("UPDATE coins SET status='done' WHERE status='todo' AND sig_status='done' "
                      "AND NOT EXISTS (SELECT 1 FROM sigs WHERE sigs.coin=coins.id)")
            c.commit()
            if ntx - last_log >= 1000:
                last_log = ntx
                log(f"{ntx} transactions this run, {ntx / (time.time() - t0):.2f}/s, {nev} trades, "
                    f"429s {calls['429']}, pace {PACE['getTransaction'].interval:.2f}s, disk free {free_mb():.0f} MB")
    finally:
        stop.set()
        pool.shutdown(wait=False)
    log("reader finished")
    status(c)


def migrate(old, new):
    """v1 -> v2: keep the coins and the successful signatures still to read (v1 had read none)."""
    assert not os.path.exists(new), new
    o = sqlite3.connect(f"file:{old}?mode=ro", uri=True)
    assert o.execute("SELECT COUNT(*) FROM trades").fetchone()[0] == 0
    assert o.execute("SELECT COUNT(*) FROM sigs WHERE status NOT IN ('todo','skip')").fetchone()[0] == 0
    n = sqlite3.connect(new)
    n.execute("PRAGMA journal_mode=OFF")
    n.executescript(SCHEMA)
    nok = dict(o.execute("SELECT mint, COUNT(*) FROM sigs WHERE status='todo' GROUP BY mint"))
    ids = {}
    for mint, curve, ts, ordn, sst, ns, st, err, tries in o.execute(
            "SELECT mint, curve, ts, ord, sig_status, n_sigs, status, error, tries FROM coins ORDER BY ord"):
        cur = n.execute("INSERT INTO coins (mint, curve, ts, ord, sig_status, n_sigs, n_ok, status, error, tries) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (mint, curve, ts, ordn, sst, ns, nok.get(mint, 0) if sst == "done" else None, st, err,
                         tries or 0))
        ids[mint] = cur.lastrowid
    rows = []
    for mint, pos, sig, slot, tries in o.execute("SELECT mint, pos, sig, slot, tries FROM sigs WHERE status='todo'"):
        b = b58d(sig)
        assert len(b) == 64 and b58e(b) == sig, sig
        rows.append((ids[mint], pos, b, slot, tries or 0))
    n.executemany("INSERT INTO sigs (coin, pos, sig, slot, tries) VALUES (?,?,?,?,?)", rows)
    n.commit()
    a = o.execute("SELECT COUNT(*), SUM(sig_status='done'), SUM(status='nocurve') FROM coins").fetchone()
    b = n.execute("SELECT COUNT(*), SUM(sig_status='done'), SUM(status='nocurve') FROM coins").fetchone()
    s_old = o.execute("SELECT COUNT(*) FROM sigs WHERE status='todo'").fetchone()[0]
    s_new = n.execute("SELECT COUNT(*) FROM sigs").fetchone()[0]
    print("coins old/new", a, b, "| signatures to read old/new", s_old, s_new)
    assert a == b and s_old == s_new
    n.execute("PRAGMA journal_mode=WAL")
    n.close()
    print("migration OK")


def check():
    """Decode a few real trades of one sampled coin and compare with the token-balance changes."""
    src = sqlite3.connect(f"file:{SRC}?mode=ro", uri=True)
    rows = src.execute("SELECT t.mint, t.curve_key, t.ts FROM pf_tokens t JOIN pf_fetch f ON f.mint=t.mint AND "
                       "f.kind='sample' AND f.status='done' AND f.n_bars>=20 WHERE t.ts>=? AND t.ts<? LIMIT 400",
                       (LO, HI)).fetchall()
    mint, curve, ts = random.Random(1).choice(rows)
    allsig = window_sigs(curve, ts)
    res = [s for s in allsig if s.get("err") is None]
    print(f"coin {mint} | {len(allsig)} tx in window, {len(res)} successful")
    ok = bad = 0
    for s in res[:12]:
        tx = rpc("getTransaction", [s["signature"], {"encoding": "json", "maxSupportedTransactionVersion": 1,
                                                     "commitment": "confirmed"}])
        evs = [e for e in trade_events(tx) if e["mint"] == mint]
        meta = tx["meta"]
        bal = {}
        for side, lst in (("pre", meta.get("preTokenBalances") or []), ("post", meta.get("postTokenBalances") or [])):
            for b in lst:
                if b.get("mint") == mint:
                    bal.setdefault(b.get("owner"), {})[side] = int(b["uiTokenAmount"]["amount"])
        for e in evs:
            d = bal.get(e["user"], {})
            diff = d.get("post", 0) - d.get("pre", 0)
            want = e["tok"] if e["is_buy"] else -e["tok"]
            good = diff == want
            ok += good; bad += not good
            print(f"  {'BUY ' if e['is_buy'] else 'SELL'} user {e['user'][:8]} sol {e['sol'] / 1e9:.4f} tok {e['tok']} "
                  f"| balance change {diff} {'OK' if good else 'MISMATCH'} | t-{e['ts'] - s['blockTime']:+d}s "
                  f"| vsol {e['vsol'] / 1e9:.2f}")
        if not evs:
            print(f"  (no trade event: {s['signature'][:10]}… e.g. create)")
    print(f"CHECK: {ok} trades match the token balances, {bad} mismatch")


if __name__ == "__main__":
    if "--check" in sys.argv:
        check()
    elif "--run" in sys.argv:
        run()
    elif "--status" in sys.argv:
        status()
    elif "--migrate" in sys.argv:
        i = sys.argv.index("--migrate")
        migrate(sys.argv[i + 1], sys.argv[i + 2])
    else:
        print(__doc__)
