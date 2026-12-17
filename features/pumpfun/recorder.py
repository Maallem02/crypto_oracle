"""PUMP.FUN — ÉTAPE 1 : L'ENREGISTREUR (2026-11-17)

Données gratuites seulement. Pas de portefeuille, pas de clé, AUCUN ordre.

1. Flux PumpPortal (une seule connexion websocket, gratuite) :
   - subscribeNewToken  -> table pf_tokens      (chaque nouveau jeton)
   - subscribeMigration -> table pf_migrations  (chaque « graduation » vers PumpSwap)
   Les périodes d'écoute sont notées dans pf_sessions (pour savoir ce qui manque :
   backend redémarré, PC éteint…).

2. Bougies d'une minute GeckoTerminal (API publique gratuite, ~9 appels/min au plus),
   file d'attente pf_fetch :
   - chaque jeton gradué : bougies de la COURBE jusqu'à la graduation (pool = bonding
     curve), lues 3 min après ; puis bougies du pool PUMPSWAP sur ses 1 000 premières
     minutes, lues ~17 h après ;
   - un échantillon fixe de 3 % des nouveaux jetons (tirage par hachage du mint) :
     bougies de la courbe sur leurs 2 premières heures — pour voir ce que touche un
     acheteur sur les jetons qui ne graduent PAS (la grande majorité).

3. Signaux « hype » gratuits (social.py, ajouté le 17/11) : lien X de chaque jeton,
   boosts payés DexScreener, mots des noms — appelés dans la même tâche d'une minute.

NB (18/11) : le flux gratuit ne signale pas la naissance des jetons créés par des programmes
« lanceurs » (~79 % des gradués) ; il signale bien leur graduation. Le taux de graduation
ne porte donc que sur les jetons vus naître ; social.py lit le nom et le lien X des autres
gradués sur la blockchain (RPC public Solana, lecture seule).

Base à part : data/pumpfun/pumpfun.db — la base de trading n'est pas touchée.
Ce module ne contient ni clé privée ni envoi de transaction.
"""
import asyncio
import hashlib
import json
import os
import sqlite3
import threading
import time
import zlib
from datetime import datetime, timezone

import aiohttp
import requests

UTC = timezone.utc
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(_HERE))

WS_URL = "wss://pumpportal.fun/api/data"
GT_BASE = "https://api.geckoterminal.com/api/v2/networks/solana"
GT_HEADERS = {"Accept": "application/json;version=20230302"}

DATA_DIR = os.path.join(_ROOT, "data", "pumpfun")
DB_PATH = os.path.join(DATA_DIR, "pumpfun.db")
_STATE_FILE = os.path.join(_HERE, "pf_state.json")

SAMPLE_PER_MILLE = 30          # 3 % des nouveaux jetons suivis même s'ils ne graduent pas
CURVE_DELAY = 180              # s après la graduation avant de lire la courbe (délai d'indexation)
SAMPLE_WINDOW = 2 * 3600       # fenêtre lue pour l'échantillon
AMM_WINDOW = 1000 * 60         # 1 000 premières minutes sur PumpSwap (= une page de bougies)
AMM_DELAY = AMM_WINDOW + 600
GT_MIN_GAP = 6.5               # s entre deux appels GeckoTerminal (≈ 9/min)
GT_PAUSE_429 = 90              # s de pause après un « trop de requêtes »
MAX_PAGES = 3                  # pages de 1 000 bougies au plus par lecture
MAX_TRIES = 6
JOB_BUDGET_S = 45              # le travail d'une minute s'arrête avant la suivante
RECONNECT_MIN, RECONNECT_MAX = 5, 300
RECEIVE_TIMEOUT = 180          # sans message pendant 3 min : on se reconnecte

_KNOWN = {"signature", "mint", "traderPublicKey", "txType", "initialBuy", "solAmount", "bondingCurveKey",
          "vTokensInBondingCurve", "vSolInBondingCurve", "marketCapSol", "name", "symbol", "uri", "pool",
          "is_mayhem_mode"}

