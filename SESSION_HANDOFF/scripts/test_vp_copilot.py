"""VP bot "copilot" setup (08/11): every co-pilot alert traded by the Volume Profile bot on the demo
account with the test exits (alert stop, target POC, 24 h close).
Fake MT5 everywhere, temp database, state files never written: nothing here can send a real order.
1. settings  2. take_copilot_alert  3. place_trade keep_tp  4. 24 h close, news close, exit kind
5. co-pilot -> VP hook in cp_scan."""
import json
import os
import sys
import tempfile
import time
from datetime import datetime, timezone
from types import SimpleNamespace as NS

BK = r"C:\Users\MSI\Desktop\loumi\crypt\crypto_oracle-backend"
sys.path.insert(0, BK)
os.chdir(BK)
from core.config import runtime

TMP = tempfile.mkdtemp()
runtime.db_path = os.path.join(TMP, "vp_cp_test.db")
import features.vp_copilot.runner as R
import features.volume_profile.runner as V
import features.trading.executor as E

R._persist = lambda: None
V._persist = lambda: None
UTC = timezone.utc
fails = 0


def check(label, cond, extra=""):
    global fails
    fails += 0 if cond else 1
    print(f"  {'ok  ' if cond else 'FAIL'}  {label}{('   -> ' + extra) if extra else ''}")


now = int(time.time())

print("1. SETTINGS")
check("'copilot' is a VP setup, code CP", "copilot" in V.SETUPS and V.SETUP_CODE["copilot"] == "CP")
check("off by default (switched on in the app)", V.DEFAULT_SETTINGS["setups"]["copilot"] is False
      and all(V.DEFAULT_SETTINGS["setups"][k] for k in ("poc_bounce", "va_reversal", "va_breakout")))
real_file = V._STATE_FILE
V._STATE_FILE = os.path.join(TMP, "vp_state.json")
json.dump({"enabled": True, "settings": {"setups": {"poc_bounce": True, "va_reversal": True,
                                                    "va_breakout": False}}}, open(V._STATE_FILE, "w"))
en, st = V._load_state()
check("an old saved state (no 'copilot' key) loads with copilot OFF", st["setups"]["copilot"] is False, str(st["setups"]))
V._STATE_FILE = real_file
V.available_symbols = lambda: {"BTC": {"min_lot": 0.01, "lot_step": 0.01, "max_lot": 200},
                               "XAUUSD": {"min_lot": 0.01, "lot_step": 0.01, "max_lot": 200}}
V.vp_state["settings"] = json.loads(json.dumps(V.DEFAULT_SETTINGS))
V.vp_state["settings"].update(symbols=["BTC", "XAUUSD"], sizing_mode="risk", risk_pct=2.0, risk_cap_pct=30.0,
                              max_per_symbol=1)
V.vp_status = lambda: {"ok": True}
V.update_settings({"setups": {"copilot": True, "poc_bounce": False, "va_reversal": False, "va_breakout": False}})
check("the app can switch copilot on and the old setups off",
      V.vp_state["settings"]["setups"] == {"copilot": True, "poc_bounce": False, "va_reversal": False,
                                           "va_breakout": False, "lvn": False}, str(V.vp_state["settings"]["setups"]))
try:
    V.update_settings({"setups": {"scalp": True}})
    check("unknown setup refused", False)
except V.SettingsError as e:
    check("unknown setup refused", True, str(e))

print("\n2. take_copilot_alert (fake MT5, fake orders)")
R._ensure_ready()
V._ensure_ready()


def mk_alert(symbol="BTC", side="buy", tc=None):
    tc = tc or now - 30
    conn = R.get_db()
    cur = conn.execute(
        "INSERT INTO cp_alerts (created_at, symbol, side, kind, bar_ts, expires_ts, entry, fill, stop, target, poc, "
        "vah, val, atr, risk_dist, reward_r) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("x", symbol, side, "engulfing", tc, tc + 1800, 77000.0, 77006.0, 76870.0 if side == "buy" else 77130.0,
         77900.0 if side == "buy" else 76100.0, 77900.0 if side == "buy" else 76100.0, 78500.0, 76930.0, 200.0,
         136.0, 6.5))
    conn.commit()
    aid = cur.lastrowid
    conn.close()
    return aid, tc


