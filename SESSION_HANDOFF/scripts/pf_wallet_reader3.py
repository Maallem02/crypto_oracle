"""READ-ONLY reader v3 of pump.fun bonding-curve trades for step 3 (copy-trading), through Helius.

Same coins, same window and same decoding as v2 (pf_wallet_reader.py), but each call returns up to 1 000 whole
transactions (Helius getTransactionsForAddress, filtered on the window's block times and on successful
transactions) instead of one. v2 listed 4.37 million transactions, about 50 days at the public server's 1 per second.

The Helius key is read from .env (HELIUS_API_KEY, put there by the user) and is NEVER printed or logged: every
message that could contain the request URL is cleaned first. Only one read-only method is ever called.

Checks: every coin's transaction count must equal the count v2 listed from the public server (n_pub). A coin
with FEWER transactions is recorded in the `failed` table (step 3 note 1 treats it like an unreadable transaction).
--check compares the decoded trades with the trades v2 read from the public server, trade by trade.

    python SESSION_HANDOFF/scripts/pf_wallet_reader3.py --seed     copy the coins (+ v2 trades for --check) from v2
    python SESSION_HANDOFF/scripts/pf_wallet_reader3.py --check    compare a few coins with v2, try one busy coin
    python SESSION_HANDOFF/scripts/pf_wallet_reader3.py --run      read everything (resumes where it stopped)
    python SESSION_HANDOFF/scripts/pf_wallet_reader3.py --status   progress
"""
import os, random, sqlite3, sys, threading, time
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pf_wallet_reader import BEFORE, LOCAL, WINDOW, Pacer, b58d, b58e, trade_events  # noqa: E402

V2 = os.environ.get("PF_WALLETS_V2", "D:/crypto_oracle_pf/pf_wallets.db")
DST = os.environ.get("PF_WALLETS_DB", "D:/crypto_oracle_pf/pf_wallets3.db")
LOG = os.path.join(os.path.dirname(DST), "pf_wallets3.log")
METHOD = "getTransactionsForAddress"
MAX_TRIES = 5
MIN_FREE_MB = 200                         # pause if the database's drive gets this low
CREDIT_CAP = 900_000                      # free plan: 1 000 000 credits a month; stop well before
COINS_IN_FLIGHT = 6

SCHEMA = """
CREATE TABLE IF NOT EXISTS coins (id INTEGER PRIMARY KEY, mint TEXT UNIQUE, curve TEXT, ts INTEGER, ord INTEGER,
    n_pub INTEGER, n_tx INTEGER DEFAULT 0, token TEXT, status TEXT DEFAULT 'todo', error TEXT,
    tries INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS failed (coin INTEGER, pos INTEGER, sig TEXT, slot INTEGER, error TEXT,
    PRIMARY KEY (coin, pos));
CREATE TABLE IF NOT EXISTS wallets (id INTEGER PRIMARY KEY, addr BLOB UNIQUE);
CREATE TABLE IF NOT EXISTS trades (coin INTEGER, slot INTEGER, pos INTEGER, ix INTEGER, user INTEGER,
    is_buy INTEGER, sol INTEGER, tok INTEGER, ts INTEGER, vsol INTEGER, vtok INTEGER, payer INTEGER,
    PRIMARY KEY (coin, slot, pos, ix)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS pub_trades (coin INTEGER, slot INTEGER, user TEXT, is_buy INTEGER, sol INTEGER,
    tok INTEGER, ts INTEGER, vsol INTEGER, vtok INTEGER);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v);
"""
# trades: as v2, except pos = the transaction's index inside its slot (exact order), wallets stored as 32 bytes.
# pub_trades: the trades v2 read one by one from the public server, kept only for --check.


# ── key and requests ─────────────────────────────────────────────────────────
def _key():
    k = os.environ.get("HELIUS_API_KEY")
    if not k and os.path.exists(".env"):
        with open(".env", encoding="utf-8") as f:
            for line in f:                               # only this one line is looked at
                if line.strip().startswith("HELIUS_API_KEY="):
                    k = line.split("=", 1)[1].strip().strip('"').strip("'")
                    break
    if k and "api-key=" in k:                          # the whole RPC URL was pasted: keep only the key
        k = k.split("api-key=", 1)[1].split("&", 1)[0].strip()
    if not k:
        sys.exit("HELIUS_API_KEY is not in .env yet")
    return k