pf_state = {"enabled": True}
status = {"connected": False, "since": None, "last_msg_ts": None, "reconnects": 0, "last_error": None,
          "msgs": 0, "gt_calls": 0, "gt_day": None, "gt_paused_until": 0.0, "last_job": None}
_thread = None
_stop = threading.Event()
_lock = threading.Lock()
_ready = False
_gt_last = 0.0


# ── état / base ──────────────────────────────────────────────────────────────
def _load_state() -> None:
    try:
        with open(_STATE_FILE, encoding="utf-8") as f:
            pf_state.update({k: v for k, v in json.load(f).items() if k in pf_state})
    except (OSError, ValueError):
        pass


def _persist() -> None:
    tmp = _STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(pf_state, f)
    os.replace(tmp, _STATE_FILE)


def _db():
    os.makedirs(DATA_DIR, exist_ok=True)
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    return c


def init_db() -> None:
    global _ready
    if _ready:
        return
    c = _db()
    c.execute("PRAGMA journal_mode=WAL")
    c.executescript("""
        CREATE TABLE IF NOT EXISTS pf_tokens (
            mint        TEXT PRIMARY KEY,
            ts          INTEGER NOT NULL,     -- réception du message (epoch s)
            signature   TEXT,
            creator     TEXT,
            name        TEXT, symbol TEXT, uri TEXT,
            pool        TEXT,                 -- "pump" (courbe pump.fun) ou autre lanceur
            curve_key   TEXT,                 -- adresse de la bonding curve (= pool GeckoTerminal)
            dev_tokens  REAL,                 -- achat initial du créateur (jetons)
            dev_sol     REAL,                 -- achat initial du créateur (SOL)
            v_sol REAL, v_tokens REAL, mcap_sol REAL,
            mayhem      INTEGER,
            sample      INTEGER NOT NULL DEFAULT 0,
            extra       TEXT                  -- champs inconnus du message (JSON)
        );
        CREATE INDEX IF NOT EXISTS pf_tokens_ts ON pf_tokens(ts);
        CREATE TABLE IF NOT EXISTS pf_migrations (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            mint        TEXT NOT NULL,
            ts          INTEGER NOT NULL,
            signature   TEXT,
            pool        TEXT,
            raw         TEXT
        );
        CREATE INDEX IF NOT EXISTS pf_migrations_mint ON pf_migrations(mint);
        CREATE INDEX IF NOT EXISTS pf_migrations_ts ON pf_migrations(ts);
        CREATE TABLE IF NOT EXISTS pf_sessions (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            start_ts    INTEGER NOT NULL,
            end_ts      INTEGER,              -- mis à jour chaque minute pendant l'écoute
            reason      TEXT
        );
        CREATE TABLE IF NOT EXISTS pf_fetch (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            mint        TEXT NOT NULL,
            kind        TEXT NOT NULL,        -- curve (gradué) | sample (échantillon) | amm (PumpSwap)
            pool        TEXT,                 -- adresse du pool si connue
            t0          INTEGER,              -- début de la fenêtre voulue
            t1          INTEGER NOT NULL,     -- fin de la fenêtre voulue
            due_ts      INTEGER NOT NULL,
            status      TEXT NOT NULL DEFAULT 'due',   -- due | done | failed
            tries       INTEGER NOT NULL DEFAULT 0,
            done_ts     INTEGER,
            n_bars      INTEGER,
            error       TEXT,
            data        BLOB,                 -- zlib(JSON [[t, o, h, l, c, vol_usd], ...]) du plus ancien au plus récent
            UNIQUE(mint, kind)
        );
        CREATE INDEX IF NOT EXISTS pf_fetch_due ON pf_fetch(status, due_ts);
    """)
    c.commit()
    c.close()
    _ready = True


def in_sample(mint: str) -> bool:
    """Tirage fixe (reproductible) de SAMPLE_PER_MILLE ‰ des jetons."""
    return int(hashlib.sha1(mint.encode()).hexdigest()[:8], 16) % 1000 < SAMPLE_PER_MILLE


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