positions = []
orders, closes = [], []
V.ensure_mt5 = lambda: True
V.mt5 = NS(symbol_info_tick=lambda s: NS(bid=77001.0, ask=77007.0, time=now),
           positions_get=lambda symbol=None, ticket=None: [p for p in positions
                                                            if (ticket is None or p.ticket == ticket)
                                                            and (symbol is None or p.symbol == symbol)],
           history_deals_get=lambda position=None: deals.get(position, []))
deals = {}
sizing = {"ret": (0.02, {})}
V.size_by_risk = lambda mt5sym, side, price, stop, pct: sizing["ret"]
order_result = {"ret": None}


def fake_place(**kw):
    orders.append(kw)
    return order_result["ret"] or {"success": True, "ticket": 1000 + len(orders), "price": 77007.0, "sl": kw["sl"],
                                   "tp": kw["tp1"], "volume": kw["fixed_lot"]}


V.place_trade = fake_place
V.close_partial = lambda p, vol, comment: (closes.append((p.ticket, vol, comment)), {"success": True, "reason": None})[1]


def vp_rows(aid):
    conn = V.get_db()
    rows = [dict(r) for r in conn.execute("SELECT * FROM vp_log WHERE setup='copilot'")]
    conn.close()
    return [r for r in rows if json.loads(r["data"]).get("cp_alert") == aid]


V.vp_state["enabled"] = False
aid, tc = mk_alert()
txt = V.take_copilot_alert(aid)
check("VP bot off -> not traded, nothing logged", txt == "VP bot off - not traded" and not orders and not vp_rows(aid), txt)
V.vp_state["enabled"] = True
V.vp_state["settings"]["setups"]["copilot"] = False
aid, tc = mk_alert(tc=now - 40)
txt = V.take_copilot_alert(aid)
check("copilot setup off -> not traded", "setups off" in txt and not orders, txt)
V.vp_state["settings"]["setups"]["copilot"] = True

V.vp_state["settings"]["symbols"] = ["XAUUSD"]
aid, tc = mk_alert(tc=now - 50)
txt = V.take_copilot_alert(aid)
r = vp_rows(aid)
check("BTC not in the VP symbols -> refused and logged", "not in the VP bot's symbols" in txt and not orders
      and len(r) == 1 and r[0]["status"] == "rejected", txt)
V.vp_state["settings"]["symbols"] = ["BTC", "XAUUSD"]

aid, tc = mk_alert(tc=now - 60)
txt = V.take_copilot_alert(aid)
o = orders[-1] if orders else {}
r = vp_rows(aid)
check("2% lot fits -> order sent once, lot 0.02, cap 2.2%",
      len(orders) == 1 and o["fixed_lot"] == 0.02 and abs(o["risk_cap_pct"] - 0.022) < 1e-12, str(o))
check("order = alert stop + POC target kept as levels, VP magic, comment 'VP-CP buy #id'",
      o["sl"] == 76870.0 and o["tp1"] == 77900.0 and o["keep_sl"] and o["keep_tp"] and o["magic"] == V.VP_MAGIC
      and o["comment"] == f"VP-CP buy #{aid}" and o["action"] == "buy" and o["symbol"] == "BTC", str(o))
d = json.loads(r[0]["data"]) if r else {}
check("vp_log: taken, ticket, candle close kept for the 24 h exit, trigger bar = candle open",
      len(r) == 1 and r[0]["status"] == "taken" and r[0]["ticket"] == 1001 and d.get("cp_tc") == tc
      and r[0]["trigger_bar"] == datetime.fromtimestamp(tc - 900, UTC).isoformat()
      and r[0]["prev_inside"] is None and r[0]["poc"] == 77900.0, str(r))
