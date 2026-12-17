"""PUMP.FUN — SIGNAUX « HYPE » GRATUITS (2026-11-17)

L'utilisateur veut que le bot suive X (Twitter) et les gros comptes. L'accès X payant
(0,005 $ par post lu) est refusé pour l'instant, donc on enregistre ce qui est gratuit :

1. Liens sociaux de CHAQUE nouveau jeton : son fichier de métadonnées (IPFS, lu par la
   passerelle de pump.fun puis la passerelle publique Pinata) donne son lien X, Telegram
   et site. Le lien X dit si le jeton est fait à partir d'un POST précis
   (x.com/<compte>/status/<id>), d'un compte, d'une communauté… -> table pf_social.
   Beaucoup de jetons copiant le même post = ce post fait du bruit en ce moment.
2. DexScreener (API publique gratuite) : jetons pump.fun qui paient un « boost » ou un
   profil (promotion payante) -> table pf_dex.
3. Narratifs : mots qui reviennent dans les noms des nouveaux jetons (calcul sur
   pf_tokens, aucun appel réseau).
4. (18/11) Jetons gradués que le flux gratuit n'a PAS vus naître (~79 % : lancés par un
   programme « lanceur » dans des transactions version 1, que PumpPortal ne signale pas) :
   leur nom et l'adresse de leur fichier de métadonnées sont lus sur la blockchain via le
   RPC public Solana (getMultipleAccounts, lecture seule, 100 jetons par appel, extension
   « tokenMetadata » du jeton Token-2022) -> table pf_chain, puis lien X comme en 1.
   L'achat du créateur et le créateur restent inconnus pour ces jetons.

Tout est seulement ENREGISTRÉ, pour être testé à l'étape 2 (papier) — rien ne sert à
trader. Lecture seule : aucune clé, aucun ordre, aucun compte.
"""
import ipaddress
import json
import re
import time
from collections import Counter
from datetime import datetime, timezone
from urllib.parse import urlparse

import requests

from . import recorder as rec

UTC = timezone.utc
META_GATEWAYS = ("https://pump.mypinata.cloud/ipfs/", "https://gateway.pinata.cloud/ipfs/")
DEX_BASE = "https://api.dexscreener.com"
DEX_PATHS = (("/token-boosts/latest/v1", "boost"), ("/token-profiles/latest/v1", "profile"))
META_GAP = 1.0                 # s entre deux lectures de métadonnées (0,5 s -> « trop de requêtes »)
META_TIMEOUT = (5, 8)          # connexion, lecture
META_MAX_BYTES = 100_000
META_TRIES = 3
META_PAUSE_429 = 300
META_LOOKBACK = 7 * 86400      # jetons plus vieux : on ne rattrape plus
DEX_EVERY = 60                 # s entre deux lectures DexScreener (limite publique : 60/min)
SOCIAL_BUDGET_S = 20           # part de la minute laissée à ce module (les bougies gardent ≥ 25 s)
SOLANA_RPC = "https://api.mainnet-beta.solana.com"   # RPC public gratuit, lecture seule
RPC_METHOD = "getMultipleAccounts"                   # la SEULE méthode appelée
RPC_EVERY = 60                 # s entre deux appels
RPC_BATCH = 100                # jetons par appel (maximum de la méthode)
RPC_TIMEOUT = (5, 15)
RPC_MAX_BYTES = 2_000_000

_CID = re.compile(r"/ipfs/([A-Za-z0-9]{20,100}(?:/[A-Za-z0-9._-]+)*)")
_TWEET = re.compile(r"(?:^|//|\.)(?:x|twitter)\.com/([A-Za-z0-9_]{1,15})/status(?:es)?/(\d+)", re.I)
_COMMUNITY = re.compile(r"(?:x|twitter)\.com/i/communities/\d+", re.I)
_XHOST = re.compile(r"(?:^|//|\.)(?:x|twitter)\.com(?:/|$|\?)", re.I)
_ACCOUNT = re.compile(r"(?:^|//|\.)(?:x|twitter)\.com/@?([A-Za-z0-9_]{1,15})/?(?:[?#].*)?$", re.I)
_NOT_HANDLES = {"i", "home", "search", "intent", "share", "hashtag", "explore", "messages", "settings", "status"}
_WORD = re.compile(r"[a-z0-9]+")
_STOP = {"the", "and", "for", "you", "your", "this", "that", "with", "not", "are", "but", "all", "just",
         "get", "its", "his", "her", "who", "what", "was", "one", "has", "have", "from", "out", "our",
         "can", "let", "why", "how", "when", "will", "now", "new", "official", "coin", "token", "sol",
         "solana", "pump", "fun", "meme", "memecoin", "ever", "than", "they", "them", "their", "she",
         "him", "she", "too", "very", "more", "most", "into", "over", "about"}

