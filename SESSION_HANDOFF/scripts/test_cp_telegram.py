"""VP co-pilot Telegram notifications (features/vp_copilot/telegram.py + runner.py, 02/11).
Fake Telegram server (requests.post replaced), TEMP database, temp .env: nothing is sent,
the real cp_state.json, .env and backend database are not touched.
1. token read from .env each call, never shown in an error.  2. linking a phone.
3. pending alerts sent once, retried after a failure, never after expiry or an answer.
4. results sent once the alert ended AND was answered or missed; no old ones.
5. old cp_alerts table gets the new columns."""
import os
import sqlite3
import sys
import tempfile
import time

import requests

BK = r"C:\Users\MSI\Desktop\loumi\crypt\crypto_oracle-backend"
sys.path.insert(0, BK)
os.chdir(BK)
from core.config import runtime

TMP = tempfile.mkdtemp()
runtime.db_path = os.path.join(TMP, "cp_tg_test.db")
import features.vp_copilot.runner as R
import features.vp_copilot.telegram as TG

fails = 0


def check(label, cond, extra=""):
    global fails
    fails += 0 if cond else 1
    print(f"  {'ok  ' if cond else 'FAIL'}  {label}{('   -> ' + extra) if extra else ''}")


R._persist = lambda: None
R.cp_status = lambda: {"ok": True}
R.cp_state["telegram"] = {}
FAKE_TOKEN = "123456:FAKE-token-for-tests"
ENV = os.path.join(TMP, ".env")
TG._ENV_FILE = ENV
os.environ.pop(TG.TOKEN_KEY, None)


class Resp:
    def __init__(self, code, data):
        self.status_code, self._d = code, data

    def json(self):
        return self._d


calls = []
server = {"updates": [], "fail": None}


def fake_post(url, json=None, timeout=None):
    method = url.rsplit("/", 1)[1]
    calls.append((url, method, json))
    if server["fail"] == "network":
        raise requests.ConnectionError(f"HTTPSConnectionPool: Max retries exceeded with url: {url}")
    if server["fail"] == "401":
        return Resp(401, {"ok": False, "error_code": 401, "description": "Unauthorized"})
    if server["fail"] == "403":
        return Resp(403, {"ok": False, "error_code": 403, "description": "Forbidden: bot was blocked by the user"})
    if method == "getMe":
        return Resp(200, {"ok": True, "result": {"id": 1, "is_bot": True, "username": "test_cp_bot"}})
    if method == "getUpdates":
        off = (json or {}).get("offset")
        ups = [u for u in server["updates"] if off is None or u["update_id"] >= off]
        if off is not None:
            server["updates"] = ups
        return Resp(200, {"ok": True, "result": ups})
    return Resp(200, {"ok": True, "result": {"message_id": len(calls)}})


TG.requests.post = fake_post

print("1. TOKEN")
check("no .env, no variable -> not configured", not TG.configured())
open(ENV, "w").write("MT5_LOGIN=1\nOTHER=x\n")
check(".env without the key -> not configured", not TG.configured())
open(ENV, "w").write(f"MT5_LOGIN=1\n{TG.TOKEN_KEY}={FAKE_TOKEN}\n")
check("key added to .env -> configured at once (no restart)", TG.configured() and TG.token() == FAKE_TOKEN)
for mode in ("network", "401", "403"):
    server["fail"] = mode
    try:
        TG.call("getMe")
        check(f"{mode} error raised", False)
    except TG.TelegramError as e:
        check(f"{mode} error raised, token not in the message", FAKE_TOKEN not in str(e) and "FAKE" not in str(e), str(e))
server["fail"] = None

print("\n2. LINKING")
now = int(time.time())
open(ENV, "w").write("MT5_LOGIN=1\n")
try:
    R.tg_link()
    check("link without a token refused", False)
except R.SettingsError as e:
    check("link without a token refused", True, str(e))
open(ENV, "w").write(f"{TG.TOKEN_KEY}={FAKE_TOKEN}\n")
try:
    R.tg_link()
    check("link with no message to the bot refused", False)
except R.SettingsError as e:
    check("link with no message to the bot refused, names the bot", "@test_cp_bot" in str(e), str(e))
server["updates"] = [{"update_id": 10, "message": {"date": now - 3600, "chat": {"id": 555, "type": "private",
                                                                             "first_name": "Old"}}}]
try:
    R.tg_link()
    check("message older than 15 min refused", False)
except R.SettingsError as e:
    check("message older than 15 min refused", True)