check("answer text for the app", txt == "VP bot: BUY 0.02 lot placed (2% risk)", txt)
txt = V.take_copilot_alert(aid)
check("same alert twice -> traded once", txt == "VP bot: already handled" and len(orders) == 1, txt)

sizing["ret"] = (None, {"min_lot": 0.01, "min_lot_risk_pct": 7.2, "reason": "account too small"})
aid, tc = mk_alert("XAUUSD", "sell", now - 70)
txt = V.take_copilot_alert(aid)
o = orders[-1]
check("2% too small -> smallest lot 0.01, cap = risk cap 30% ('trade every alert')",
      len(orders) == 2 and o["fixed_lot"] == 0.01 and abs(o["risk_cap_pct"] - 0.30) < 1e-12
      and o["comment"] == f"VP-CP sell #{aid}" and "smallest lot, 7.2% risk" in txt, txt)
sizing["ret"] = (None, {"min_lot": 0.01, "min_lot_risk_pct": 35.0, "reason": "account too small"})
aid, tc = mk_alert(tc=now - 80)
txt = V.take_copilot_alert(aid)
check("smallest lot above the 30% cap -> refused", len(orders) == 2 and "risks 35.0%" in txt
      and vp_rows(aid)[0]["status"] == "rejected", txt)
sizing["ret"] = (None, {"reason": "stop on the wrong side of the price"})
aid, tc = mk_alert(tc=now - 90)
txt = V.take_copilot_alert(aid)
check("stop already passed -> refused with that reason", len(orders) == 2 and "wrong side" in txt, txt)
sizing["ret"] = (0.02, {})
order_result["ret"] = {"success": False, "reason": "Market closed"}
aid, tc = mk_alert(tc=now - 100)
txt = V.take_copilot_alert(aid)
check("order refused by the broker -> logged as rejected", txt == "VP bot: not traded - order refused: Market closed"
      and vp_rows(aid)[0]["status"] == "rejected", txt)
order_result["ret"] = None
V.vp_state["paused"] = "daily loss limit reached"
aid, tc = mk_alert(tc=now - 110)
txt = V.take_copilot_alert(aid)
check("daily loss pause -> refused", "daily loss limit" in txt and len(orders) == 3, txt)
V.vp_state["paused"] = None
V.vp_state["settings"]["manual_lots"] = {"BTC": 0.05}
aid, tc = mk_alert(tc=now - 120)
txt = V.take_copilot_alert(aid)
check("manual lot used as is, cap = risk cap", orders[-1]["fixed_lot"] == 0.05
      and abs(orders[-1]["risk_cap_pct"] - 0.30) < 1e-12 and "manual lot" in txt, txt)
V.vp_state["settings"]["manual_lots"] = {}

print("\n3. place_trade keep_tp (fake MT5 in the executor)")
sent = []
E._mt5_init = lambda: True
E.mt5 = NS(ORDER_TYPE_BUY=0, ORDER_TYPE_SELL=1, TRADE_ACTION_DEAL=1, ORDER_FILLING_IOC=1, ORDER_FILLING_FOK=0,
           ORDER_FILLING_RETURN=2, TRADE_RETCODE_DONE=10009, ORDER_TIME_GTC=0,
           positions_get=lambda **k: [], orders_get=lambda **k: [], symbol_select=lambda s, f: True,
           symbol_info=lambda s: NS(point=0.01, trade_stops_level=0, filling_mode=2, volume_min=0.01,
                                    volume_max=100.0, volume_step=0.01, trade_contract_size=1.0,
                                    trade_tick_size=0.01, trade_tick_value=0.01),
           symbol_info_tick=lambda s: NS(bid=77001.0, ask=77007.0, time=now),
           account_info=lambda: NS(balance=146.62),
           order_send=lambda req: (sent.append(req), NS(retcode=10009, order=4242, comment="", price=req["price"],
                                                        volume=req["volume"]))[1],
           last_error=lambda: None)