social_status = {"meta_calls": 0, "meta_day": None, "paused_hosts": {}, "dex_last": 0.0,
                 "dex_error": None, "last_error": None,
                 "rpc_last": 0.0, "rpc_paused": 0.0, "rpc_calls": 0, "rpc_day": None, "rpc_error": None}
_ready = False
_meta_last = 0.0


class _RateLimited(Exception):
    pass


def init_social() -> None:
    global _ready
    if _ready:
        return
    rec.init_db()
    c = rec._db()
    c.executescript("""
        CREATE TABLE IF NOT EXISTS pf_social (
            mint        TEXT PRIMARY KEY,
            status      TEXT NOT NULL,        -- done | retry | failed | nouri
            tries       INTEGER NOT NULL DEFAULT 0,
            next_ts     INTEGER,
            done_ts     INTEGER,
            source      TEXT,                 -- hôte qui a répondu
            twitter     TEXT, telegram TEXT, website TEXT,
            x_kind      TEXT,                 -- tweet | account | community | search | other | none
            x_handle    TEXT,                 -- compte X (minuscules) du post ou du compte lié
            x_post_id   TEXT,                 -- id du post X si le lien est un post
            error       TEXT
        );
        CREATE INDEX IF NOT EXISTS pf_social_retry ON pf_social(status, next_ts);
        CREATE TABLE IF NOT EXISTS pf_dex (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            mint         TEXT NOT NULL,
            kind         TEXT NOT NULL,       -- boost | profile
            seen_ts      INTEGER NOT NULL,
            amount       REAL,
            total_amount REAL NOT NULL DEFAULT 0,
            links        TEXT,                -- JSON
            description  TEXT,
            UNIQUE(mint, kind, total_amount)
        );
        CREATE INDEX IF NOT EXISTS pf_dex_mint ON pf_dex(mint);
        CREATE INDEX IF NOT EXISTS pf_dex_seen ON pf_dex(seen_ts);
        CREATE TABLE IF NOT EXISTS pf_chain (
            mint        TEXT PRIMARY KEY,     -- jeton gradué jamais vu naître dans le flux
            status      TEXT NOT NULL,        -- done | none (pas de métadonnées Token-2022) | retry | failed
            tries       INTEGER NOT NULL DEFAULT 0,
            next_ts     INTEGER,
            done_ts     INTEGER,
            name        TEXT, symbol TEXT, uri TEXT,
            error       TEXT
        );
        CREATE INDEX IF NOT EXISTS pf_chain_retry ON pf_chain(status, next_ts);
    """)
    c.commit()
    c.close()
    _ready = True


# ── liens X ──────────────────────────────────────────────────────────────────
def classify_x(url) -> tuple:
    """(genre, compte, id du post) d'un lien X : tweet | account | community | search | other | none."""
    u = str(url or "").strip()
    if not u:
        return "none", None, None
    m = _TWEET.search(u)
    if m:
        h = m.group(1).lower()
        return "tweet", (None if h in _NOT_HANDLES else h), m.group(2)
    if _COMMUNITY.search(u):
        return "community", None, None
    if not _XHOST.search(u):
        return "other", None, None
    if "/search" in u.lower() or "q=" in u:
        return "search", None, None
    m = _ACCOUNT.search(u)
    if m and m.group(1).lower() not in _NOT_HANDLES:
        return "account", m.group(1).lower(), None
    return "other", None, None


def _safe_url(u: str) -> bool:
    """https vers un nom d'hôte public seulement (pas localhost, pas d'adresse IP)."""
    try:
        p = urlparse(u)
    except ValueError:
        return False
    host = (p.hostname or "").lower()
    if p.scheme != "https" or not host or host == "localhost" or host.endswith((".local", ".localhost", ".internal")):
        return False
    try:
        ipaddress.ip_address(host)
        return False
    except ValueError:
        return "." in host