# ── messages du flux ─────────────────────────────────────────────────────────
def handle_message(conn, d: dict, now: int) -> str:
    """Enregistre un message PumpPortal. Retourne 'create' | 'migrate' | 'ignored'."""
    tx = d.get("txType")
    mint = d.get("mint")
    if tx == "create" and mint:
        sample = 1 if in_sample(mint) else 0
        extra = {k: v for k, v in d.items() if k not in _KNOWN}
        cur = conn.execute(
            "INSERT OR IGNORE INTO pf_tokens (mint, ts, signature, creator, name, symbol, uri, pool, curve_key, "
            "dev_tokens, dev_sol, v_sol, v_tokens, mcap_sol, mayhem, sample, extra) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (mint, now, d.get("signature"), d.get("traderPublicKey"), (d.get("name") or "")[:120],
             (d.get("symbol") or "")[:40], (d.get("uri") or "")[:300], d.get("pool"), d.get("bondingCurveKey"),
             _num(d.get("initialBuy")), _num(d.get("solAmount")), _num(d.get("vSolInBondingCurve")),
             _num(d.get("vTokensInBondingCurve")), _num(d.get("marketCapSol")),
             None if d.get("is_mayhem_mode") is None else int(bool(d.get("is_mayhem_mode"))), sample,
             json.dumps(extra) if extra else None))
        if sample and cur.rowcount:
            conn.execute("INSERT OR IGNORE INTO pf_fetch (mint, kind, pool, t0, t1, due_ts) VALUES (?,?,?,?,?,?)",
                         (mint, "sample", d.get("bondingCurveKey"), now - 60, now + SAMPLE_WINDOW,
                          now + SAMPLE_WINDOW + 120))
        conn.commit()
        return "create"
    if tx == "migrate" and mint:
        conn.execute("INSERT INTO pf_migrations (mint, ts, signature, pool, raw) VALUES (?,?,?,?,?)",
                     (mint, now, d.get("signature"), d.get("pool"), json.dumps(d)[:2000]))
        tok = conn.execute("SELECT ts, curve_key FROM pf_tokens WHERE mint=?", (mint,)).fetchone()
        conn.execute("INSERT OR IGNORE INTO pf_fetch (mint, kind, pool, t0, t1, due_ts) VALUES (?,?,?,?,?,?)",
                     (mint, "curve", tok["curve_key"] if tok else None, tok["ts"] - 60 if tok else None,
                      now + 120, now + CURVE_DELAY))
        conn.execute("INSERT OR IGNORE INTO pf_fetch (mint, kind, pool, t0, t1, due_ts) VALUES (?,?,?,?,?,?)",
                     (mint, "amm", None, now - 120, now + AMM_WINDOW, now + AMM_DELAY))
        conn.commit()
        return "migrate"
    return "ignored"