base = dict(symbol="BTC", action="buy", entry=77000.0, sl=76870.0, confidence=0.5, fixed_lot=0.02,
            magic=E.VP_MAGIC, comment="VP-CP buy #1", risk_cap_pct=0.022, keep_sl=True, max_per_symbol=1)
res = E.place_trade(tp1=77900.0, keep_tp=True, **base)
check("keep_tp: TP sent at the POC level 77900, SL at 76870, buy at the ask",
      res["success"] and sent[-1]["tp"] == 77900.0 and sent[-1]["sl"] == 76870.0 and sent[-1]["price"] == 77007.0
      and sent[-1]["volume"] == 0.02 and sent[-1]["comment"] == "VP-CP buy #1", str(sent[-1] if sent else res))
res = E.place_trade(tp1=77900.0, rr=2.0, **base)
check("without keep_tp nothing changes: TP = 2R from the live price (77007 + 2 x 137 = 77281)",
      res["success"] and abs(sent[-1]["tp"] - 77281.0) < 1e-6, str(sent[-1]))
n = len(sent)
res = E.place_trade(tp1=77005.0, keep_tp=True, **base)
check("price already past the POC -> refused", not res["success"] and len(sent) == n, res.get("reason", ""))
res = E.place_trade(tp1=77100.0, keep_tp=True, **base)
check("POC under 0.95R from the live price -> refused", not res["success"] and "RR" in res["reason"], res.get("reason", ""))

print("\n4. 24 h CLOSE, NEWS CLOSE, EXIT KIND")
conn = V.get_db()
for tk, t in ((111, now - 24 * 3600 - 60), (222, now - 3600)):
    conn.execute("INSERT INTO vp_log (timestamp, symbol, setup, direction, status, ticket, data) VALUES "
                 "(?,?,?,?,?,?,?)", ("x", "BTC", "copilot", "buy", "taken", tk, json.dumps({"cp_tc": t})))
conn.commit()
conn.close()
positions[:] = [NS(ticket=111, magic=V.VP_MAGIC, comment="VP-CP buy #1", symbol="BTCUSDm", volume=0.02, profit=1.0,
                   time=now - 24 * 3600),
                NS(ticket=222, magic=V.VP_MAGIC, comment="VP-CP buy #2", symbol="BTCUSDm", volume=0.02, profit=1.0,
                   time=now - 3600),
                NS(ticket=333, magic=V.VP_MAGIC, comment="VP-REV buy", symbol="ETHUSDm", volume=0.1, profit=1.0,
                   time=now - 30 * 3600),
                NS(ticket=444, magic=V.VP_MAGIC, comment="VP-CP sell #3", symbol="XAUUSDm", volume=0.01, profit=1.0,
                   time=now - 25 * 3600),
                NS(ticket=555, magic=234000, comment="VP-CP fake", symbol="BTCUSDm", volume=0.02, profit=1.0,
                   time=now - 30 * 3600)]
closed = V.copilot_time_stops(datetime.now(UTC))
check("24 h after the candle close -> closed at market ('VP-CP 24h')", 111 in closed and (111, 0.02, "VP-CP 24h") in closes)
check("not yet 24 h -> kept; old setups and other bots untouched", 222 not in closed and 333 not in closed
      and 555 not in closed, str(closed))
check("no journal row -> falls back to the open time (25 h -> closed)", 444 in closed, str(closed))
closes.clear()
V.upcoming_high_event = lambda sym, minutes: {"minutes": 10, "title": "CPI", "currency": "USD"}
closed = V.close_before_news(15)
check("close-before-news skips co-pilot trades (test exits only), still closes old VP trades",
      closed == [333], str(closed))
positions[:] = []
deals[111] = [NS(entry=0, profit=0.0, commission=0.0, swap=0.0, time=now - 86400, comment="VP-CP buy #1"),
              NS(entry=1, profit=3.5, commission=0.0, swap=0.0, time=now, comment="VP-CP 24h")]