def meta_urls(uri) -> list:
    """Adresses à essayer pour lire les métadonnées d'un jeton."""
    u = str(uri or "").strip()
    m = _CID.search(u)
    if m:
        return [g + m.group(1) for g in META_GATEWAYS]
    return [u] if _safe_url(u) else []


def _get_json(url: str):
    """(dict, None) ou (None, erreur). Lève _RateLimited sur 429. Pas de redirection, taille bornée."""
    global _meta_last
    wait = _meta_last + META_GAP - time.time()
    if wait > 0:
        time.sleep(wait)
    _meta_last = time.time()
    day = datetime.now(UTC).strftime("%Y-%m-%d")
    if social_status["meta_day"] != day:
        social_status.update(meta_day=day, meta_calls=0)
    social_status["meta_calls"] += 1
    r = requests.get(url, timeout=META_TIMEOUT, allow_redirects=False, stream=True)
    try:
        if r.status_code == 429:
            raise _RateLimited()
        if r.status_code != 200:
            return None, f"http {r.status_code}"
        body = r.raw.read(META_MAX_BYTES + 1, decode_content=True)
    finally:
        r.close()
    if len(body) > META_MAX_BYTES:
        return None, "too big"
    try:
        d = json.loads(body)
    except ValueError:
        return None, "not json"
    return (d, None) if isinstance(d, dict) else (None, "not an object")


def _links(d: dict) -> tuple:
    ext = d.get("extensions") if isinstance(d.get("extensions"), dict) else {}
    pick = lambda k: str(d.get(k) or ext.get(k) or "").strip()[:300] or None
    return pick("twitter"), pick("telegram"), pick("website")