server["updates"] += [
    {"update_id": 11, "message": {"date": now - 60, "chat": {"id": -100, "type": "group", "title": "G"}}},
    {"update_id": 12, "message": {"date": now - 30, "chat": {"id": 777, "type": "private", "first_name": "Sam"}}}]
calls.clear()
R.tg_link("http://100.0.0.1:8000/app/")
t = R.cp_state["telegram"]
check("linked to the latest private chat (not the group)", t["chat_id"] == 777 and t["name"] == "Sam"
      and t["bot"] == "test_cp_bot", str(t))
check("confirmation sent to that chat", any(m == "sendMessage" and j["chat_id"] == 777 for _, m, j in calls))
check("update queue cleared after linking", server["updates"] == [], str(server["updates"]))
server["updates"] = [{"update_id": 13, "message": {"date": now, "chat": {"id": 777, "type": "private"}}}]
R.tg_link("javascript:alert(1)")
check("bad app_url ignored, previous kept", R.cp_state["telegram"]["app_url"] == "http://100.0.0.1:8000/app/")
server["updates"] = [{"update_id": 14, "message": {"date": now, "chat": {"id": 888, "type": "private"}}}]
server["fail_send"] = True
old = dict(R.cp_state["telegram"])
real_send = TG.send
TG.send = lambda chat, text: (_ for _ in ()).throw(TG.TelegramError("Telegram error 403: blocked"))
try:
    R.tg_link()
    check("failed confirmation refused", False)
except R.SettingsError:
    check("failed confirmation -> link refused, previous link kept", R.cp_state["telegram"] == old)
TG.send = real_send

print("\n3. ALERTS SENT")
R._ensure_ready()
conn = R.get_db()
rows = (  # (decision, expires_ts, lot, risk_usd, min_lot_risk_usd)
    (None, now + 1500, 0.02, 1.0, 0.5),       # 1 pending, sized -> sent
    (None, now - 10, None, None, 1.38),       # 2 expired -> never sent
    ("skip", now + 1500, None, None, 1.38),   # 3 answered -> never sent
    (None, now + 1200, None, None, 1.38),     # 4 pending, min lot too big -> sent with the warning
)
for d, exp, lot, ru, mlr in rows:
    conn.execute("INSERT INTO cp_alerts (created_at, symbol, side, kind, bar_ts, expires_ts, fill, stop, target, "
                 "risk_dist, reward_r, balance_usd, risk_pct, lot, risk_usd, min_lot, min_lot_risk_usd, decision) "
                 "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 ("x", "BTC", "sell", "rejection", exp - R.ANSWER_S, exp, 77962.43, 78100.27, 77816.54, 137.84, 1.058,
                  100.0, 1.0, lot, ru, 0.01, mlr, d))
conn.commit()
conn.close()
server["fail"] = "network"
R._notify_pending(now)
check("network down -> nothing marked sent, error shown", R.cp_state["tg_error"] is not None
      and FAKE_TOKEN not in R.cp_state["tg_error"], R.cp_state["tg_error"])
server["fail"] = None
calls.clear()
R._notify_pending(now)
sent = [j for _, m, j in calls if m == "sendMessage"]
check("retry next minute -> alerts #1 and #4 sent, error cleared", len(sent) == 2 and R.cp_state["tg_error"] is None)
txt = sent[0]["text"] if sent else ""
check("message: side, entry, stop, target, lot, deadline, app link",
      all(x in txt for x in ("SELL at VAH", "77,962.43", "78,100.27", "77,816.54", "1.1R", "Lot 0.02 = $1.00 risk",
                             "min left", "Open the app")), txt)
check("min-lot warning in the second message", "Smallest lot 0.01 risks $1.38" in (sent[1]["text"] if len(sent) > 1 else ""))
calls.clear()
R._notify_pending(now + 60)
check("nothing sent twice", not any(m == "sendMessage" for _, m, _ in calls))
R.tg_unlink()
conn = R.get_db()
conn.execute("INSERT INTO cp_alerts (created_at, symbol, side, bar_ts, expires_ts, fill, stop, target, risk_dist) "
             "VALUES ('x','XAUUSD','buy',?,?,1,0,3,1)", (now, now + 1800))
conn.commit()
conn.close()
calls.clear()
R._notify_pending(now)
check("after unlink nothing is sent", not calls)