deals[222] = [NS(entry=1, profit=-2.7, commission=0.0, swap=0.0, time=now, comment="[sl 76870.00]")]
V.update_outcomes()
conn = V.get_db()
ex = {r["ticket"]: (r["outcome"], r["profit"], json.loads(r["data"]).get("exit"))
      for r in conn.execute("SELECT * FROM vp_log WHERE ticket IN (111, 222)")}
conn.close()
check("exit kinds: 24 h close -> 'time', stop -> 'sl'", ex.get(111) == (1, 3.5, "time") and ex.get(222) == (0, -2.7, "sl"),
      str(ex))

print("\n5. CO-PILOT -> VP HOOK")
R.ensure_mt5 = lambda: True
R._ensure_ready = lambda: None
for f in ("_resolve_open", "_notify_pending", "_notify_results"):
    setattr(R, f, lambda *a, **k: None)
R.cp_state["enabled"] = True
R.cp_state["settings"] = {"symbols": ["BTC", "XAUUSD"], "risk_pct": 1.0, "balance_usd": 100.0}
verdicts = {"BTC": {"t": 1, "alerts": [7], "why": "BUY at VAL: engulfing candle - alert #7 sent"},
            "XAUUSD": {"t": 1, "why": "no confirmed setup at VAH / VAL"}}
R._check_symbol = lambda symbol, now_ts: dict(verdicts[symbol])
calls = []
R.on_alert = lambda aid: (calls.append(aid), "VP bot: BUY 0.02 lot placed (2% risk)")[1]
R.cp_scan()
check("each new alert handed to the VP bot once; no call without an alert", calls == [7], str(calls))
check("the app's last check shows what the bot did",
      R.cp_state["last_check"]["BTC"]["why"].endswith("· #7 VP bot: BUY 0.02 lot placed (2% risk)")
      and "VP bot" not in R.cp_state["last_check"]["XAUUSD"]["why"], R.cp_state["last_check"]["BTC"]["why"])


def boom(aid):
    raise RuntimeError("terminal gone")


R.on_alert = boom
R.cp_scan()
check("a VP bot crash cannot break the alert", "VP bot error: terminal gone" in R.cp_state["last_check"]["BTC"]["why"])
R.on_alert = None
R.cp_scan()
check("no hook (tests, scripts) -> alerts only", R.cp_state["last_check"]["BTC"]["why"].endswith("alert #7 sent"))
src_cp = open(R.__file__, encoding="utf-8").read()
src_main = open(os.path.join(BK, "main.py"), encoding="utf-8").read()
check("the co-pilot module still sends no order itself", "order_send" not in src_cp and "place_trade" not in src_cp)
check("main.py wires the hook to the VP bot", "_cp_runner.on_alert = take_copilot_alert" in src_main)

print("\n6. LVN SETUP (14/12)")
check("'lvn' is a VP setup, code LVN, off by default", "lvn" in V.SETUPS and V.SETUP_CODE["lvn"] == "LVN"
      and V.DEFAULT_SETTINGS["setups"]["lvn"] is False)
V._STATE_FILE = os.path.join(TMP, "vp_state2.json")
json.dump({"enabled": True, "settings": {"setups": {"copilot": True}}}, open(V._STATE_FILE, "w"))
en, st = V._load_state()
check("a saved state without 'lvn' loads with lvn OFF and copilot kept ON", st["setups"]["lvn"] is False
      and st["setups"]["copilot"] is True, str(st["setups"]))
V._STATE_FILE = real_file


def mk_lvn(side="sell", tc=None):
    tc = tc or now - 30
    conn = R.get_db()
    cur = conn.execute(
        "INSERT INTO cp_alerts (created_at, symbol, side, kind, bar_ts, expires_ts, entry, fill, stop, target, poc, "
        "vah, val, atr, risk_dist, reward_r, setup, lvn) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("x", "BTC", side, "rejection", tc, tc + 1800, 77000.0, 77000.0, 77130.0 if side == "sell" else 76870.0,
         76100.0 if side == "sell" else 77900.0, None, None, None, 200.0, 130.0, 6.9, "lvn", 77050.0))
    conn.commit()
    aid = cur.lastrowid
    conn.close()
    return aid, tc