_KEY = None
_tl = threading.local()
PACE = Pacer(0.5, 0.1, 10.0)               # start at 2 calls/s, speeds up to 10/s while there are no 429s
stats = Counter()


def redact(s):
    s = str(s)
    return s.replace(_KEY, "***") if _KEY else s


class RpcError(Exception):
    pass


class Fatal(Exception):
    pass


def rpc(params):
    global _KEY
    if _KEY is None:
        _KEY = _key()
    if not hasattr(_tl, "s"):
        _tl.s = requests.Session()
    url = "https://mainnet.helius-rpc.com/?api-key=" + _KEY
    last = "rate limit"
    for attempt in range(8):
        PACE.wait()
        stats["calls"] += 1
        try:
            r = _tl.s.post(url, json={"jsonrpc": "2.0", "id": 1, "method": METHOD, "params": params}, timeout=180)
        except requests.RequestException as e:                  # the message would hold the URL: type only
            stats["net"] += 1
            last = f"network error {type(e).__name__}"
            time.sleep(5 * (attempt + 1))
            continue
        if r.status_code == 429:
            stats["429"] += 1
            PACE.hit()
            time.sleep(3 * (attempt + 1))
            continue
        if r.status_code in (401, 402, 403):
            raise Fatal(f"HTTP {r.status_code}: {redact(r.text[:300])}")
        if r.status_code != 200:
            last = f"HTTP {r.status_code}: {redact(r.text[:200])}"
            time.sleep(5 * (attempt + 1))
            continue
        j = r.json()
        if "error" in j:
            err = j["error"] or {}
            if err.get("code") in (429, -32429):
                stats["429"] += 1
                PACE.hit()
                time.sleep(3 * (attempt + 1))
                continue
            msg = redact(str(err)[:300])
            if err.get("code") in (-32601, -32403, -32401) or "plan" in msg.lower() or "upgrade" in msg.lower():
                raise Fatal(msg)
            raise RpcError(msg)
        PACE.ok()
        return j.get("result")
    raise RpcError(f"gave up after retries ({last})")