print("\n4. RESULTS SENT (after the answer or the miss, never before)")
R.cp_state["telegram"] = {"chat_id": 777, "name": "Sam", "bot": "test_cp_bot"}
conn = R.get_db()
conn.execute("DELETE FROM cp_alerts")
res_rows = (  # (id, decision, reasons, mech_r, mech_why, exit_ts)
    (21, "missed", None, 1.0584, "target", now - 3600),          # sent
    (22, None, None, -1.0, "stop", now - 600),                   # still waiting for the answer -> not yet
    (23, "take", None, 0.8, "target", now - 3 * 86400),          # exit 3 days ago -> never (no old flood)
    (24, "skip", '["trend against"]', None, None, None),         # still running -> not yet
    (25, "take", '["level not clean"]', -1.0, "stop", now - 60),  # sent
)
for i, d, rs, mr, mw, ex in res_rows:
    conn.execute("INSERT INTO cp_alerts (id, created_at, symbol, side, bar_ts, expires_ts, fill, stop, target, "
                 "risk_dist, decision, reasons, mech_r, mech_why, mech_exit_ts, notified_at) "
                 "VALUES (?,?,?,?,?,?,1,0,3,1,?,?,?,?,?,'x')",
                 (i, "x", "BTC" if i != 25 else "XAUUSD", "sell" if i != 25 else "buy", now - 4000, now - 2200,
                  d, rs, mr, mw, ex))
conn.commit()
conn.close()
calls.clear()
R._notify_results(now)
sent = [j["text"] for _, m, j in calls if m == "sendMessage"]
check("results of #21 (missed) and #25 (take) sent, nothing else", len(sent) == 2
      and "#21" in sent[0] and "#25" in sent[1], str([s.split("\n")[0] for s in sent]))
t21 = sent[0] if sent else ""
t25 = sent[1] if len(sent) > 1 else ""
check("missed message: target, +1.06R, MISSED, score line",
      all(x in t21 for x in ("BTC SELL at VAH", "Target hit", "+1.06R", "You answered: <b>MISSED</b>", "Score: 3/100", "SKIP -- (0)")),
      t21)
check("take message: stop, -1.00R, TAKE with reasons, TAKE average",
      all(x in t25 for x in ("GOLD BUY at VAL", "Stop hit", "-1.00R", "TAKE</b> (level not clean)", "TAKE -0.10R (2)")),
      t25)
calls.clear()
R._notify_results(now + 60)
check("nothing sent twice", not calls)
conn = R.get_db()
conn.execute("UPDATE cp_alerts SET decision='skip' WHERE id=22")
conn.commit()
conn.close()
R._notify_results(now + 120)
sent = [j["text"] for _, m, j in calls if m == "sendMessage"]
check("#22 sent once the user answered", len(sent) == 1 and "#22" in sent[0] and "SKIP" in sent[0])
server["fail"] = "network"
conn = R.get_db()
conn.execute("UPDATE cp_alerts SET mech_r=0.3, mech_why='time', mech_exit_ts=? WHERE id=24", (now,))
conn.commit()
conn.close()
calls.clear()
R._notify_results(now + 180)
check("network failure -> result not marked sent", R.cp_state["tg_error"] is not None)
server["fail"] = None
calls.clear()                                   # the failed attempt is in calls too
R._notify_results(now + 240)
sent = [j["text"] for _, m, j in calls if m == "sendMessage"]
check("network failure -> retried next minute (#24, 24 h exit)", len(sent) == 1 and "#24" in sent[0]
      and "Closed after 24 h" in sent[0] and "trend against" in sent[0])

print("\n5. OLD TABLE GETS THE COLUMNS")
runtime.db_path = os.path.join(TMP, "old.db")
c = sqlite3.connect(runtime.db_path)
c.execute("CREATE TABLE cp_alerts (id INTEGER PRIMARY KEY, created_at TEXT, symbol TEXT, side TEXT, bar_ts INTEGER, "
          "expires_ts INTEGER)")
c.execute("INSERT INTO cp_alerts VALUES (1,'x','BTC','sell',1,2)")
c.commit()
c.close()
R._ready = False
R._ensure_ready()
c = sqlite3.connect(runtime.db_path)
cols = [r[1] for r in c.execute("PRAGMA table_info(cp_alerts)")]
n = c.execute("SELECT COUNT(*) FROM cp_alerts").fetchone()[0]
c.close()
check("notified_at + result_sent_at added, existing row kept",
      "notified_at" in cols and "result_sent_at" in cols and n == 1)
R._ready = False
R._ensure_ready()
check("second start: no error", True)

print(f"\n{'ALL PASSED' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