def fetch_meta(conn, mint: str, uri, tries: int = 0) -> str:
    """Lit et range les liens d'un jeton. Retourne le statut écrit."""
    now = int(time.time())
    urls = meta_urls(uri)
    if not urls:
        conn.execute("INSERT OR REPLACE INTO pf_social(mint, status, tries, done_ts, error) VALUES (?,?,?,?,?)",
                     (mint, "nouri", tries, now, "no usable metadata link"))
        conn.commit()
        return "nouri"
    errs, limited = [], False
    for u in urls:
        host = urlparse(u).hostname
        if social_status["paused_hosts"].get(host, 0) > time.time():
            limited = True
            continue
        try:
            d, err = _get_json(u)
        except _RateLimited:                         # ce serveur seulement est mis en pause
            social_status["paused_hosts"][host] = time.time() + META_PAUSE_429
            print(f"[PF] {host} rate limit - pausing it {META_PAUSE_429} s")
            limited = True
            continue
        except requests.RequestException as e:
            d, err = None, type(e).__name__
        if d is not None:
            tw, tg, web = _links(d)
            kind, handle, post = classify_x(tw)
            conn.execute("""INSERT OR REPLACE INTO pf_social(mint, status, tries, done_ts, source, twitter, telegram,
                            website, x_kind, x_handle, x_post_id) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                         (mint, "done", tries + 1, now, urlparse(u).hostname, tw, tg, web, kind, handle, post))
            conn.commit()
            return "done"
        errs.append(f"{host}: {err}")
    if limited:                                      # pas d'essai compté : on reprendra ce jeton plus tard
        raise _RateLimited()
    tries += 1
    st = "failed" if tries >= META_TRIES else "retry"
    conn.execute("INSERT OR REPLACE INTO pf_social(mint, status, tries, next_ts, error) VALUES (?,?,?,?,?)",
                 (mint, st, tries, now + 300 * tries, "; ".join(errs)[:200]))
    conn.commit()
    return st


def process_meta(budget_s: float) -> int:
    """Gradués/échantillon, puis nouveaux jetons (les plus récents), puis nouveaux essais.
    Retourne le nombre de jetons traités. S'arrête pour la minute dès qu'un serveur limite."""
    if all(social_status["paused_hosts"].get(urlparse(g).hostname, 0) > time.time() for g in META_GATEWAYS):
        return 0
    t_end = time.time() + budget_s
    now = int(time.time())
    conn = rec._db()
    n = 0
    try:
        # d'abord les jetons gradués ou de l'échantillon (ceux que l'étape 2 testera), puis tous les nouveaux
        rows = conn.execute(
            "SELECT t.mint, t.uri, 0 AS tries FROM pf_tokens t LEFT JOIN pf_social s ON s.mint=t.mint "
            "WHERE s.mint IS NULL AND t.ts>=? AND (t.sample=1 OR EXISTS(SELECT 1 FROM pf_migrations m "
            "WHERE m.mint=t.mint)) ORDER BY t.ts DESC LIMIT 20", (now - META_LOOKBACK,)).fetchall()
        # gradués que le flux n'a pas vus naître : adresse lue sur la blockchain (pf_chain)
        rows += conn.execute(
            "SELECT c.mint, c.uri, 0 AS tries FROM pf_chain c LEFT JOIN pf_social s ON s.mint=c.mint "
            "WHERE s.mint IS NULL AND c.status='done' AND c.done_ts>=? ORDER BY c.done_ts DESC LIMIT 20",
            (now - META_LOOKBACK,)).fetchall()
        rows += conn.execute(
            "SELECT t.mint, t.uri, 0 AS tries FROM pf_tokens t LEFT JOIN pf_social s ON s.mint=t.mint "
            "WHERE s.mint IS NULL AND t.ts>=? ORDER BY t.ts DESC LIMIT 40", (now - META_LOOKBACK,)).fetchall()
        rows += conn.execute(
            "SELECT s.mint, COALESCE(t.uri, c.uri) AS uri, s.tries FROM pf_social s "
            "LEFT JOIN pf_tokens t ON t.mint=s.mint LEFT JOIN pf_chain c ON c.mint=s.mint "
            "WHERE s.status='retry' AND s.next_ts<=? AND (t.mint IS NOT NULL OR c.mint IS NOT NULL) "
            "ORDER BY s.next_ts LIMIT 10", (now,)).fetchall()
        seen = set()
        for r in rows:
            if r["mint"] in seen:
                continue
            seen.add(r["mint"])
            if time.time() + META_GAP + 1 > t_end:
                break
            try:
                fetch_meta(conn, r["mint"], r["uri"], r["tries"])
                n += 1
            except _RateLimited:
                # ce jeton attend la fin de la pause ; les autres continuent tant qu'une passerelle répond
                # (avant le 18/11 : arrêt de toute la minute -> ~4 lectures/min pendant une pause)
                if all(social_status["paused_hosts"].get(urlparse(g).hostname, 0) > time.time()
                       for g in META_GATEWAYS):
                    break
    finally:
        conn.close()
    return n


# ── blockchain Solana (gradués nés hors du flux) ─────────────────────────────
def _rpc_accounts(mints: list) -> list:
    """Lecture seule : comptes des jetons (jsonParsed) sur le RPC public. Lève _RateLimited sur 429,
    ValueError sur réponse inattendue. Une valeur par jeton, None si le compte n'existe pas."""
    day = datetime.now(UTC).strftime("%Y-%m-%d")
    if social_status["rpc_day"] != day:
        social_status.update(rpc_day=day, rpc_calls=0)
    social_status["rpc_calls"] += 1
    payload = {"jsonrpc": "2.0", "id": 1, "method": RPC_METHOD,
               "params": [list(mints), {"encoding": "jsonParsed", "commitment": "confirmed"}]}
    r = requests.post(SOLANA_RPC, json=payload, timeout=RPC_TIMEOUT, allow_redirects=False, stream=True)
    try:
        if r.status_code == 429:
            raise _RateLimited()
        if r.status_code != 200:
            raise ValueError(f"http {r.status_code}")
        body = r.raw.read(RPC_MAX_BYTES + 1, decode_content=True)
    finally:
        r.close()
    if len(body) > RPC_MAX_BYTES:
        raise ValueError("reply too big")
    d = json.loads(body)
    if not isinstance(d, dict):
        raise ValueError("bad reply")
    if d.get("error"):
        err = d["error"] if isinstance(d["error"], dict) else {}
        if err.get("code") in (429, -32429):
            raise _RateLimited()
        raise ValueError(f"rpc error {str(d['error'])[:120]}")
    vals = (d.get("result") or {}).get("value") if isinstance(d.get("result"), dict) else None
    if not isinstance(vals, list) or len(vals) != len(mints):
        raise ValueError("bad reply")
    return vals


def _token_meta(v):
    """(nom, symbole, uri) depuis l'extension « tokenMetadata » d'un jeton Token-2022, sinon None."""
    if not isinstance(v, dict) or not isinstance(v.get("data"), dict):
        return None
    info = (v["data"].get("parsed") or {}).get("info") if isinstance(v["data"].get("parsed"), dict) else None
    for e in (info or {}).get("extensions") or []:
        if isinstance(e, dict) and e.get("extension") == "tokenMetadata" and isinstance(e.get("state"), dict):
            st = e["state"]
            cut = lambda k, n: str(st.get(k) or "").strip()[:n] or None
            return cut("name", 100), cut("symbol", 40), cut("uri", 500)
    return None


def chain_backfill(conn, now=None) -> int:
    """Une fois par minute au plus : lit sur la blockchain les gradués récents absents de pf_tokens.
    Retourne le nombre de jetons traités."""
    now = int(now or time.time())
    if now - social_status["rpc_last"] < RPC_EVERY - 5 or social_status["rpc_paused"] > now:
        return 0
    rows = conn.execute(
        "SELECT m.mint, COALESCE(c.tries, 0) AS tries FROM "
        "(SELECT mint, MAX(ts) AS ts FROM pf_migrations WHERE ts>=? GROUP BY mint) m "
        "LEFT JOIN pf_tokens t ON t.mint=m.mint LEFT JOIN pf_chain c ON c.mint=m.mint "
        "WHERE t.mint IS NULL AND (c.mint IS NULL OR (c.status='retry' AND c.next_ts<=?)) "
        "ORDER BY m.ts DESC LIMIT ?", (now - META_LOOKBACK, now, RPC_BATCH)).fetchall()
    if not rows:
        return 0
    social_status["rpc_last"] = now
    try:
        vals = _rpc_accounts([r["mint"] for r in rows])
    except _RateLimited:
        social_status.update(rpc_paused=now + META_PAUSE_429, rpc_error="rate limit")
        print(f"[PF] Solana RPC rate limit - pausing {META_PAUSE_429} s")
        return 0
    except (requests.RequestException, ValueError) as e:   # appel raté : aucun essai compté
        social_status["rpc_error"] = f"{type(e).__name__}: {e}"[:200]
        return 0
    for r, v in zip(rows, vals):
        meta = _token_meta(v)
        if meta:
            conn.execute("INSERT OR REPLACE INTO pf_chain(mint, status, tries, done_ts, name, symbol, uri) "
                         "VALUES (?,?,?,?,?,?,?)", (r["mint"], "done", r["tries"] + 1, now, *meta))
        elif v is None:                                    # compte pas encore visible : on réessaie
            tries = r["tries"] + 1
            conn.execute("INSERT OR REPLACE INTO pf_chain(mint, status, tries, next_ts, error) VALUES (?,?,?,?,?)",
                         (r["mint"], "failed" if tries >= META_TRIES else "retry", tries, now + 300 * tries,
                          "account not found"))
        else:
            conn.execute("INSERT OR REPLACE INTO pf_chain(mint, status, tries, done_ts, error) VALUES (?,?,?,?,?)",
                         (r["mint"], "none", r["tries"] + 1, now, "no Token-2022 metadata"))
    conn.commit()
    social_status["rpc_error"] = None
    return len(rows)


# ── DexScreener ──────────────────────────────────────────────────────────────
def poll_dex(conn, now=None) -> int:
    """Boosts et profils payés récents des jetons pump.fun. Retourne le nombre de lignes nouvelles."""
    now = int(now or time.time())
    if now - social_status["dex_last"] < DEX_EVERY - 5:
        return 0
    social_status["dex_last"] = now
    added = 0
    for path, kind in DEX_PATHS:
        r = requests.get(DEX_BASE + path, timeout=15)
        if r.status_code == 429:
            social_status["dex_error"] = "rate limit"
            break
        r.raise_for_status()
        items = r.json()
        if isinstance(items, dict):
            items = [items]
        for it in items if isinstance(items, list) else []:
            if not isinstance(it, dict) or it.get("chainId") != "solana":
                continue
            mint = str(it.get("tokenAddress") or "")
            if not mint.endswith("pump"):
                continue
            total = float(it.get("totalAmount") or 0) if kind == "boost" else 0.0
            amount = float(it.get("amount") or 0) if kind == "boost" else None
            cur = conn.execute(
                "INSERT OR IGNORE INTO pf_dex(mint, kind, seen_ts, amount, total_amount, links, description) "
                "VALUES (?,?,?,?,?,?,?)",
                (mint, kind, now, amount, total, json.dumps(it.get("links") or [])[:2000],
                 str(it.get("description") or "")[:300] or None))
            added += cur.rowcount
        social_status["dex_error"] = None
    conn.commit()
    return added


def social_job(budget_s: float = SOCIAL_BUDGET_S) -> None:
    init_social()
    t_end = time.time() + budget_s
    conn = rec._db()
    try:
        poll_dex(conn)
    except Exception as e:
        social_status["dex_error"] = f"{type(e).__name__}: {e}"[:200]
    try:
        chain_backfill(conn)
    except Exception as e:
        social_status["rpc_error"] = f"{type(e).__name__}: {e}"[:200]
    finally:
        conn.close()
    try:
        process_meta(max(1.0, t_end - time.time()))
        social_status["last_error"] = None
    except Exception as e:
        social_status["last_error"] = f"{type(e).__name__}: {e}"[:200]
        print(f"[PF] social error: {e}")


# ── lecture pour le statut ───────────────────────────────────────────────────
def _words(name, symbol) -> set:
    out = set()
    for s in (name, symbol):
        for w in _WORD.findall(str(s or "").lower()):
            if len(w) >= 3 and w not in _STOP and not w.isdigit():
                out.add(w)
    return out


def narratives(conn, now: int, hours_listened: float, top: int = 6, min_count: int = 8) -> list:
    """Mots les plus fréquents dans les noms des jetons de la dernière heure, comparés aux 24 h."""
    hour, day = Counter(), Counter()
    for r in conn.execute("SELECT name, symbol, ts FROM pf_tokens WHERE ts>=?", (now - 86400,)):
        ws = _words(r["name"], r["symbol"])
        day.update(ws)
        if r["ts"] >= now - 3600:
            hour.update(ws)
    grads = Counter()
    for r in conn.execute("SELECT DISTINCT m.mint, COALESCE(t.name, c.name) AS name, "
                          "COALESCE(t.symbol, c.symbol) AS symbol FROM pf_migrations m "
                          "LEFT JOIN pf_tokens t ON t.mint=m.mint LEFT JOIN pf_chain c ON c.mint=m.mint "
                          "WHERE m.ts>=?", (now - 86400,)):
        grads.update(_words(r["name"], r["symbol"]))
    hrs = max(1.0, min(24.0, hours_listened or 1.0))
    out = []
    for w, n in hour.most_common():
        if n < min_count or len(out) >= top:
            break
        out.append({"word": w, "tokens_1h": n, "tokens_24h": day[w],
                    "x_normal": round(n / max(day[w] / hrs, 0.5), 1), "graduated_24h": grads[w]})
    return out


def hype_status(conn, now: int, hours_listened: float) -> dict:
    init_social()
    q = lambda sql, *a: conn.execute(sql, a).fetchone()[0]
    day = now - 86400

    def kinds(sql, *a):
        d = {k: 0 for k in ("tweet", "account", "community", "search", "other", "none")}
        pending = unknown = 0
        for r in conn.execute(sql, a):
            chain = r["chain"] if "chain" in r.keys() else None
            if r["status"] == "done":
                d[r["x_kind"] or "none"] = d.get(r["x_kind"] or "none", 0) + 1
            elif r["status"] is None and chain in ("none", "failed"):
                unknown += 1                         # né hors du flux et illisible sur la blockchain
            elif r["status"] in (None, "retry"):
                pending += 1
        return {"read": sum(d.values()), "pending": pending, "unknown": unknown, **d}

    # tous les gradués : nés dans le flux (pf_tokens) ou lus sur la blockchain (pf_chain)
    graduated = kinds("SELECT s.status, s.x_kind, c.status AS chain FROM "
                      "(SELECT DISTINCT mint FROM pf_migrations WHERE ts>=?) m "
                      "LEFT JOIN pf_social s ON s.mint=m.mint LEFT JOIN pf_chain c ON c.mint=m.mint", day)
    all_new = kinds("SELECT s.status, s.x_kind FROM pf_tokens t LEFT JOIN pf_social s ON s.mint=t.mint "
                    "WHERE t.ts>=?", day)
    born = conn.execute(
        "SELECT COUNT(*) AS n, SUM(t.mint IS NOT NULL) AS seen, SUM(c.status='done') AS chain FROM "
        "(SELECT DISTINCT mint FROM pf_migrations WHERE ts>=?) m "
        "LEFT JOIN pf_tokens t ON t.mint=m.mint LEFT JOIN pf_chain c ON c.mint=m.mint", (day,)).fetchone()
    # jetons des posts : nés dans le flux (heure de naissance) + gradués lus sur la blockchain
    # (heure de graduation, à quelques minutes de leur naissance)
    coins = ("(SELECT mint, ts FROM pf_tokens WHERE ts>=:t UNION ALL "
             "SELECT c.mint, (SELECT MIN(m.ts) FROM pf_migrations m WHERE m.mint=c.mint) AS ts FROM pf_chain c "
             "WHERE c.status='done' AND (SELECT MIN(m.ts) FROM pf_migrations m WHERE m.mint=c.mint)>=:t) k")
    hot_posts = [dict(r) for r in conn.execute(
        "SELECT s.x_handle AS handle, s.x_post_id AS post_id, COUNT(*) AS tokens, MIN(k.ts) AS first_ts, "
        "SUM(EXISTS(SELECT 1 FROM pf_migrations m WHERE m.mint=s.mint)) AS graduated "
        f"FROM {coins} JOIN pf_social s ON s.mint=k.mint "
        "WHERE s.x_kind='tweet' GROUP BY s.x_handle, s.x_post_id HAVING COUNT(*)>=2 "
        "ORDER BY tokens DESC, first_ts DESC LIMIT 6", {"t": now - 6 * 3600})]
    top_accounts = [dict(r) for r in conn.execute(
        "SELECT s.x_handle AS handle, COUNT(*) AS tokens, COUNT(DISTINCT s.x_post_id) AS posts, "
        "SUM(EXISTS(SELECT 1 FROM pf_migrations m WHERE m.mint=s.mint)) AS graduated "
        f"FROM {coins} JOIN pf_social s ON s.mint=k.mint "
        "WHERE s.x_kind='tweet' AND s.x_handle IS NOT NULL GROUP BY s.x_handle "
        "HAVING COUNT(*)>=3 ORDER BY tokens DESC LIMIT 6", {"t": day})]
    boosted = q("SELECT COUNT(DISTINCT mint) FROM pf_dex WHERE kind='boost' AND seen_ts>=?", day)
    boosted_grad = q("SELECT COUNT(DISTINCT d.mint) FROM pf_dex d WHERE d.kind='boost' AND d.seen_ts>=? "
                     "AND EXISTS(SELECT 1 FROM pf_migrations m WHERE m.mint=d.mint)", day)
    profiles = q("SELECT COUNT(DISTINCT mint) FROM pf_dex WHERE kind='profile' AND seen_ts>=?", day)
    latest = [dict(r) for r in conn.execute(
        "SELECT d.mint, d.seen_ts, d.amount, d.total_amount, COALESCE(t.symbol, c.symbol) AS symbol, "
        "COALESCE(t.name, c.name) AS name, "
        "EXISTS(SELECT 1 FROM pf_migrations m WHERE m.mint=d.mint) AS graduated "
        "FROM pf_dex d LEFT JOIN pf_tokens t ON t.mint=d.mint LEFT JOIN pf_chain c ON c.mint=d.mint "
        "WHERE d.kind='boost' "
        "ORDER BY d.seen_ts DESC, d.id DESC LIMIT 5")]
    return {
        "narratives_1h": narratives(conn, now, hours_listened),
        "x_link_graduated_24h": graduated,
        "x_link_all_new_24h": all_new,
        "graduated_birth_24h": {"graduated": born["n"] or 0, "born_in_feed": born["seen"] or 0,
                                "read_from_solana": born["chain"] or 0},
        "solana_calls_today": social_status["rpc_calls"],
        "hot_posts_6h": hot_posts,
        "top_accounts_24h": top_accounts,
        "dexscreener_24h": {"boosted": boosted, "boosted_graduated": boosted_grad, "profiles": profiles,
                            "latest_boosts": latest},
        "metadata_calls_today": social_status["meta_calls"],
        "metadata_paused": sorted(h for h, t in social_status["paused_hosts"].items() if t > time.time()),
        "errors": [e for e in (social_status["dex_error"] and f"DexScreener: {social_status['dex_error']}",
                               social_status["last_error"] and f"links: {social_status['last_error']}",
                               social_status["rpc_error"] and f"Solana: {social_status['rpc_error']}") if e],
    }