def credits(n):
    return max(10, -(-n // 100) * 10)


def fetch_page(curve, ts, token):
    """Worker: one page (<= 1 000 transactions, oldest first) of the coin's window, decoded. No database work."""
    opt = {"transactionDetails": "full", "sortOrder": "asc", "limit": 1000, "encoding": "json",
           "maxSupportedTransactionVersion": 1,
           "filters": {"blockTime": {"gte": ts - BEFORE, "lte": ts + WINDOW}, "status": "succeeded"}}
    if token:
        opt["paginationToken"] = token
    res = rpc([curve, opt]) or {}
    data = res.get("data") if isinstance(res, dict) else res
    data = data or []
    stats["credits"] += credits(len(data))
    out = []
    for tx in data:
        slot, pos, bt = tx.get("slot"), tx.get("transactionIndex"), tx.get("blockTime")
        if slot is None or pos is None or bt is None or (tx.get("meta") or {}).get("err") is not None:
            raise RpcError(f"unexpected transaction: slot {slot} index {pos} time {bt} err "
                           f"{(tx.get('meta') or {}).get('err')}")
        if not ts - BEFORE <= bt <= ts + WINDOW:
            raise RpcError(f"transaction outside the window: {bt - ts:+d} s")
        payer = (((tx.get("transaction") or {}).get("message") or {}).get("accountKeys") or [None])[0]
        out.append((slot, pos, bt, payer, trade_events(tx)))
    return out, (res.get("paginationToken") if isinstance(res, dict) else None)


# ── database ─────────────────────────────────────────────────────────────────
def db(path=DST):
    c = sqlite3.connect(path, timeout=60)
    c.execute("PRAGMA journal_mode=WAL")
    c.executescript(SCHEMA)
    c.commit()
    return c


def free_mb(path=DST):
    import shutil
    return shutil.disk_usage(os.path.dirname(os.path.abspath(path))).free / 2 ** 20


def log(msg):
    line = f"{datetime.now(LOCAL):%d/%m %H:%M:%S} {redact(msg)}"
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def seed():
    """Coins (same ids, order and windows) and v2's public-server counts and trades, from the v2 database."""
    c = db()
    assert c.execute("SELECT COUNT(*) FROM coins").fetchone()[0] == 0, "already seeded"
    o = sqlite3.connect(f"file:{V2}?mode=ro", uri=True)
    assert o.execute("SELECT COUNT(*) FROM coins WHERE status='todo' AND sig_status!='done'").fetchone()[0] == 0
    rows = o.execute("SELECT id, mint, curve, ts, ord, n_ok, CASE WHEN status='nocurve' THEN 'nocurve' "
                     "WHEN sig_status='done' THEN 'todo' ELSE 'v2failed' END FROM coins").fetchall()
    c.executemany("INSERT INTO coins (id, mint, curve, ts, ord, n_pub, status) VALUES (?,?,?,?,?,?,?)", rows)
    pub = o.execute("SELECT t.coin, t.slot, w.addr, t.is_buy, t.sol, t.tok, t.ts, t.vsol, t.vtok FROM trades t "
                    "JOIN wallets w ON w.id=t.user JOIN coins k ON k.id=t.coin WHERE k.status='done'").fetchall()
    c.executemany("INSERT INTO pub_trades VALUES (?,?,?,?,?,?,?,?,?)", pub)
    c.commit()
    print(f"seeded {len(rows)} coins ({sum(r[6] == 'todo' for r in rows)} to read, "
          f"{sum(r[5] or 0 for r in rows)} public transactions), {len(pub)} v2 trades for the check")


_wid = {}


def wallet(c, addr):
    i = _wid.get(addr)
    if i is None:
        i = _wid[addr] = c.execute("INSERT INTO wallets (addr) VALUES (?)", (b58d(addr),)).lastrowid
    return i


def store_page(c, cid, mint, page):
    rows = []
    for slot, pos, bt, payer, evs in page:
        for i, e in enumerate(e for e in evs if e["mint"] == mint):
            p = None if payer in (None, e["user"]) else wallet(c, payer)
            rows.append((cid, slot, pos, i, wallet(c, e["user"]), e["is_buy"], e["sol"], e["tok"], e["ts"],
                         e["vsol"], e["vtok"], p))
    c.executemany("INSERT OR IGNORE INTO trades VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    return len(rows)


def finish_coin(c, cid, mint):
    n_tx, n_pub = c.execute("SELECT n_tx, n_pub FROM coins WHERE id=?", (cid,)).fetchone()
    if n_tx < (n_pub or 0):
        c.execute("INSERT OR REPLACE INTO failed VALUES (?,?,?,?,?)",
                  (cid, -1, None, None, f"Helius {n_tx} transactions < public server {n_pub}"))
        log(f"coin {mint[:8]}: Helius {n_tx} < public {n_pub} -> counted as unreadable")
    elif n_tx > (n_pub or 0):
        log(f"coin {mint[:8]}: Helius {n_tx} > public {n_pub} (kept)")
    c.execute("UPDATE coins SET status='done', token=NULL WHERE id=?", (cid,))


# ── true curve addresses ─────────────────────────────────────────────────────
# 03/12/2026: 39 coins had the shared account BwWK17cb… stored as their "curve" (3.7M of v2's 4.37M listed
# transactions were trades of other coins through it), and 42 coins had no address. A coin's bonding curve is the
# program-derived address of ["bonding-curve", mint] under the pump program; it matched the stored one for 2 530.
_P = 2 ** 255 - 19
_D = (-121665 * pow(121666, _P - 2, _P)) % _P
_I = pow(2, (_P - 1) // 4, _P)


def _on_curve(b):
    y = int.from_bytes(b, "little")
    sign, y = y >> 255, y & ((1 << 255) - 1)
    if y >= _P:
        return False
    x2 = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P) % _P
    if x2 == 0:
        return sign == 0
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P:
        x = x * _I % _P
        if (x * x - x2) % _P:
            return False
    return True


def curve_pda(mint):
    import hashlib
    from pf_wallet_reader import PUMP
    for bump in range(255, -1, -1):
        h = hashlib.sha256(b"bonding-curve" + b58d(mint) + bytes([bump]) + b58d(PUMP)
                           + b"ProgramDerivedAddress").digest()
        if not _on_curve(h):
            return b58e(h)


def fixcurves():
    """Coins whose stored curve is not their bonding-curve address (or have none): set the true address, forget
    what was read through the wrong one, and count their window's successful transactions on the PUBLIC server
    again (v2's method), so the Helius count can still be checked against it."""
    from pf_wallet_reader import jump_sig, window_sigs
    c = db()
    o = sqlite3.connect(f"file:{V2}?mode=ro", uri=True)            # v2's signatures, used only as jump points
    rows = c.execute("SELECT id, mint, curve, ts FROM coins ORDER BY ord").fetchall()
    fix = [(cid, mint, cv, ts, curve_pda(mint)) for cid, mint, cv, ts in rows]
    fix = [f for f in fix if f[2] != f[4]]
    print(f"{len(rows)} coins, {len(fix)} to fix")
    for cid, mint, cv, ts, p in fix:
        got = window_sigs(p, ts, jump_sig(o, ts))
        n_ok = sum(s.get("err") is None for s in got)
        c.execute("DELETE FROM trades WHERE coin=?", (cid,))
        c.execute("DELETE FROM failed WHERE coin=?", (cid,))
        c.execute("UPDATE coins SET curve=?, n_pub=?, n_tx=0, token=NULL, status='todo', tries=0, error=? "
                  "WHERE id=?", (p, n_ok, f"curve fixed 03/12 (was {(cv or 'none')[:8]})", cid))
        c.commit()
        print(f"  {mint[:8]} was {(cv or 'none')[:8]} -> {p[:8]}: public {n_ok} ok of {len(got)}", flush=True)


# ── run ──────────────────────────────────────────────────────────────────────
def run():
    c = db()
    assert c.execute("SELECT COUNT(*) FROM coins").fetchone()[0], "run --seed first"
    _wid.update({b58e(a): i for i, a in c.execute("SELECT id, addr FROM wallets")})
    stats["credits"] = int((c.execute("SELECT v FROM meta WHERE k='credits'").fetchone() or [0])[0])
    log(f"reader v3 started, credits used so far {stats['credits']}, disk free {free_mb():.0f} MB")
    queue = c.execute("SELECT id, mint, curve, ts, token, tries FROM coins WHERE status='todo' "
                      "ORDER BY (tries>0), ord").fetchall()
    pool = ThreadPoolExecutor(COINS_IN_FLIGHT)
    live = {}                                                   # future -> (cid, mint, curve, ts, tries)
    t0, n_tx, n_ev, last = time.time(), 0, 0, 0
    try:
        while queue or live:
            while queue and len(live) < COINS_IN_FLIGHT:
                cid, mint, curve, ts, token, tries = queue.pop(0)
                live[pool.submit(fetch_page, curve, ts, token)] = (cid, mint, curve, ts, tries)
            done, _ = wait(list(live), return_when=FIRST_COMPLETED)
            for f in done:
                cid, mint, curve, ts, tries = live.pop(f)
                try:
                    page, token = f.result()
                except Fatal:
                    raise
                except Exception as e:
                    msg = redact(e if isinstance(e, RpcError) else repr(e))[:300]
                    c.execute("UPDATE coins SET tries=tries+1, error=?, status=CASE WHEN tries+1>=? THEN 'failed' "
                              "ELSE status END WHERE id=?", (msg, MAX_TRIES, cid))
                    c.commit()
                    log(f"coin {mint[:8]} error ({tries + 1}/{MAX_TRIES}): {msg}")
                    if tries + 1 < MAX_TRIES:
                        tok = c.execute("SELECT token FROM coins WHERE id=?", (cid,)).fetchone()[0]
                        queue.append((cid, mint, curve, ts, tok, tries + 1))
                    continue
                n_ev += store_page(c, cid, mint, page)
                n_tx += len(page)
                c.execute("UPDATE coins SET n_tx=n_tx+?, token=? WHERE id=?", (len(page), token, cid))
                if token and page:
                    live[pool.submit(fetch_page, curve, ts, token)] = (cid, mint, curve, ts, tries)
                else:
                    finish_coin(c, cid, mint)
                c.execute("INSERT OR REPLACE INTO meta VALUES ('credits', ?)", (stats["credits"],))
                c.commit()
            if n_tx - last >= 20000 or (not queue and not live):
                last = n_tx
                log(f"{n_tx} transactions this run ({n_tx / (time.time() - t0):.0f}/s), {n_ev} trades, "
                    f"calls {stats['calls']}, 429s {stats['429']}, credits {stats['credits']}, "
                    f"disk free {free_mb():.0f} MB")
            if stats["credits"] >= CREDIT_CAP:
                log(f"credit cap {CREDIT_CAP} reached - stopping")
                break
            while free_mb() < MIN_FREE_MB:
                log(f"disk free {free_mb():.0f} MB < {MIN_FREE_MB} MB - paused, checking again in 5 min")
                time.sleep(300)
    except Fatal as e:
        log(f"STOPPED: {redact(e)}")
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    log("reader v3 run ended")
    status(c)


def status(c=None):
    c = c or db()
    st = dict(c.execute("SELECT status, COUNT(*) FROM coins GROUP BY status").fetchall())
    n_pub, n_tx = c.execute("SELECT SUM(n_pub), SUM(n_tx) FROM coins WHERE status!='nocurve'").fetchone()
    nt = c.execute("SELECT COUNT(*) FROM trades").fetchone()[0]
    nw = c.execute("SELECT COUNT(*) FROM wallets").fetchone()[0]
    nf = c.execute("SELECT COUNT(*) FROM failed").fetchone()[0]
    cr = (c.execute("SELECT v FROM meta WHERE k='credits'").fetchone() or [0])[0]
    print(f"coins {st} | transactions read {n_tx or 0} of ~{n_pub or 0} | trades {nt}, wallets {nw} | "
          f"coins short of the public count {nf} | credits used {cr} | disk free {free_mb():.0f} MB")


# ── check ────────────────────────────────────────────────────────────────────
def read_coin(curve, ts, max_pages=None):
    page_all, token, pages = [], None, 0
    while True:
        page, token = fetch_page(curve, ts, token)
        page_all += page
        pages += 1
        if not token or not page or (max_pages and pages >= max_pages):
            return page_all, token


def check():
    c = db()
    coins = c.execute("SELECT k.id, k.mint, k.curve, k.ts, k.n_pub FROM coins k WHERE k.status='todo' AND "
                      "EXISTS (SELECT 1 FROM pub_trades p WHERE p.coin=k.id) ORDER BY k.ord").fetchall()
    good = bad = 0
    for cid, mint, curve, ts, n_pub in random.Random(3).sample(coins, min(6, len(coins))):
        page, _ = read_coin(curve, ts)
        mine = Counter((slot, e["user"], e["is_buy"], e["sol"], e["tok"], e["ts"], e["vsol"], e["vtok"])
                       for slot, pos, bt, payer, evs in page for e in evs if e["mint"] == mint)
        pub = Counter(tuple(r) for r in c.execute("SELECT slot, user, is_buy, sol, tok, ts, vsol, vtok FROM "
                                                  "pub_trades WHERE coin=?", (cid,)))
        order = [(slot, pos) for slot, pos, *_ in page]
        same = mine == pub and len(page) == n_pub and order == sorted(order)
        good += same; bad += not same
        print(f"coin {mint[:8]}: transactions Helius {len(page)} / public {n_pub}, trades Helius "
              f"{sum(mine.values())} / public {sum(pub.values())}, oldest-first {order == sorted(order)} -> "
              f"{'SAME' if same else 'DIFFERENT'}")
    big = c.execute("SELECT mint, curve, ts, n_pub FROM coins WHERE status='todo' ORDER BY n_pub DESC LIMIT 1"
                    ).fetchone()
    t = time.time()
    page, token = read_coin(big[1], big[2], max_pages=2)
    print(f"busiest coin {big[0][:8]} ({big[3]} public transactions): 2 pages = {len(page)} transactions in "
          f"{time.time() - t:.1f} s, more pages {bool(token)}, first/last time {page[0][2] - big[2]:+d}/"
          f"{page[-1][2] - big[2]:+d} s, trades {sum(len(p[4]) for p in page)}")
    print(f"calls {stats['calls']}, 429s {stats['429']}, credits {stats['credits']}")
    print(f"CHECK: {good} coins identical to the public server, {bad} different")


if __name__ == "__main__":
    if "--seed" in sys.argv:
        seed()
    elif "--check" in sys.argv:
        check()
    elif "--run" in sys.argv:
        run()
    elif "--status" in sys.argv:
        status()
    elif "--fixcurves" in sys.argv:
        fixcurves()
    else:
        print(__doc__)