def lvn_rows(aid):
    conn = V.get_db()
    rows = [dict(r) for r in conn.execute("SELECT * FROM vp_log WHERE setup='lvn'")]
    conn.close()
    return [r for r in rows if json.loads(r["data"]).get("cp_alert") == aid]


n0 = len(orders)
V.vp_state["settings"]["setups"].update(copilot=True, lvn=False)
aid, tc = mk_lvn(tc=now - 130)
txt = V.take_copilot_alert(aid)
check("lvn setup off -> LVN alert not traded (even with copilot on)", "LVN setup off" in txt and len(orders) == n0, txt)
V.vp_state["settings"]["setups"].update(copilot=False, lvn=True)
aid, tc = mk_lvn(tc=now - 140)
txt = V.take_copilot_alert(aid)
o = orders[-1] if len(orders) > n0 else {}
r = lvn_rows(aid)
check("lvn on, copilot off -> LVN alert traded: comment 'VP-LVN sell #id', stop + HVN kept as levels",
      len(orders) == n0 + 1 and o.get("comment") == f"VP-LVN sell #{aid}" and o["sl"] == 77130.0
      and o["tp1"] == 76100.0 and o["keep_sl"] and o["keep_tp"] and o["magic"] == V.VP_MAGIC, str(o))
d = json.loads(r[0]["data"]) if r else {}
check("vp_log: setup 'lvn', taken, candle close + LVN price kept", len(r) == 1 and r[0]["status"] == "taken"
      and d.get("cp_tc") == tc and d.get("lvn") == 77050.0 and "SELL at LVN 77050.00" in d.get("reason", ""), str(r))
aid2, _ = mk_alert(tc=now - 150)
txt = V.take_copilot_alert(aid2)
check("a VAH/VAL alert is still refused while copilot is off", "co-pilot setups off" in txt
      and len(orders) == n0 + 1, txt)
V.vp_state["settings"]["setups"].update(copilot=True)
conn = V.get_db()
conn.execute("INSERT INTO vp_log (timestamp, symbol, setup, direction, status, ticket, data) VALUES (?,?,?,?,?,?,?)",
             ("x", "BTC", "lvn", "sell", "taken", 666, json.dumps({"cp_tc": now - 24 * 3600 - 60})))
conn.commit()
conn.close()
closes.clear()
positions[:] = [NS(ticket=666, magic=V.VP_MAGIC, comment="VP-LVN sell #9", symbol="BTCUSDm", volume=0.02, profit=1.0,
                   time=now - 24 * 3600),
                NS(ticket=777, magic=V.VP_MAGIC, comment="VP-LVN buy #10", symbol="BTCUSDm", volume=0.02, profit=1.0,
                   time=now - 3600)]
closed = V.copilot_time_stops(datetime.now(UTC))
check("LVN trade closed 24 h after its candle ('VP-LVN 24h'); younger one kept",
      closed == [666] and (666, 0.02, "VP-LVN 24h") in closes, str(closes))
closes.clear()
check("close-before-news skips LVN trades too", V.close_before_news(15) == [] and not closes)
positions[:] = []

verdicts = {"BTC": {"t": 1, "alerts": [7, 8], "why": "VAH/VAL: alert #7 sent · LVN: alert #8 sent"},
            "XAUUSD": {"t": 1, "why": "VAH/VAL: no setup · LVN: no rejection at an LVN"}}
calls = []
R.on_alert = lambda aid: (calls.append(aid), f"VP bot: done {aid}")[1]
R.cp_scan()
check("two alerts on one candle (VAH/VAL + LVN) -> both handed to the VP bot, both shown",
      calls == [7, 8] and R.cp_state["last_check"]["BTC"]["why"].endswith("· #7 VP bot: done 7 · #8 VP bot: done 8"),
      R.cp_state["last_check"]["BTC"]["why"])
R.on_alert = None

print(f"\n{'ALL PASSED' if fails == 0 else f'{fails} FAILED'}")