async def _listen() -> None:
    backoff = RECONNECT_MIN
    while not _stop.is_set():
        started = time.time()
        conn = _db()
        sid, reason = None, None
        try:
            timeout = aiohttp.ClientTimeout(total=None, sock_connect=20)
            async with aiohttp.ClientSession(timeout=timeout) as s:
                async with s.ws_connect(WS_URL, heartbeat=30, receive_timeout=RECEIVE_TIMEOUT) as ws:
                    await ws.send_json({"method": "subscribeNewToken"})
                    await ws.send_json({"method": "subscribeMigration"})
                    now = int(time.time())
                    sid = conn.execute("INSERT INTO pf_sessions (start_ts, end_ts) VALUES (?,?)",
                                       (now, now)).lastrowid
                    conn.commit()
                    status.update(connected=True, since=now, last_error=None)
                    print("[PF] connected to PumpPortal (new tokens + migrations)")
                    last_mark = now
                    async for msg in ws:
                        if _stop.is_set():
                            break
                        if msg.type != aiohttp.WSMsgType.TEXT:
                            if msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                                break
                            continue
                        now = int(time.time())
                        try:
                            d = json.loads(msg.data)
                        except ValueError:
                            continue
                        handle_message(conn, d, now)
                        status["msgs"] += 1
                        status["last_msg_ts"] = now
                        if now - last_mark >= 60:
                            conn.execute("UPDATE pf_sessions SET end_ts=? WHERE id=?", (now, sid))
                            conn.commit()
                            last_mark = now
            reason = "closed by server" if not _stop.is_set() else "stopped"
        except Exception as e:                       # réseau, délai, base…
            reason = f"{type(e).__name__}: {e}"[:200]
            status["last_error"] = f"stream: {reason}"
        finally:
            if sid is not None:
                conn.execute("UPDATE pf_sessions SET end_ts=?, reason=? WHERE id=?",
                             (int(time.time()), reason, sid))
                conn.commit()
            conn.close()
            status["connected"] = False
        if _stop.is_set():
            break
        if time.time() - started > 300:
            backoff = RECONNECT_MIN
        status["reconnects"] += 1
        print(f"[PF] stream ended ({status.get('last_error')}) - reconnect in {backoff}s")
        _stop.wait(backoff)
        backoff = min(backoff * 2, RECONNECT_MAX)


def _thread_main() -> None:
    try:
        asyncio.run(_listen())
    except Exception as e:
        status["last_error"] = f"stream thread: {e}"


def ensure_stream() -> None:
    """Une seule connexion : démarre le fil d'écoute s'il est arrêté, l'arrête si
    l'enregistreur est désactivé."""
    global _thread
    with _lock:
        alive = _thread is not None and _thread.is_alive()
        if pf_state["enabled"] and not alive:
            _stop.clear()
            _thread = threading.Thread(target=_thread_main, name="pumpfun-stream", daemon=True)
            _thread.start()
        elif not pf_state["enabled"] and alive:
            _stop.set()


# ── bougies GeckoTerminal ────────────────────────────────────────────────────
class _RateLimited(Exception):
    pass


def _gt_get(path: str, params=None):
    """GET GeckoTerminal, espacé de GT_MIN_GAP s. Lève _RateLimited sur 429."""
    global _gt_last
    wait = _gt_last + GT_MIN_GAP - time.time()
    if wait > 0:
        time.sleep(wait)
    _gt_last = time.time()
    day = datetime.now(UTC).strftime("%Y-%m-%d")
    if status["gt_day"] != day:
        status.update(gt_day=day, gt_calls=0)
    status["gt_calls"] += 1
    r = requests.get(GT_BASE + path, params=params, headers=GT_HEADERS, timeout=20)
    if r.status_code == 429:
        status["gt_paused_until"] = time.time() + GT_PAUSE_429
        raise _RateLimited()
    if r.status_code == 404:
        return None
    r.raise_for_status()
    return r.json()


def find_pools(mint: str) -> dict:
    """{'pump-fun': adresse de la courbe, 'pumpswap': adresse du pool} selon GeckoTerminal."""
    d = _gt_get(f"/tokens/{mint}/pools") or {}
    out = {}
    for p in d.get("data", []):
        dex = (((p.get("relationships") or {}).get("dex") or {}).get("data") or {}).get("id")
        addr = (p.get("attributes") or {}).get("address")
        if dex in ("pump-fun", "pumpswap") and addr and dex not in out:
            out[dex] = addr
    return out


def fetch_minutes(pool: str, t0, t1: int) -> list:
    """Bougies 1 min [t, o, h, l, c, vol_usd] du pool entre t0 et t1, du plus ancien au plus récent."""
    bars, before = {}, int(t1)
    for _ in range(MAX_PAGES):
        d = _gt_get(f"/pools/{pool}/ohlcv/minute",
                    {"aggregate": 1, "limit": 1000, "before_timestamp": before, "currency": "usd"})
        rows = (((d or {}).get("data") or {}).get("attributes") or {}).get("ohlcv_list") or []
        for r in rows:
            bars[int(r[0])] = [int(r[0])] + [float(x) for x in r[1:6]]
        if len(rows) < 1000:
            break
        oldest = min(int(r[0]) for r in rows)
        if t0 is not None and oldest <= t0:
            break
        before = oldest
    return [bars[t] for t in sorted(bars) if (t0 is None or t >= t0) and t < t1]


