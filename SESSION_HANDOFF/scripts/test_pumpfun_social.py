"""Tests des signaux « hype » gratuits pump.fun (features/pumpfun/social.py) — base
temporaire, réseau simulé. Option --live : vraies lectures (3 fichiers de métadonnées de
jetons récents + DexScreener), toujours dans une base temporaire.
Lancer : PYTHONIOENCODING=utf-8 venv/Scripts/python.exe SESSION_HANDOFF/scripts/test_pumpfun_social.py [--live]
"""
import json
import os
import sqlite3
import sys
import tempfile
import time

BK = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, BK)
os.chdir(BK)
import features.pumpfun.recorder as R
import features.pumpfun.social as S

REAL_DB = R.DB_PATH
TMP = tempfile.mkdtemp(prefix="pf_social_test_")
R.DATA_DIR = TMP
R.DB_PATH = os.path.join(TMP, "pf.db")
R._STATE_FILE = os.path.join(TMP, "pf_state.json")
R._ready = False
S._ready = False
S.META_GAP = 0.0
S.init_social()
FAILS = []


def check(name, cond, info=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  [{info}]" if info and not cond else ""))
    if not cond:
        FAILS.append(name)


def add_token(c, mint, ts, name="Test", symbol="TST", uri="https://ipfs.io/ipfs/bafkreiaaaaaaaaaaaaaaaaaaaaaaaa"):
    c.execute("INSERT OR IGNORE INTO pf_tokens(mint, ts, name, symbol, uri) VALUES (?,?,?,?,?)",
              (mint, ts, name, symbol, uri))


# ── 1. liens X ───────────────────────────────────────────────────────────────
print("\n== 1. X links")
cases = {
    "https://x.com/elonmusk/status/2122576221846253837": ("tweet", "elonmusk", "2122576221846253837"),
    "https://twitter.com/Blknoiz06/status/123?s=46": ("tweet", "blknoiz06", "123"),
    "x.com/i/status/555": ("tweet", None, "555"),
    "https://x.com/i/communities/1987654321": ("community", None, None),
    "https://x.com/OneFingerLab": ("account", "onefingerlab", None),
    "https://x.com/@pempusmeme/": ("account", "pempusmeme", None),
    "https://x.com/search?q=%24GTA6": ("search", None, None),
    "https://t.me/somegroup": ("other", None, None),
    "https://notx.com/abc": ("other", None, None),
    "": ("none", None, None),
    None: ("none", None, None),
}
for u, want in cases.items():
    check(f"classify {u!r}", S.classify_x(u) == want, str(S.classify_x(u)))

# ── 2. adresses sûres ────────────────────────────────────────────────────────
print("\n== 2. safe metadata links")
cid = "bafkreibltmi2xk2qzn766rukj73wxev56isibvpfk5x7xtzouqaz3zxfhy"
check("IPFS link -> pump.fun gateway then public Pinata",
      S.meta_urls(f"https://ipfs.io/ipfs/{cid}") == [f"https://pump.mypinata.cloud/ipfs/{cid}",
                                                    f"https://gateway.pinata.cloud/ipfs/{cid}"])
check("IPFS link on any host keeps its path",
      S.meta_urls(f"https://whatever.example/ipfs/{cid}/meta.json")[0].endswith(f"{cid}/meta.json"))
check("plain https host allowed", S.meta_urls("https://meta.uxento.io/abc.json") == ["https://meta.uxento.io/abc.json"])
for bad in ("http://meta.example.com/a.json", "https://localhost/x", "https://127.0.0.1:8000/trading/vp/stop",
            "https://10.0.0.5/a", "https://[::1]/a", "https://printer.local/a", "file:///c:/x", "javascript:alert(1)",
            "https://intranet/a", ""):
    check(f"rejected {bad!r}", S.meta_urls(bad) == [])

# ── 3. lecture des métadonnées (simulée) ─────────────────────────────────────
print("\n== 3. metadata queue")
now = int(time.time())
c = R._db()
add_token(c, "TWEETpump", now - 50)
add_token(c, "ACCTpump", now - 40)
add_token(c, "EXTpump", now - 30)
add_token(c, "DOWNpump", now - 20)
add_token(c, "NOURIpump", now - 10, uri="")
add_token(c, "OLDpump", now - 30 * 86400)
c.commit()
calls = []
ANSWERS = {}


def fake_get(url):
    calls.append(url)
    return ANSWERS.get(url, (None, "http 403"))


real_get_json = S._get_json
S._get_json = fake_get
base = "https://pump.mypinata.cloud/ipfs/bafkreiaaaaaaaaaaaaaaaaaaaaaaaa"
pub = "https://gateway.pinata.cloud/ipfs/bafkreiaaaaaaaaaaaaaaaaaaaaaaaa"
# chaque jeton a la même adresse dans ce test : on répond selon l'ordre des appels
seq = iter([
    (None, "http 403"),                                                              # DOWNpump: pump gw
    (None, "http 403"),                                                              # DOWNpump: public
    ({"extensions": {"twitter": "https://x.com/extlab"}, "telegram": "https://t.me/ext"}, None),  # EXTpump
    ({"twitter": "https://x.com/OneFingerLab", "website": "https://a.xyz"}, None),  # ACCTpump
    (None, "http 403"),                                                              # TWEETpump: pump gw
    ({"twitter": "https://x.com/elonmusk/status/99"}, None),                         # TWEETpump: public
])
S._get_json = lambda url: (calls.append(url), next(seq))[1]
n = S.process_meta(budget_s=30)
rows = {r["mint"]: dict(r) for r in c.execute("SELECT * FROM pf_social")}
check("newest first, old tokens (> 7 days) skipped", "OLDpump" not in rows and n == 5, f"n={n} {list(rows)}")
check("no link -> 'nouri' without any call", rows["NOURIpump"]["status"] == "nouri" and len(calls) == 6,
      f"{len(calls)} calls")
check("both gateways fail -> retry later", rows["DOWNpump"]["status"] == "retry" and rows["DOWNpump"]["tries"] == 1
      and rows["DOWNpump"]["next_ts"] >= now + 300 and "pump.mypinata.cloud" in rows["DOWNpump"]["error"])
check("links under 'extensions' are read", rows["EXTpump"]["x_kind"] == "account"
      and rows["EXTpump"]["x_handle"] == "extlab" and rows["EXTpump"]["telegram"] == "https://t.me/ext")
check("account link stored", rows["ACCTpump"]["x_handle"] == "onefingerlab" and rows["ACCTpump"]["website"] == "https://a.xyz"
      and rows["ACCTpump"]["source"] == "pump.mypinata.cloud")
check("fallback to the public gateway, tweet stored", rows["TWEETpump"]["x_kind"] == "tweet"
      and rows["TWEETpump"]["x_handle"] == "elonmusk" and rows["TWEETpump"]["x_post_id"] == "99"
      and rows["TWEETpump"]["source"] == "gateway.pinata.cloud")
calls.clear()
check("nothing is read twice", S.process_meta(budget_s=30) == 0 and not calls)
c.execute("UPDATE pf_social SET next_ts=? WHERE mint='DOWNpump'", (now - 1,))
c.commit()
S._get_json = fake_get
for t in range(2):
    S.process_meta(budget_s=30)
    c.execute("UPDATE pf_social SET next_ts=? WHERE mint='DOWNpump'", (now - 1,))
    c.commit()
r = c.execute("SELECT status, tries FROM pf_social WHERE mint='DOWNpump'").fetchone()
check("gives up after META_TRIES", r["status"] == "failed" and r["tries"] == S.META_TRIES, str(dict(r)))


add_token(c, "GRADpump", now - 4000, uri="https://ipfs.io/ipfs/bafkreigradgradgradgradgradgrad")
add_token(c, "NEWERpump", now - 2, uri="https://ipfs.io/ipfs/bafkreinewernewernewernewernewe")
c.execute("INSERT INTO pf_migrations(mint, ts) VALUES ('GRADpump', ?)", (now - 100,))
c.commit()
calls.clear()
S._get_json = lambda url: (calls.append(url), ({"twitter": ""}, None))[1]
S.process_meta(budget_s=30)
check("graduated token read before newer ones, each once",
      len(calls) == 2 and "grad" in calls[0] and "newer" in calls[1], str(calls))
c.execute("DELETE FROM pf_migrations")
c.commit()


def raise_429(url):
    raise S._RateLimited()


add_token(c, "LIMITpump", now - 5)
c.commit()
calls.clear()
S._get_json = lambda url: (calls.append(url), raise_429(url))
S.process_meta(budget_s=30)
paused = S.social_status["paused_hosts"]
check("429 on both gateways -> each paused, token not marked",
      paused.get("pump.mypinata.cloud", 0) > time.time() + 200 and paused.get("gateway.pinata.cloud", 0) > time.time() + 200
      and len(calls) == 2 and c.execute("SELECT COUNT(*) FROM pf_social WHERE mint='LIMITpump'").fetchone()[0] == 0,
      f"{paused} {calls}")
calls.clear()
S._get_json = fake_get
check("while both are paused, nothing is read", S.process_meta(budget_s=30) == 0 and not calls)
S.social_status["paused_hosts"].pop("gateway.pinata.cloud")
S._get_json = lambda url: (calls.append(url), ({"twitter": "https://x.com/lim"}, None))[1]
S.process_meta(budget_s=30)
r = c.execute("SELECT status, source, x_handle FROM pf_social WHERE mint='LIMITpump'").fetchone()
check("one gateway paused -> the other one is used", r and r["status"] == "done" and r["source"] == "gateway.pinata.cloud"
      and len(calls) == 1 and "gateway.pinata.cloud" in calls[0], f"{r and dict(r)} {calls}")
check("status lists the paused gateway", R.pf_status()["hype"]["metadata_paused"] == ["pump.mypinata.cloud"])
S.social_status["paused_hosts"].clear()
# public Pinata en pause : un jeton qui en a besoin attend, les suivants sont lus dans la même minute
S.social_status["paused_hosts"]["gateway.pinata.cloud"] = time.time() + 300
add_token(c, "BLOCKEDpump", now - 3, uri="https://ipfs.io/ipfs/bafkreiblockedblockedblockedblock")
add_token(c, "OKpump", now - 4, uri="https://ipfs.io/ipfs/bafkreiokokokokokokokokokokokokok")
c.commit()
calls.clear()
S._get_json = lambda url: (calls.append(url), (None, "http 403") if "blocked" in url
                           else ({"twitter": "https://x.com/ok"}, None))[1]
S.process_meta(budget_s=30)
st = {r["mint"]: r["status"] for r in c.execute("SELECT mint, status FROM pf_social WHERE mint IN ('BLOCKEDpump','OKpump')")}
check("one coin waiting for a paused gateway does not stop the others",
      st.get("OKpump") == "done" and "BLOCKEDpump" not in st and "blocked" in calls[0], f"{st} {calls}")
S.social_status["paused_hosts"].clear()
S._get_json = lambda url: (calls.append(url), ({"twitter": None}, None))[1]
S.process_meta(budget_s=30)                                   # pause finie : il est lu
check("...and it is read once the pause ends",
      c.execute("SELECT status FROM pf_social WHERE mint='BLOCKEDpump'").fetchone()[0] == "done")

# taille bornée / pas de redirection (vrai _get_json, requests simulé)


class FakeRaw:
    def __init__(self, body):
        self.body = body

    def read(self, n, decode_content=True):
        return self.body[:n]


class FakeResp:
    def __init__(self, code, body=b""):
        self.status_code, self.raw = code, FakeRaw(body)

    def close(self):
        pass


seen_kw = {}


def fake_requests_get(url, **kw):
    seen_kw.update(kw)
    return RESP


S._get_json = real_get_json
real_requests_get = S.requests.get
S.requests.get = fake_requests_get
RESP = FakeResp(200, b'{"twitter": "https://x.com/a"}')
check("real reader: JSON object", S._get_json("https://h.example/a") == ({"twitter": "https://x.com/a"}, None))
check("real reader: no redirects, timeout set", seen_kw.get("allow_redirects") is False and seen_kw.get("timeout"))
RESP = FakeResp(200, b"{" + b" " * (S.META_MAX_BYTES + 10) + b"}")
check("real reader: too big refused", S._get_json("https://h.example/a") == (None, "too big"))
RESP = FakeResp(302)
check("real reader: redirect not followed", S._get_json("https://h.example/a") == (None, "http 302"))
RESP = FakeResp(200, b"[1,2]")
check("real reader: non-object refused", S._get_json("https://h.example/a")[0] is None)
RESP = FakeResp(429)
try:
    S._get_json("https://h.example/a")
    check("real reader: 429 raises", False)
except S._RateLimited:
    check("real reader: 429 raises", True)

# ── 4. DexScreener (simulé) ──────────────────────────────────────────────────


class JsonResp:
    def __init__(self, data, code=200):
        self.data, self.status_code = data, code

    def json(self):
        return self.data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


print("\n== 4. DexScreener")
DEX = {
    "/token-boosts/latest/v1": [
        {"chainId": "solana", "tokenAddress": "BOOSTpump", "amount": 10, "totalAmount": 10, "links": [{"type": "twitter", "url": "https://x.com/b"}]},
        {"chainId": "solana", "tokenAddress": "NotPumpToken", "amount": 10, "totalAmount": 10},
        {"chainId": "base", "tokenAddress": "0xabcpump", "amount": 10, "totalAmount": 10},
    ],
    "/token-profiles/latest/v1": [{"chainId": "solana", "tokenAddress": "TWEETpump", "description": "x" * 900}],
}
S.requests.get = lambda url, **kw: JsonResp(DEX[url.replace(S.DEX_BASE, "")])
S.social_status["dex_last"] = 0.0
check("only Solana pump.fun tokens kept", S.poll_dex(c, now) == 2)
check("not polled again within a minute", S.poll_dex(c, now + 30) == 0)
check("same boost seen again -> no new row", S.poll_dex(c, now + 61) == 0)
DEX["/token-boosts/latest/v1"][0]["totalAmount"] = 30
check("boost topped up -> new row", S.poll_dex(c, now + 122) == 1)
d = c.execute("SELECT * FROM pf_dex WHERE kind='profile'").fetchone()
check("profile stored, description trimmed", d["mint"] == "TWEETpump" and len(d["description"]) == 300)
S.requests.get = lambda url, **kw: JsonResp({}, 429)
S.poll_dex(c, now + 300)
check("429 -> noted, no crash", S.social_status["dex_error"] == "rate limit")
S.requests.get = real_requests_get
c.close()

# ── 4b. blockchain Solana (simulé) : gradués nés hors du flux ────────────────
print("\n== 4b. Solana lookup for graduates the feed never saw born")
c = R._db()
add_token(c, "SEENGRADpump", now - 100, name="Seen", symbol="SEEN")       # vu naître : pas demandé
for mint, ts in (("SEENGRADpump", now - 90), ("CHAIN1pump", now - 200), ("CHAIN2pump", now - 210),
                 ("CHAIN3pump", now - 220), ("OLDGRADpump", now - 8 * 86400)):
    c.execute("INSERT INTO pf_migrations(mint, ts) VALUES (?,?)", (mint, ts))
c.commit()
T22 = {"extension": "tokenMetadata",
       "state": {"name": "GTA6 Chain", "symbol": "GTA6", "uri": "https://meta.example.org/chain1.json"}}
ACCOUNTS = {
    "CHAIN1pump": {"owner": "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb",
                   "data": {"program": "spl-token-2022", "parsed": {"info": {"extensions": [T22]}}}},
    "CHAIN2pump": None,                                                   # compte pas encore visible
    "CHAIN3pump": {"owner": "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",
                   "data": {"program": "spl-token", "parsed": {"info": {"decimals": 6}}}},
}
posts = []
REPLY = {}


def fake_post(url, json=None, **kw):
    posts.append((url, json, kw))
    if "resp" in REPLY:
        return REPLY["resp"]
    vals = [ACCOUNTS.get(m) for m in json["params"][0]]
    return FakeResp(200, __import__("json").dumps({"jsonrpc": "2.0", "id": 1,
                                                   "result": {"context": {}, "value": vals}}).encode())


real_requests_post = S.requests.post
S.requests.post = fake_post
S.social_status.update(rpc_last=0.0, rpc_paused=0.0)
n = S.chain_backfill(c, now)
url, payload, kw = posts[-1]
check("only unseen recent graduates asked, in one call",
      n == 3 and len(posts) == 1 and set(payload["params"][0]) == {"CHAIN1pump", "CHAIN2pump", "CHAIN3pump"},
      f"n={n} {payload}")
check("read-only method on the public Solana RPC",
      url == S.SOLANA_RPC and payload["method"] == "getMultipleAccounts"
      and payload["params"][1]["encoding"] == "jsonParsed")
check("no redirects, timeout set", kw.get("allow_redirects") is False and kw.get("timeout"))
rows = {r["mint"]: dict(r) for r in c.execute("SELECT * FROM pf_chain")}
check("Token-2022 metadata -> name, symbol and link stored",
      rows["CHAIN1pump"]["status"] == "done" and rows["CHAIN1pump"]["name"] == "GTA6 Chain"
      and rows["CHAIN1pump"]["uri"] == "https://meta.example.org/chain1.json", json.dumps(rows.get("CHAIN1pump")))
check("missing account -> retry later", rows["CHAIN2pump"]["status"] == "retry" and rows["CHAIN2pump"]["tries"] == 1
      and rows["CHAIN2pump"]["next_ts"] == now + 300)
check("no Token-2022 metadata -> 'none'", rows["CHAIN3pump"]["status"] == "none")
check("not asked again within a minute", S.chain_backfill(c, now + 30) == 0 and len(posts) == 1)
check("nothing due -> no call", S.chain_backfill(c, now + 61) == 0 and len(posts) == 1)
n = S.chain_backfill(c, now + 400)
check("retry asks only the missing one", n == 1 and posts[-1][1]["params"][0] == ["CHAIN2pump"]
      and c.execute("SELECT tries FROM pf_chain WHERE mint='CHAIN2pump'").fetchone()[0] == 2)
c.execute("UPDATE pf_chain SET next_ts=? WHERE mint='CHAIN2pump'", (now,))
c.commit()
REPLY["resp"] = FakeResp(429)
S.social_status["rpc_last"] = 0.0
check("429 -> paused, no try counted", S.chain_backfill(c, now + 500) == 0
      and S.social_status["rpc_error"] == "rate limit" and S.social_status["rpc_paused"] > now + 500
      and c.execute("SELECT tries FROM pf_chain WHERE mint='CHAIN2pump'").fetchone()[0] == 2)
k = len(posts)
check("while paused, no call", S.chain_backfill(c, now + 600) == 0 and len(posts) == k)
S.social_status.update(rpc_last=0.0, rpc_paused=0.0)
REPLY["resp"] = FakeResp(200, b'{"jsonrpc":"2.0","id":1,"error":{"code":-32005,"message":"busy"}}')
check("RPC error -> noted, no try counted", S.chain_backfill(c, now + 700) == 0
      and "rpc error" in (S.social_status["rpc_error"] or "")
      and c.execute("SELECT tries FROM pf_chain WHERE mint='CHAIN2pump'").fetchone()[0] == 2)
S.social_status.update(rpc_last=0.0)
REPLY["resp"] = FakeResp(200, b"{" + b" " * (S.RPC_MAX_BYTES + 10) + b"}")
check("too big reply refused", S.chain_backfill(c, now + 800) == 0
      and "too big" in (S.social_status["rpc_error"] or ""))
S.social_status.update(rpc_last=0.0)
REPLY["resp"] = FakeResp(200, b'{"jsonrpc":"2.0","id":1,"result":{"value":[]}}')
check("wrong number of accounts refused", S.chain_backfill(c, now + 900) == 0
      and "bad reply" in (S.social_status["rpc_error"] or ""))
REPLY.clear()
S.requests.post = real_requests_post
S.social_status.update(rpc_error=None, rpc_paused=0.0)
# le lien X de ces gradués est ensuite lu comme pour les autres jetons
chain_calls = []


def fake_get_chain(u):
    chain_calls.append(u)
    if "chain1" in u:
        return {"twitter": "https://x.com/elonmusk/status/777"}, None
    return {"twitter": None}, None


S._get_json = fake_get_chain
S.process_meta(budget_s=30)
r = c.execute("SELECT * FROM pf_social WHERE mint='CHAIN1pump'").fetchone()
check("graduate read on the chain -> its X link is read too",
      "https://meta.example.org/chain1.json" in chain_calls and r and r["x_kind"] == "tweet"
      and r["x_handle"] == "elonmusk", f"{chain_calls} {dict(r) if r else None}")
S._get_json = real_get_json
for t in ("pf_tokens", "pf_migrations", "pf_social"):                    # le témoin « vu naître » sort du jeu
    c.execute(f"DELETE FROM {t} WHERE mint='SEENGRADpump'")
c.commit()
c.close()

# ── 5. statut ────────────────────────────────────────────────────────────────
print("\n== 5. status")
c = R._db()
for i in range(30):                                 # vague « gta6 » dans la dernière heure
    add_token(c, f"GTA{i}pump", now - 600 - i, name=f"GTA6 Coin {i}", symbol="GTA6")
for i in range(5):
    add_token(c, f"GTAOLD{i}pump", now - 20 * 3600, name="GTA 6", symbol="GTA6")
for i in range(12):                                 # 12 jetons copiant le même post X
    add_token(c, f"ELON{i}pump", now - 1000 - i, name="Spacex chan", symbol="SPX")
    c.execute("INSERT INTO pf_social(mint, status, x_kind, x_handle, x_post_id) VALUES (?,?,?,?,?)",
              (f"ELON{i}pump", "done", "tweet", "elonmusk", "777"))
c.execute("INSERT INTO pf_migrations(mint, ts) VALUES ('ELON0pump', ?)", (now - 500,))
c.execute("INSERT INTO pf_migrations(mint, ts) VALUES ('GTA1pump', ?)", (now - 400,))
c.execute("INSERT INTO pf_migrations(mint, ts) VALUES ('BOOSTpump', ?)", (now - 300,))
c.execute("INSERT INTO pf_sessions (start_ts, end_ts) VALUES (?,?)", (now - 86400, now))
c.commit()
c.close()
s = R.pf_status()
h = s["hype"]
nar = {x["word"]: x for x in h["narratives_1h"]}
check("narrative 'gta6' found with counts (graduates named from the chain too)",
      "gta6" in nar and nar["gta6"]["tokens_1h"] == 30
      and nar["gta6"]["tokens_24h"] == 35 and nar["gta6"]["graduated_24h"] == 2, json.dumps(h["narratives_1h"]))
check("narrative ratio vs normal hour", nar.get("gta6", {}).get("x_normal") == round(30 / (35 / 24), 1))
check("stop words and numbers ignored", "coin" not in nar and not any(w.isdigit() for w in nar))
check("hot post: 12 feed coins + 1 chain graduate on the same X post, 2 graduated",
      h["hot_posts_6h"] and h["hot_posts_6h"][0]["handle"] == "elonmusk" and h["hot_posts_6h"][0]["tokens"] == 13
      and h["hot_posts_6h"][0]["graduated"] == 2, json.dumps(h["hot_posts_6h"]))
check("top accounts (14 coins from 2 posts)", h["top_accounts_24h"][0]["handle"] == "elonmusk"
      and h["top_accounts_24h"][0]["tokens"] == 14 and h["top_accounts_24h"][0]["posts"] == 2,
      json.dumps(h["top_accounts_24h"]))
g = h["x_link_graduated_24h"]
check("ALL graduated coins split by X link (+ pending, + unknown)",
      g["tweet"] == 2 and g["pending"] == 3 and g["unknown"] == 1, json.dumps(g))
b = h["graduated_birth_24h"]
check("graduates born outside the feed counted", b["graduated"] - b["born_in_feed"] == 4
      and b["read_from_solana"] == 1, json.dumps(b))
rg = {x["mint"]: x for x in s["recent_graduations"]}
check("latest graduations: chain name shown, born outside the feed flagged",
      rg.get("CHAIN1pump", {}).get("name") == "GTA6 Chain" and rg["CHAIN1pump"]["born_in_feed"] == 0
      and rg.get("ELON0pump", {}).get("born_in_feed") == 1, json.dumps(s["recent_graduations"])[:400])
a = h["x_link_all_new_24h"]
check("all new coins split by X link", a["tweet"] == 13 and a["account"] == 4 and a["pending"] > 30, json.dumps(a))
check("DexScreener counts", h["dexscreener_24h"]["boosted"] == 1 and h["dexscreener_24h"]["boosted_graduated"] == 1
      and h["dexscreener_24h"]["profiles"] == 1, json.dumps(h["dexscreener_24h"]))
check("latest boosts listed", h["dexscreener_24h"]["latest_boosts"][0]["mint"] == "BOOSTpump")
check("status is JSON", bool(json.dumps(s)))

# ── 6. sécurité ──────────────────────────────────────────────────────────────
print("\n== 6. safety")
src = open(S.__file__, encoding="utf-8").read().lower()
for word in ("private", "keypair", "secret", "sign_transaction", "sendtransaction", "trade-local", "api/trade",
             "metatrader", "order_send", "user-agent", "bearer", "api.x.com", "api.twitter.com",
             "simulatetransaction", "requestairdrop", "sendrawtransaction"):
    check(f"social module has no '{word}'", word not in src)
check("only one POST, to the public Solana RPC", src.count("requests.post(") == 1
      and "requests.post(solana_rpc," in src and S.SOLANA_RPC == "https://api.mainnet-beta.solana.com")
check("only one RPC method, read-only getMultipleAccounts",
      S.RPC_METHOD == "getMultipleAccounts" and src.count('"method"') == 1 and '"method": rpc_method' in src)
check("recorder calls the social job inside the minute budget",
      "social.social_job()" in open(R.__file__, encoding="utf-8").read())
check("real database untouched by the tests", os.path.abspath(R.DB_PATH) != os.path.abspath(REAL_DB))

# ── 7. réel (option) ─────────────────────────────────────────────────────────
if "--live" in sys.argv:
    print("\n== 7. live (temporary database)")
    real = sqlite3.connect(f"file:{REAL_DB}?mode=ro", uri=True)
    real.row_factory = sqlite3.Row
    toks = real.execute("SELECT mint, ts, name, symbol, uri FROM pf_tokens WHERE uri LIKE '%/ipfs/%' "
                        "ORDER BY ts DESC LIMIT 3").fetchall()
    real.close()
    c = R._db()
    for t in ("pf_tokens", "pf_social", "pf_chain", "pf_migrations"):   # rien des tests simulés
        c.execute(f"DELETE FROM {t}")
    S.social_status["paused_hosts"].clear()
    for t in toks:
        add_token(c, t["mint"], int(time.time()) - 60, t["name"], t["symbol"], t["uri"])
    c.commit()
    S.META_GAP = 0.8
    n = S.process_meta(budget_s=40)
    got = [dict(r) for r in c.execute("SELECT mint, status, source, x_kind, x_handle, error FROM pf_social")]
    print("   ", got)
    check("live: metadata read for recent tokens (>= 1; gateways shared with the running backend)",
          sum(r["status"] == "done" for r in got) >= 1, json.dumps(got))
    S.social_status["dex_last"] = 0.0
    added = S.poll_dex(c)
    print("    DexScreener rows:", added, "| error:", S.social_status["dex_error"])
    check("live: DexScreener readable", S.social_status["dex_error"] is None)
    # gradués récents jamais vus naître : nom + lien lus sur la blockchain, puis lien X
    real = sqlite3.connect(f"file:{REAL_DB}?mode=ro", uri=True)
    grads = [r[0] for r in real.execute(
        "SELECT DISTINCT m.mint FROM pf_migrations m LEFT JOIN pf_tokens t ON t.mint=m.mint "
        "WHERE t.mint IS NULL ORDER BY m.ts DESC LIMIT 5")]
    real.close()
    c.execute("DELETE FROM pf_migrations")
    c.execute("DELETE FROM pf_chain")
    for m in grads:
        c.execute("INSERT INTO pf_migrations(mint, ts) VALUES (?,?)", (m, int(time.time()) - 60))
    c.commit()
    S.social_status.update(rpc_last=0.0, rpc_paused=0.0, rpc_error=None)
    n = S.chain_backfill(c)
    ch = [dict(r) for r in c.execute("SELECT mint, status, name, uri FROM pf_chain")]
    print("    Solana:", n, "asked |", [(x["status"], x["name"], (x["uri"] or "")[:50]) for x in ch],
          "| error:", S.social_status["rpc_error"])
    check("live: Solana gives name + link for missed graduates",
          n == len(grads) and sum(x["status"] == "done" and bool(x["uri"]) for x in ch) >= len(grads) - 1,
          json.dumps(ch)[:300])
    # les passerelles sont partagées avec le backend en marche : une limite (429) peut tomber ici
    S.social_status["paused_hosts"].clear()
    S.process_meta(budget_s=30)
    got = [dict(r) for r in c.execute("SELECT s.mint, s.status, s.x_kind, s.x_handle, s.source FROM pf_social s "
                                      "JOIN pf_chain c ON c.mint=s.mint")]
    print("   ", got, "| paused:", list(S.social_status["paused_hosts"]))
    check("live: their X links read (>= 1; gateways shared with the running backend)",
          sum(r["status"] == "done" for r in got) >= 1, json.dumps(got)[:300])
    c.close()

print(f"\n{'ALL PASSED' if not FAILS else f'{len(FAILS)} FAILED: {FAILS}'}")
sys.exit(1 if FAILS else 0)