def _fetch_one(conn, row) -> None:
    kind, mint = row["kind"], row["mint"]
    pool = row["pool"]
    if not pool:
        pools = find_pools(mint)
        pool = pools.get("pumpswap" if kind == "amm" else "pump-fun")
        if not pool:
            raise LookupError(f"no {'PumpSwap' if kind == 'amm' else 'curve'} pool listed yet")
        conn.execute("UPDATE pf_fetch SET pool=? WHERE id=?", (pool, row["id"]))
    bars = fetch_minutes(pool, row["t0"], row["t1"])
    conn.execute("UPDATE pf_fetch SET status='done', done_ts=?, n_bars=?, error=NULL, data=? WHERE id=?",
                 (int(time.time()), len(bars), zlib.compress(json.dumps(bars).encode()), row["id"]))
    conn.commit()


def process_due(budget_s: float = JOB_BUDGET_S) -> int:
    """Lit les bougies dues, dans la limite de temps. Retourne le nombre de lectures faites."""
    if time.time() < status["gt_paused_until"]:
        return 0
    t_end = time.time() + budget_s
    conn = _db()
    done = 0
    try:
        rows = conn.execute("SELECT * FROM pf_fetch WHERE status='due' AND due_ts<=? ORDER BY due_ts LIMIT 30",
                            (int(time.time()),)).fetchall()
        for row in rows:
            if time.time() + GT_MIN_GAP * 2 > t_end:
                break
            try:
                _fetch_one(conn, row)
                done += 1
            except _RateLimited:
                print("[PF] GeckoTerminal rate limit - pausing")
                break
            except Exception as e:
                tries = row["tries"] + 1
                st = "failed" if tries >= MAX_TRIES else "due"
                conn.execute("UPDATE pf_fetch SET tries=?, status=?, due_ts=?, error=? WHERE id=?",
                             (tries, st, int(time.time()) + 600 * tries, f"{type(e).__name__}: {e}"[:200],
                              row["id"]))
                conn.commit()
    finally:
        conn.close()
    return done


def load_bars(mint: str, kind: str):
    """Bougies enregistrées (liste) ou None."""
    conn = _db()
    try:
        r = conn.execute("SELECT data FROM pf_fetch WHERE mint=? AND kind=? AND status='done'",
                         (mint, kind)).fetchone()
    finally:
        conn.close()
    return json.loads(zlib.decompress(r["data"])) if r and r["data"] else None


# ── tâche planifiée / commandes ──────────────────────────────────────────────
def pf_job() -> None:
    try:
        init_db()
        ensure_stream()
        if pf_state["enabled"]:
            t0 = time.time()
            from . import social                    # liens X, boosts DexScreener (gratuits)
            social.social_job()
            process_due(max(15.0, JOB_BUDGET_S - (time.time() - t0)))
        status["last_job"] = int(time.time())
    except Exception as e:
        status["last_error"] = f"job: {type(e).__name__}: {e}"[:200]
        print(f"[PF] job error: {e}")


def set_enabled(flag: bool) -> dict:
    pf_state["enabled"] = bool(flag)
    _persist()
    ensure_stream()
    return pf_status()


def _covered_s(conn, since: int, now: int) -> int:
    tot = 0
    for r in conn.execute("SELECT start_ts, end_ts FROM pf_sessions WHERE COALESCE(end_ts, start_ts) >= ?",
                          (since,)):
        a = max(int(r["start_ts"]), since)
        b = now if (status["connected"] and r["end_ts"] is not None and r["end_ts"] >= now - 120) \
            else int(r["end_ts"] or r["start_ts"])
        tot += max(0, b - a)
    return min(tot, now - since)


def pf_status() -> dict:
    init_db()
    now = int(time.time())
    day = now - 86400
    conn = _db()
    try:
        q = lambda sql, *a: conn.execute(sql, a).fetchone()[0]
        tokens_24h = q("SELECT COUNT(*) FROM pf_tokens WHERE ts>=?", day)
        mig_24h = q("SELECT COUNT(*) FROM pf_migrations WHERE ts>=?", day)
        first = q("SELECT MIN(ts) FROM pf_tokens")
        # taux de graduation : jetons vus naître il y a plus de 24 h, et ceux qui ont gradué depuis
        old = q("SELECT COUNT(*) FROM pf_tokens WHERE ts<?", day)
        old_grad = q("SELECT COUNT(DISTINCT t.mint) FROM pf_tokens t JOIN pf_migrations m ON m.mint=t.mint "
                     "WHERE t.ts<?", day)
        mins = [r[0] for r in conn.execute(
            "SELECT (m.ts - t.ts) / 60.0 FROM pf_migrations m JOIN pf_tokens t ON t.mint=m.mint "
            "WHERE m.ts>=? ORDER BY 1", (now - 7 * 86400,))]
        from . import social
        social.init_social()                          # crée pf_chain si besoin
        # nom : flux, sinon blockchain (gradués nés hors du flux, lus par social.chain_backfill)
        recent = [dict(r) for r in conn.execute(
            "SELECT m.mint, m.ts, COALESCE(t.name, c.name) AS name, COALESCE(t.symbol, c.symbol) AS symbol, "
            "t.ts AS created, t.mint IS NOT NULL AS born_in_feed FROM pf_migrations m "
            "LEFT JOIN pf_tokens t ON t.mint=m.mint LEFT JOIN pf_chain c ON c.mint=m.mint "
            "ORDER BY m.ts DESC LIMIT 8")]
        fetch = {r["status"]: r["n"] for r in conn.execute(
            "SELECT status, COUNT(*) n FROM pf_fetch GROUP BY status")}
        waiting = q("SELECT COUNT(*) FROM pf_fetch WHERE status='due' AND due_ts>?", now)
        covered = _covered_s(conn, day, now)
        hype = social.hype_status(conn, now, covered / 3600)
    finally:
        conn.close()
    for r in recent:
        r["minutes_to_graduate"] = round((r["ts"] - r["created"]) / 60, 1) if r.get("created") else None
    try:
        size_mb = round(sum(os.path.getsize(DB_PATH + s) for s in ("", "-wal") if os.path.exists(DB_PATH + s))
                        / 1e6, 1)
    except OSError:
        size_mb = None
    return {
        "bot": "pumpfun_recorder",
        "step": "1 - recorder (free data, no wallet, no orders)",
        "enabled": pf_state["enabled"],
        "connected": status["connected"],
        "connected_since": status["since"],
        "last_msg_age_s": None if status["last_msg_ts"] is None else now - status["last_msg_ts"],
        "reconnects": status["reconnects"],
        "last_error": status["last_error"],
        "recording_since": first,
        "last_24h": {"new_tokens": tokens_24h, "graduations": mig_24h,
                     "hours_listened": round(covered / 3600, 1)},
        "graduation_rate": {"tokens_older_than_24h": old, "graduated": old_grad,
                            "pct": round(100 * old_grad / old, 2) if old else None},
        "minutes_to_graduate_7d": {"n": len(mins),
                                   "median": round(mins[len(mins) // 2], 1) if mins else None},
        "recent_graduations": recent,
        "candles": {"done": fetch.get("done", 0), "failed": fetch.get("failed", 0),
                    "due_now": fetch.get("due", 0) - waiting, "waiting": waiting,
                    "gt_calls_today": status["gt_calls"],
                    "gt_paused": time.time() < status["gt_paused_until"]},
        "hype": hype,
        "db_mb": size_mb,
    }


_load_state()
