"""Co-pilote Volume Profile — alertes + journal de décisions, AUCUN ordre (2026-11-01).

Demande utilisateur (01/11) : « yes start step 1, BTC and gold, alerts in the app ».
Le plan : 1) enregistrer ses décisions sur des configurations identiques, 2) mesurer
son avantage (100+ décisions), 3) apprendre à un modèle à choisir comme lui.

DÉTECTION = le cœur mécanique déjà enregistré dans user_vp_study.py (26/10), rien
de nouveau ni d'optimisé :
  * niveaux : profil de la session PRÉCÉDENTE (>= 60 bougies M1), 24 lignes, zone
    de valeur 70 % (réglages du Session Volume Profile de TradingView).
    BTC : session = jour UTC. Or : session 17:00 New York -> 17:00 (jour métaux TV).
    Volume = tick volume Exness pour les deux. ÉCART connu avec le test : pour BTC
    le test utilisait le volume Binance ; en direct on n'a que le flux Exness.
  * bougies M15 (A = ATR Wilder 14 en M15) :
      VENTE à VAH : haut >= VAH - 0.25 A, POC < clôture <= VAH, et rejet baissier
        (rouge, mèche haute >= 50 % de l'amplitude, amplitude >= 0.2 A) ou
        avalement baissier ;
      ACHAT à VAL : le miroir.
  * stop au-delà de l'extrême des 2 dernières bougies + 0.1 A (refusé si < 0.25 A
    ou > 2 A) ; objectif = POC, refusé s'il est à moins de 1R ; 24 h maximum.
  * une configuration à la fois par symbole (comme le test) ; or : rien le lundi
    avant 02:00 UTC ni de 23:45 à 00:30 UTC.

DÉCISION : l'utilisateur a 30 min après la clôture de la bougie M15 pour répondre
« take » ou « skip » (raisons facultatives). Après : « missed », plus modifiable —
une réponse tardive verrait déjà la suite du graphique.

RÉSULTAT MÉCANIQUE : chaque alerte est suivie comme le test la jouerait (stop /
POC / 24 h, en R, stop d'abord si les deux tombent dans la même minute), qu'elle
soit prise ou non. Comparer « take » et « skip » mesure le tri de l'utilisateur
sans qu'il ait besoin de trader. Le résultat réel en $ est facultatif.

La taille conseillée vise risk_pct % de balance_usd (le solde du compte RÉEL saisi
dans l'app : le backend ne voit que le compte démo). Spécifications des lots lues
sur le terminal démo (mêmes symboles Exness).

TELEGRAM (02/11) : chaque alerte ouverte au vote est aussi envoyée sur Telegram
(telegram.py) si un bot est configuré dans .env et que l'utilisateur a relié son
téléphone depuis l'app. Réessayé chaque minute tant que l'alerte est ouverte.
Son résultat (stop / POC / 24 h, en R, avec la réponse donnée) suit une fois l'alerte
terminée et la réponse donnée ou manquée — jamais avant.

BOT VP (08/11) : main.py branche on_alert sur le bot Volume Profile, qui trade
chaque nouvelle alerte sur le compte DÉMO (setup "copilot" de l'onglet VP) avec
les sorties exactes du test. Les ordres partent de features/volume_profile, pas
d'ici ; la réponse Take / Skip ne change rien au bot.

HVN / LVN (14/12) : chaque alerte porte les HVN / LVN du profil de 5 jours (nodes.py,
colonne `nodes`, lignes du graphique de l'app, ligne Telegram). Et une 2e famille
d'alertes, setup "lvn" = la règle F du test vp_lvn_study.py (rejet M15 à une LVN,
objectif = HVN, 24 h), ÉCHOUÉE au test (-0.11R par trade) mais demandée par
l'utilisateur en connaissance de cause. Les deux familles sont indépendantes (une
alerte en cours à la fois PAR famille et par symbole) ; le bot VP trade les alertes
LVN sous son propre setup "lvn". Les anciennes lignes ont setup NULL = VAH / VAL.
"""
import html
import json
import math
import os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import MetaTrader5 as mt5
import numpy as np

from core.database import get_db
from features.trading.executor import SYMBOL_MAP
from features.trading.mt5_client import ensure_mt5
from features.volume_profile.strategy import atr_series
from features.vp_copilot import nodes as nd
from features.vp_copilot import telegram as tg

UTC, NY = timezone.utc, ZoneInfo("America/New_York")
ALLOWED = ("BTC", "XAUUSD")
LABEL = {"BTC": "BTC", "XAUUSD": "GOLD"}
METALS = ("XAUUSD",)
ROWS, VALUE_AREA = 24, 0.70
TOUCH, CONF_RANGE, WICK, SL_BUF = 0.25, 0.20, 0.50, 0.10
MIN_R, MAX_R, MIN_REWARD = 0.25, 2.0, 1.0
HOLD = 24 * 3600          # sortie au temps du test
M15 = 900
ANSWER_S = 30 * 60        # délai de réponse après la clôture M15
GRACE_S = 60              # tolérance réseau sur ce délai
LATE_S = 5 * 60           # bougie jugée plus de 5 min après sa clôture (backend arrêté) : pas d'alerte
M1_BARS = 6000            # > 4 jours : couvre la session précédente même un lundi pour l'or
M15_BARS = 300
SNAP_BARS = 96            # 24 h de M15 enregistrées avec chaque alerte (données d'entraînement)
REASONS = ("trend against", "weak candle", "level not clean", "news / event", "price already moved",
           "already in a trade", "other")
DEFAULT_SETTINGS = {"symbols": ["BTC", "XAUUSD"], "risk_pct": 1.0, "balance_usd": 100.0}
RISK_RANGE = (0.1, 2.0)
BALANCE_RANGE = (10.0, 1_000_000.0)
LINK_WINDOW_S = 15 * 60   # message au bot récent exigé pour relier un téléphone

_STATE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cp_state.json")
_ready = False
_prof_cache = {}          # (symbole, clé de session) -> niveaux de la session précédente
_nodes_cache = {}         # (symbole, jour UTC) -> (HVN / LVN du jour ou None, epoch du calcul)
NODES_RETRY_S = 600       # profil HVN / LVN impossible (données) : nouvel essai après 10 min
SETUP_LABEL = {"vahval": ("BUY at VAL", "SELL at VAH", "POC"), "lvn": ("BUY at LVN", "SELL at LVN", "HVN")}
# Branché par main.py (08/11) : volume_profile.runner.take_copilot_alert(alert_id) -> phrase.
# Le bot VP trade l'alerte sur le compte démo si son setup "copilot" est allumé. Ce
# module n'envoie toujours aucun ordre ; None (tests, scripts) = alertes seulement.
on_alert = None


class SettingsError(ValueError):
    """Réglage ou décision refusé — le message est affiché tel quel dans l'app."""


# ── état persistant ──────────────────────────────────────────────────────────
def _load_state() -> dict:
    try:
        with open(_STATE_FILE, "r", encoding="utf-8") as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        d = {}
    return {"enabled": bool(d.get("enabled", True)),       # n'ouvre rien : alertes actives d'emblée
            "settings": {**DEFAULT_SETTINGS, **(d.get("settings") or {})},
            "last_m15": d.get("last_m15") or {},           # symbole -> début de la dernière bougie M15 jugée
            "last_check": d.get("last_check") or {},       # symbole -> dernier verdict (affiché dans l'app)
            "telegram": d.get("telegram") or {}}           # chat_id, name, bot, app_url, linked_at


cp_state = _load_state()
cp_state.update(last_scan=None, last_error=None, tg_error=None, tg_sent_at=None)


def _persist() -> None:
    try:
        tmp = _STATE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({k: cp_state[k] for k in ("enabled", "settings", "last_m15", "last_check", "telegram")}
                      | {"changed_at": datetime.now(UTC).isoformat()}, fh, indent=2)
        os.replace(tmp, _STATE_FILE)
    except OSError as e:
        print(f"[CP] could not persist state: {e}")


def set_enabled(flag: bool) -> dict:
    cp_state["enabled"] = bool(flag)
    _persist()
    print(f"[CP] alerts {'ON' if flag else 'OFF'}")
    return cp_status()


def update_settings(patch: dict) -> dict:
    """Valide puis enregistre les réglages venus de l'app. Tout ou rien."""
    if not isinstance(patch, dict):
        raise SettingsError("settings must be an object")
    new = dict(cp_state["settings"])
    errors = []
    if "symbols" in patch:
        syms = patch["symbols"]
        if not isinstance(syms, list):
            errors.append("symbols must be a list")
        else:
            syms = list(dict.fromkeys(str(x).upper() for x in syms))
            bad = [x for x in syms if x not in ALLOWED]
            if bad:
                errors.append(f"only BTC and XAUUSD (gold) are watched (not {', '.join(bad)})")
            new["symbols"] = syms
    for key, (lo, hi), unit in (("risk_pct", RISK_RANGE, "%"), ("balance_usd", BALANCE_RANGE, "$")):
        if key not in patch:
            continue
        v = patch[key]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            errors.append(f"{key} must be a number")
        elif not lo <= float(v) <= hi:
            errors.append(f"{key} must be between {lo:g} and {hi:g} {unit}")
        else:
            new[key] = round(float(v), 2)
    if errors:
        raise SettingsError("; ".join(errors))
    cp_state["settings"] = new
    _persist()
    print(f"[CP] settings saved: symbols={new['symbols']} risk={new['risk_pct']}% balance=${new['balance_usd']}")
    return cp_status()


# ── règles (fonctions pures : comparées au code du test user_vp_study.py) ────
def session_keys(t, metal: bool) -> np.ndarray:
    """Clé de session de chaque instant : jour UTC (crypto) ou jour métaux
    TradingView 17:00 New York -> 17:00 (date New York de t + 7 h)."""
    t = np.asarray(t, dtype=np.int64)
    if not metal:
        return t // 86400
    days = t // 86400
    off = {int(d): int(datetime.fromtimestamp(int(d) * 86400 + 43200, UTC).astimezone(NY).utcoffset().total_seconds())
           for d in np.unique(days)}
    return (t + np.array([off[int(d)] for d in days], dtype=np.int64) + 7 * 3600) // 86400


def profile(low, high, vol, rows: int = ROWS, value_area: float = VALUE_AREA):
    """POC / VAH / VAL et histogramme. Même calcul que
    features.volume_profile.profile.compute_profile, vectorisé. None si vide."""
    low, high, vol = (np.asarray(x, dtype=float) for x in (low, high, vol))
    lo, hi = float(low.min()), float(high.max())
    if hi <= lo or vol.sum() <= 0:
        return None
    step = (hi - lo) / rows
    keep = vol > 0
    l, h, v = low[keep], high[keep], vol[keep]
    hist = np.zeros(rows)
    flat = h <= l
    if flat.any():
        np.add.at(hist, np.minimum(((l[flat] - lo) / step).astype(int), rows - 1), v[flat])
    l, h, v = l[~flat], h[~flat], v[~flat]
    r_lo = lo + np.arange(rows) * step
    ov = np.minimum(h[:, None], r_lo[None, :] + step) - np.maximum(l[:, None], r_lo[None, :])
    hist += ((v / (h - l))[:, None] * np.clip(ov, 0, None)).sum(0)
    poc_i = int(hist.argmax())
    target = hist.sum() * value_area
    up = dn = poc_i
    acc = hist[poc_i]
    while acc < target and (up < rows - 1 or dn > 0):
        above = hist[up + 1:up + 3].sum() if up < rows - 1 else -1.0
        below = hist[max(dn - 2, 0):dn].sum() if dn > 0 else -1.0
        if above >= below:
            n = min(2, rows - 1 - up)
            acc += hist[up + 1:up + 1 + n].sum()
            up += n
        else:
            n = min(2, dn)
            acc += hist[dn - n:dn].sum()
            dn -= n
    return {"poc": lo + (poc_i + 0.5) * step, "vah": lo + (up + 1) * step, "val": lo + dn * step,
            "lo": lo, "step": step, "hist": hist}


def previous_profile(m1, metal: bool, key: int):
    """Niveaux de la session précédant la session `key` : la plus récente des 4
    précédentes qui a au moins 60 bougies M1 (comme le test). None sinon."""
    sk = session_keys(m1["time"], metal)
    keys = np.unique(sk)
    i = int(np.searchsorted(keys, key))
    if i >= len(keys) or int(keys[i]) != int(key):
        return None
    for j in range(i - 1, max(i - 5, -1), -1):
        sel = sk == keys[j]
        if sel.sum() >= 60:
            b = m1[sel]
            p = profile(b["low"], b["high"], b["tick_volume"])
            if p is not None:
                p["session_start"] = int(b["time"][0])
            return p
    return None


def forbidden_gold(tc: int) -> bool:
    """Fenêtres sans entrée sur l'or (celles de l'exécuteur) : lundi avant 02:00
    UTC, et 23:45 -> 00:30 UTC (pause quotidienne, écarts larges)."""
    d = datetime.fromtimestamp(tc, UTC)
    return (d.weekday() == 0 and d.hour < 2) or (d.hour == 23 and d.minute >= 45) or (d.hour == 0 and d.minute < 30)


def detect(m15, k: int, A: float, lv: dict):
    """Configuration sur la bougie M15 k (terminée) : dict(side, kind, entry, stop)
    ou None. side 1 = achat à VAL, -1 = vente à VAH."""
    poc, vah, val = lv["poc"], lv["vah"], lv["val"]
    o, h, l, c = (float(m15[x][k]) for x in ("open", "high", "low", "close"))
    po, pc, ph, pl = (float(m15[x][k - 1]) for x in ("open", "close", "high", "low"))
    rng = h - l
    if h >= vah - TOUCH * A and poc < c <= vah:
        rej = c < o and (h - max(o, c)) >= WICK * rng and rng >= CONF_RANGE * A
        eng = pc > po and c < o and o >= pc and c <= po
        if rej or eng:
            return {"side": -1, "kind": "rejection" if rej else "engulfing", "entry": c,
                    "stop": max(h, ph) + SL_BUF * A}
    if l <= val + TOUCH * A and val <= c < poc:
        rej = c > o and (min(o, c) - l) >= WICK * rng and rng >= CONF_RANGE * A
        eng = pc < po and c > o and o <= pc and c >= po
        if rej or eng:
            return {"side": 1, "kind": "rejection" if rej else "engulfing", "entry": c,
                    "stop": min(l, pl) - SL_BUF * A}
    return None


def geometry(side: int, entry: float, stop: float, poc: float, A: float, spread: float):
    """(prix d'entrée, risque, objectif) du test, ou None si la configuration est
    écartée : stop hors 0.25-2 A, ou POC à moins de 1R. Les achats paient l'écart
    à l'entrée (prix ask), les ventes à la sortie."""
    buy = side == 1
    fill = entry + (spread if buy else 0.0)
    risk = (fill - stop) if buy else (stop - fill)
    if risk < MIN_R * A or risk > MAX_R * A:
        return None
    reward = (poc - fill) if buy else (fill - poc)
    if reward < MIN_REWARD * risk:
        return None
    return fill, risk, poc


def resolve(m1, t: int, side: int, fill: float, stop: float, tgt: float, risk: float):
    """Sortie mécanique depuis t (clôture de la bougie M15) : (R, 'stop'|'target'|'time',
    epoch de la bougie de sortie), ou None si rien n'est touché et que les 24 h ne
    sont pas écoulées. m1 : bougies M1 avec spread en prix. Mêmes règles que
    user_vp_study.simulate."""
    T = m1["time"]
    w = m1[int(np.searchsorted(T, t)):int(np.searchsorted(T, t + HOLD))]
    if not len(w):
        return None
    buy = side == 1
    sp = w["spread"]
    if buy:
        hit_s, hit_t = w["low"] <= stop, w["high"] >= tgt
    else:
        hit_s, hit_t = w["high"] + sp >= stop, w["low"] + sp <= tgt
    big = 10 ** 9
    js = int(np.argmax(hit_s)) if hit_s.any() else big
    jt = int(np.argmax(hit_t)) if hit_t.any() else big
    if js <= jt and js < big:
        j, why = js, "stop"
        px = min(stop, w["open"][j]) if buy else max(stop, w["open"][j] + sp[j])
    elif jt < big:
        j, px, why = jt, tgt, "target"
    elif len(T) and T[-1] >= t + HOLD and len(w) >= 2:
        j, why = len(w) - 1, "time"
        px = w["close"][j] if buy else w["close"][j] + sp[j]
    else:
        return None
    pnl = (px - fill) if buy else (fill - px)
    return float(pnl / risk), why, int(w["time"][j])


# ── données MT5 ──────────────────────────────────────────────────────────────
def _with_price_spread(r, point: float):
    """Bougies MT5 avec le spread converti de points en prix (comme les études)."""
    out = np.zeros(len(r), dtype=[("time", "i8"), ("open", "f8"), ("high", "f8"), ("low", "f8"),
                                  ("close", "f8"), ("tick_volume", "f8"), ("spread", "f8")])
    for k in ("time", "open", "high", "low", "close", "tick_volume"):
        out[k] = r[k]
    out["spread"] = r["spread"] * point
    return out


def _m1(mt5sym, point):
    r = mt5.copy_rates_from_pos(mt5sym, mt5.TIMEFRAME_M1, 0, M1_BARS)
    return None if r is None or not len(r) else _with_price_spread(r, point)


def _levels(symbol, mt5sym, point, key, m1=None):
    """Niveaux de la session précédente pour la session `key` (en cache)."""
    ck = (symbol, int(key))
    if ck not in _prof_cache:
        m1 = m1 if m1 is not None else _m1(mt5sym, point)
        if m1 is None:
            return None
        lv = previous_profile(m1, symbol in METALS, int(key))
        if lv is None:
            return None                             # pas mis en cache : réessayé plus tard
        if len(_prof_cache) > 16:
            _prof_cache.clear()
        _prof_cache[ck] = lv
    return _prof_cache[ck]


def _m1_days(mt5sym, point, day: int):
    """Bougies M1 de FETCH_DAYS jours calendaires (depuis minuit UTC) jusqu'à maintenant,
    lues par morceaux de 10 jours. None si MT5 ne rend rien."""
    parts, t = [], (day - nd.FETCH_DAYS) * 86400
    end = int(datetime.now(UTC).timestamp()) + 60
    while t < end:
        r = mt5.copy_rates_range(mt5sym, mt5.TIMEFRAME_M1, datetime.fromtimestamp(t, UTC),
                                 datetime.fromtimestamp(min(t + 10 * 86400, end), UTC))
        if r is not None and len(r):
            parts.append(r)
        t += 10 * 86400
    if not parts:
        return None
    r = np.concatenate(parts)
    _, i = np.unique(r["time"], return_index=True)
    return _with_price_spread(r[i], point)


def _nodes(symbol, mt5sym, point, day: int):
    """HVN / LVN du jour UTC `day` (en cache pour la journée). None si impossible."""
    ck = (symbol, int(day))
    hit = _nodes_cache.get(ck)
    now = datetime.now(UTC).timestamp()
    if hit is not None and (hit[0] is not None or now - hit[1] < NODES_RETRY_S):
        return hit[0]
    m1 = _m1_days(mt5sym, point, int(day))
    nl = nd.levels_for_day(m1, int(day)) if m1 is not None else None
    if len(_nodes_cache) > 16:
        _nodes_cache.clear()
    _nodes_cache[ck] = (nl, now)
    if nl is not None:
        print(f"[CP] {LABEL.get(symbol, symbol)} HVN/LVN for {datetime.fromtimestamp(day * 86400, UTC):%d/%m}: "
              f"HVN {[round(x, 2) for x in nl['hvn']]} LVN {[round(x[1], 2) for x in nl['lvn']]}")
    return nl


def _nodes_brief(nl) -> dict | None:
    """HVN / LVN gardés avec l'alerte (colonne `nodes`) : pour le graphique et Telegram."""
    if nl is None:
        return None
    return {"day": nl["day"], "hvn": [round(x, 5) for x in nl["hvn"]],
            "lvn": [round(x[1], 5) for x in nl["lvn"]], "from_day": nl["from_day"], "to_day": nl["to_day"]}


def _snapshot(m15, k, lv):
    """Graphique du moment, gardé pour l'apprentissage : 24 h de M15 + le profil
    (de la session précédente ; absent si une alerte LVN arrive sans ce profil)."""
    w = m15[max(0, k - SNAP_BARS + 1):k + 1]
    snap = {"m15": [[int(b["time"]), float(b["open"]), float(b["high"]), float(b["low"]), float(b["close"])]
                    for b in w]}
    if lv is not None:
        snap["profile"] = {"lo": lv["lo"], "step": lv["step"], "hist": [round(float(x), 2) for x in lv["hist"]],
                           "poc": lv["poc"], "vah": lv["vah"], "val": lv["val"],
                           "session_start": lv.get("session_start")}
    return snap


def suggest_lot(balance: float, risk_pct: float, risk_per_lot: float, vmin: float, step: float, vmax: float):
    """Lot pour risquer risk_pct % du solde ; None si même le lot minimum risque plus."""
    if balance <= 0 or risk_per_lot <= 0:
        return None
    lot = math.floor(balance * risk_pct / 100.0 / risk_per_lot / step + 1e-9) * step
    lot = round(min(lot, vmax), 6)
    return lot if lot >= vmin - 1e-9 else None


# ── journal ──────────────────────────────────────────────────────────────────
def _ensure_ready():
    global _ready
    if _ready:
        return
    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS cp_alerts (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at    TEXT NOT NULL,
            symbol        TEXT NOT NULL,
            side          TEXT NOT NULL,     -- buy (VAL) | sell (VAH)
            kind          TEXT,              -- rejection | engulfing
            bar_ts        INTEGER NOT NULL,  -- clôture de la bougie M15 de confirmation (epoch)
            expires_ts    INTEGER NOT NULL,  -- fin du délai de réponse (epoch)
            price         REAL,              -- bid au moment de l'alerte
            entry REAL, fill REAL, stop REAL, target REAL,
            poc REAL, vah REAL, val REAL, atr REAL, spread REAL,
            risk_dist     REAL,              -- distance du stop en prix
            reward_r      REAL,              -- distance de l'objectif en R
            session_start INTEGER,           -- début de la session du profil (epoch)
            balance_usd REAL, risk_pct REAL, lot REAL, risk_usd REAL,
            min_lot REAL, min_lot_risk_usd REAL,
            decision      TEXT,              -- take | skip | missed ; NULL = en attente
            decided_at    TEXT,
            decision_price REAL,
            reasons       TEXT,              -- liste JSON
            note          TEXT,
            result_usd    REAL,              -- résultat réel saisi par l'utilisateur (facultatif)
            result_r      REAL,
            result_at     TEXT,
            mech_r        REAL,              -- résultat mécanique du test (stop / POC / 24 h)
            mech_why      TEXT,
            mech_exit_ts  INTEGER,
            snapshot      TEXT               -- graphique du moment (JSON)
        )""")
    have = {r[1] for r in conn.execute("PRAGMA table_info(cp_alerts)")}
    # envois Telegram : alerte, puis résultat (02/11) ; HVN / LVN (14/12) : famille de l'alerte
    # (NULL = VAH / VAL), prix de la LVN d'une alerte LVN, HVN / LVN du jour (JSON)
    for col, typ in (("notified_at", "TEXT"), ("result_sent_at", "TEXT"), ("setup", "TEXT"), ("lvn", "REAL"),
                     ("nodes", "TEXT")):
        if col not in have:
            conn.execute(f"ALTER TABLE cp_alerts ADD COLUMN {col} {typ}")
    conn.commit()
    conn.close()
    _ready = True


def _running_alert(symbol: str, setup: str = "vahval") -> bool:
    """Une configuration de ce symbole et de cette famille est-elle encore « en
    cours » au sens du test (ni stop, ni objectif, ni 24 h) ? Une seule à la fois
    par famille, comme chaque test."""
    conn = get_db()
    n = conn.execute("SELECT COUNT(*) FROM cp_alerts WHERE symbol=? AND COALESCE(setup, 'vahval')=? "
                     "AND mech_r IS NULL", (symbol, setup)).fetchone()[0]
    conn.close()
    return n > 0


def _lvn_used(symbol: str, day: int, lvn: float, side: str) -> bool:
    """Le test : une seule alerte par LVN, par sens et par jour UTC."""
    conn = get_db()
    n = conn.execute("SELECT COUNT(*) FROM cp_alerts WHERE symbol=? AND setup='lvn' AND side=? "
                     "AND (bar_ts - ?) / 86400 = ? AND ABS(lvn - ?) <= ?",
                     (symbol, side, M15, int(day), float(lvn), 1e-9 * max(1.0, abs(lvn)))).fetchone()[0]
    conn.close()
    return n > 0


def _resolve_open(now_ts: int) -> None:
    conn = get_db()
    rows = list(conn.execute("SELECT id, symbol, side, bar_ts, fill, stop, target, risk_dist "
                             "FROM cp_alerts WHERE mech_r IS NULL"))
    for r in rows:
        mt5sym = SYMBOL_MAP.get(r["symbol"])
        si = mt5.symbol_info(mt5sym)
        bars = mt5.copy_rates_range(mt5sym, mt5.TIMEFRAME_M1, datetime.fromtimestamp(r["bar_ts"], UTC),
                                    datetime.fromtimestamp(now_ts, UTC))
        if si is None or bars is None or not len(bars):
            continue
        m1 = _with_price_spread(bars, si.point)
        m1 = m1[m1["time"] + 60 <= now_ts]                 # bougies terminées seulement
        out = resolve(m1, r["bar_ts"], 1 if r["side"] == "buy" else -1, r["fill"], r["stop"], r["target"],
                      r["risk_dist"])
        if out is None and now_ts >= r["bar_ts"] + HOLD + 3600:
            # plus d'une heure après les 24 h sans résultat : données manquantes, on clôt au dernier prix connu
            last = m1[m1["time"] < r["bar_ts"] + HOLD]
            if len(last):
                px = last["close"][-1] + (0.0 if r["side"] == "buy" else last["spread"][-1])
                pnl = (px - r["fill"]) if r["side"] == "buy" else (r["fill"] - px)
                out = (float(pnl / r["risk_dist"]), "time", int(last["time"][-1]))
        if out is not None:
            conn.execute("UPDATE cp_alerts SET mech_r=?, mech_why=?, mech_exit_ts=? WHERE id=?",
                         (round(out[0], 4), out[1], out[2], r["id"]))
            print(f"[CP] {LABEL.get(r['symbol'], r['symbol'])} alert #{r['id']}: test exit {out[1]} {out[0]:+.2f}R")
    conn.execute("UPDATE cp_alerts SET decision='missed' WHERE decision IS NULL AND expires_ts + ? < ?",
                 (GRACE_S, now_ts))
    conn.commit()
    conn.close()


def _alert(symbol, mt5sym, si, tick, m15, k, A, lv, nl, sig, g, rule_spread, tc, now_ts, setup="vahval"):
    fill, risk, tgt = g
    s = cp_state["settings"]
    otype = mt5.ORDER_TYPE_BUY if sig["side"] == 1 else mt5.ORDER_TYPE_SELL
    loss = mt5.order_calc_profit(otype, mt5sym, 1.0, fill, sig["stop"])
    risk_per_lot = -loss if loss is not None and loss < 0 else 0.0
    lot = suggest_lot(float(s["balance_usd"]), float(s["risk_pct"]), risk_per_lot, si.volume_min,
                      si.volume_step or 0.01, si.volume_max)
    reward_r = abs(tgt - fill) / risk
    lv = lv or {}
    nb = _nodes_brief(nl)
    conn = get_db()
    cur = conn.execute(
        "INSERT INTO cp_alerts (created_at, symbol, side, kind, bar_ts, expires_ts, price, entry, fill, stop, "
        "target, poc, vah, val, atr, spread, risk_dist, reward_r, session_start, balance_usd, risk_pct, lot, "
        "risk_usd, min_lot, min_lot_risk_usd, snapshot, setup, lvn, nodes) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (datetime.fromtimestamp(now_ts, UTC).isoformat(), symbol, "buy" if sig["side"] == 1 else "sell", sig["kind"],
         tc, tc + ANSWER_S, tick.bid if tick else None, sig["entry"], fill, sig["stop"], tgt, lv.get("poc"),
         lv.get("vah"), lv.get("val"), A, rule_spread, risk, round(reward_r, 3), lv.get("session_start"),
         s["balance_usd"], s["risk_pct"], lot, round(risk_per_lot * lot, 2) if lot else None, si.volume_min,
         round(risk_per_lot * si.volume_min, 2) if risk_per_lot else None, json.dumps(_snapshot(m15, k, lv or None)),
         None if setup == "vahval" else setup, sig.get("lvn"), json.dumps(nb) if nb else None))
    conn.commit()
    aid = cur.lastrowid
    conn.close()
    buy_t, sell_t, tgt_t = SETUP_LABEL[setup]
    side = buy_t if sig["side"] == 1 else sell_t
    print(f"[CP] ALERT #{aid} {LABEL[symbol]} {side} ({sig['kind']}) entry {fill:.2f} stop {sig['stop']:.2f} "
          f"target {tgt_t} {tgt:.2f} ({reward_r:.1f}R) lot {lot}")
    return {"alert": aid, "why": f"{side}: {sig['kind']} candle - alert #{aid} sent"}


def _check_vahval(symbol, mt5sym, si, tick, m15, k, lv, nl, rule_spread, tc, now_ts) -> dict:
    """Règle VAH / VAL (inchangée depuis le 01/11)."""
    if _running_alert(symbol, "vahval"):
        return {"why": "previous setup still running (one at a time, as in the test)"}
    if lv is None:
        return {"why": "no previous session profile yet"}
    A = float(atr_series(m15)[k])
    sig = detect(m15, k, A, lv)
    if sig is None:
        return {"why": "no confirmed setup at VAH / VAL"}
    g = geometry(sig["side"], sig["entry"], sig["stop"], lv["poc"], A, rule_spread)
    side = "BUY at VAL" if sig["side"] == 1 else "SELL at VAH"
    if g is None:
        return {"why": f"{side} {sig['kind']} candle, but filtered by the test rules "
                       f"(stop outside 0.25-2 ATR, or POC closer than 1R)"}
    return _alert(symbol, mt5sym, si, tick, m15, k, A, lv, nl, sig, g, rule_spread, tc, now_ts)


def _check_lvn(symbol, mt5sym, si, tick, m15, k, lv, nl, rule_spread, tc, now_ts) -> dict:
    """Règle F du test HVN / LVN (voir nodes.py), dans l'ordre de vp_lvn_study.trade :
    une alerte LVN en cours -> rien ; LVN déjà prise ce jour dans ce sens -> suivante."""
    if nl is None:
        return {"why": "no HVN/LVN profile yet (needs 15 days of data)"}
    if not nl["lvn"]:
        return {"why": "no LVN today"}
    A = nd.atr_m15(m15, k)
    o, h, l, c = (float(m15[x][k]) for x in ("open", "high", "low", "close"))
    cands = nd.candidates(o, h, l, c, A, nl["lvn"])
    if not cands:
        return {"why": "no rejection at an LVN"}
    if _running_alert(symbol, "lvn"):
        return {"why": "LVN rejection, but the previous LVN setup is still running (one at a time, as in the test)"}
    day = (tc - M15) // 86400
    for cnd in cands:
        side = "buy" if cnd["side"] == 1 else "sell"
        if _lvn_used(symbol, day, cnd["lvn"], side):
            continue
        fill = cnd["entry"] + (rule_spread if cnd["side"] == 1 else 0.0)
        risk = (fill - cnd["stop"]) if cnd["side"] == 1 else (cnd["stop"] - fill)
        if risk <= 0:
            continue
        sig = {"side": cnd["side"], "kind": "rejection", "entry": cnd["entry"], "stop": cnd["stop"], "lvn": cnd["lvn"]}
        return _alert(symbol, mt5sym, si, tick, m15, k, A, lv, nl, sig, (fill, risk, cnd["target"]), rule_spread,
                      tc, now_ts, setup="lvn")
    return {"why": "LVN rejection, but that LVN was already used today on that side"}


def _check_symbol(symbol: str, now_ts: int):
    """Juge la dernière bougie M15 terminée du symbole avec les deux familles
    (VAH / VAL, puis LVN). Retourne le verdict (avec la liste des alertes créées) ou None."""
    mt5sym = SYMBOL_MAP.get(symbol)
    m15 = mt5.copy_rates_from_pos(mt5sym, mt5.TIMEFRAME_M15, 0, M15_BARS)
    si, tick = mt5.symbol_info(mt5sym), mt5.symbol_info_tick(mt5sym)
    if m15 is None or len(m15) < 30 or si is None:
        return None
    m15 = m15[m15["time"] + M15 <= now_ts]                # bougies terminées seulement
    k = len(m15) - 1
    bar_t = int(m15["time"][k])
    if bar_t <= int(cp_state["last_m15"].get(symbol, 0)):
        return None                                         # déjà jugée
    cp_state["last_m15"][symbol] = bar_t
    tc = bar_t + M15
    if now_ts - tc > LATE_S:
        return {"t": tc, "why": "candle closed more than 5 min before this check (backend restart or market "
                                "closed) - no late alert"}
    if symbol in METALS and forbidden_gold(tc):
        return {"t": tc, "why": "gold no-entry window (Monday open / daily break)"}
    m1 = _m1(mt5sym, si.point)
    if m1 is None:
        return {"t": tc, "why": "no M1 data"}
    inside = m1[(m1["time"] >= bar_t) & (m1["time"] < tc)]
    rule_spread = float(inside["spread"][-1]) if len(inside) else float(m15["spread"][k]) * si.point
    lv = _levels(symbol, mt5sym, si.point, int(session_keys([bar_t], symbol in METALS)[0]), m1)
    nl = _nodes(symbol, mt5sym, si.point, bar_t // 86400)
    verdicts = [_check_vahval(symbol, mt5sym, si, tick, m15, k, lv, nl, rule_spread, tc, now_ts),
                _check_lvn(symbol, mt5sym, si, tick, m15, k, lv, nl, rule_spread, tc, now_ts)]
    return {"t": tc, "why": f"VAH/VAL: {verdicts[0]['why']} · LVN: {verdicts[1]['why']}",
            "alerts": [v["alert"] for v in verdicts if v.get("alert")]}


def cp_scan(now_utc: datetime | None = None) -> None:
    ensure_mt5()
    _ensure_ready()
    now_ts = int((now_utc or datetime.now(UTC)).timestamp())
    _resolve_open(now_ts)
    if cp_state["enabled"]:
        changed = False
        for symbol in ALLOWED:
            if symbol not in cp_state["settings"]["symbols"]:
                continue
            v = _check_symbol(symbol, now_ts)
            for aid in ((v or {}).get("alerts") or []) if on_alert is not None else []:
                try:
                    bot = on_alert(aid)
                except Exception as e:                      # le bot VP ne peut pas casser les alertes
                    bot = f"VP bot error: {e}"
                    print(f"[CP] alert #{aid}: VP bot error {e}")
                v["why"] = f"{v['why']} · #{aid} {bot}"
            if v is not None:
                cp_state["last_check"][symbol] = v
                changed = True
        if changed:
            _persist()
    _notify_pending(now_ts)
    _notify_results(now_ts)


def cp_job() -> None:
    """Minuteur 'cp_scan' (main.py), toutes les minutes. N'ouvre jamais d'ordre."""
    try:
        cp_scan()
        cp_state["last_error"] = None
    except Exception as e:
        cp_state["last_error"] = f"{datetime.now(UTC):%H:%M:%S} {e}"
        print(f"[CP] scan error: {e}")
    cp_state["last_scan"] = datetime.now(UTC).isoformat()


# ── Telegram ─────────────────────────────────────────────────────────────────
def _setup_texts(r: dict) -> tuple:
    """('BUY at LVN', 'HVN') selon la famille et le sens de l'alerte."""
    buy_t, sell_t, tgt_t = SETUP_LABEL.get(r.get("setup") or "vahval", SETUP_LABEL["vahval"])
    return (buy_t if r["side"] == "buy" else sell_t), tgt_t


def _nodes_line(r: dict) -> str | None:
    """« HVN 91,200 · 95,800 | LVN 93,400 » : les nœuds du profil de 5 jours de l'alerte."""
    nb = r.get("nodes")
    if isinstance(nb, str):
        try:
            nb = json.loads(nb)
        except ValueError:
            nb = None
    if not nb:
        return None
    fmt = lambda xs: " · ".join(f"{x:,.2f}" for x in sorted(xs)) or "none"
    return f"HVN {fmt(nb.get('hvn') or [])} | LVN {fmt(nb.get('lvn') or [])}"


def _tg_text(r: dict, now_ts: int) -> str:
    buy = r["side"] == "buy"
    side_t, tgt_t = _setup_texts(r)
    lines = [f"{'🟢' if buy else '🔴'} <b>{LABEL.get(r['symbol'], r['symbol'])} — "
             f"{side_t}</b> ({r['kind']}) #{r['id']}"]
    if r.get("setup") == "lvn" and r.get("lvn") is not None:
        lines.append(f"LVN {r['lvn']:,.2f} rejected on the 15-min candle")
    lines += [f"Entry {r['fill']:,.2f} · Stop {r['stop']:,.2f}",
              f"Target {tgt_t} {r['target']:,.2f} ({r['reward_r']:.1f}R)"]
    nodes_line = _nodes_line(r)
    if nodes_line:
        lines.append(f"📊 {nodes_line}")
    if r["lot"]:
        lines.append(f"Lot {r['lot']:g} = ${r['risk_usd']:.2f} risk ({r['risk_pct']:g}% of ${r['balance_usd']:,.0f})")
    elif r["min_lot_risk_usd"]:
        lines.append(f"⚠️ Smallest lot {r['min_lot']:g} risks ${r['min_lot_risk_usd']:.2f} — more than "
                     f"{r['risk_pct']:g}% of ${r['balance_usd']:,.0f}")
    until = datetime.fromtimestamp(r["expires_ts"]).strftime("%H:%M")      # heure du PC = heure de l'utilisateur
    lines.append(f"⏱ TAKE or SKIP in the app before <b>{until}</b> ({max(0, r['expires_ts'] - now_ts) // 60} min left)")
    url = cp_state["telegram"].get("app_url")
    if url:
        lines.append(f'<a href="{html.escape(url)}">Open the app</a>')
    return "\n".join(lines)


def _notify_pending(now_ts: int) -> None:
    """Envoie sur Telegram chaque alerte encore ouverte au vote et pas encore envoyée."""
    chat = cp_state["telegram"].get("chat_id")
    if not chat or not tg.configured():
        return
    conn = get_db()
    rows = [dict(r) for r in conn.execute(
        f"SELECT {_LIST_COLS} FROM cp_alerts WHERE decision IS NULL AND notified_at IS NULL AND expires_ts > ? "
        "ORDER BY id", (now_ts,))]
    for r in rows:
        try:
            tg.send(chat, _tg_text(r, now_ts))
        except tg.TelegramError as e:
            cp_state["tg_error"] = f"{datetime.now(UTC):%H:%M} UTC {e}"
            print(f"[CP] telegram: alert #{r['id']} not sent ({e}) - retried next minute")
            break
        sent = datetime.now(UTC).isoformat()
        conn.execute("UPDATE cp_alerts SET notified_at=? WHERE id=?", (sent, r["id"]))
        conn.commit()
        cp_state.update(tg_error=None, tg_sent_at=sent)
        print(f"[CP] telegram: alert #{r['id']} sent")
    conn.close()


def _tg_result_text(r: dict, st: dict) -> str:
    R = r["mech_r"]
    side_t, tgt_t = _setup_texts(r)
    out = {"target": f"🎯 Target hit ({tgt_t})", "stop": "🛑 Stop hit",
           "time": "⏱ Closed after 24 h"}.get(r["mech_why"], r["mech_why"])
    reasons = ", ".join(json.loads(r["reasons"])) if r.get("reasons") else ""
    avg = lambda g: "--" if g["avg_r"] is None else f"{g['avg_r']:+.2f}R"
    return "\n".join([
        f"{'✅' if R > 0 else '❌' if R < 0 else '➖'} <b>#{r['id']} {LABEL.get(r['symbol'], r['symbol'])} "
        f"{side_t} — result</b>",
        f"{out}: <b>{R:+.2f}R</b> at {datetime.fromtimestamp(r['mech_exit_ts']).strftime('%H:%M')}",
        f"You answered: <b>{r['decision'].upper()}</b>" + (f" ({html.escape(reasons)})" if reasons else ""),
        f"Score: {st['answered']}/{st['goal']} answered · TAKE {avg(st['take'])} ({st['take']['resolved']}) · "
        f"SKIP {avg(st['skip'])} ({st['skip']['resolved']})"])


def _notify_results(now_ts: int) -> None:
    """Résultat du test sur Telegram, une fois l'alerte terminée ET la réponse donnée ou
    le délai passé (« missed ») : il ne peut pas influencer la décision. Seulement les
    sorties des 2 derniers jours (pas de rafale d'anciens résultats après un relien)."""
    chat = cp_state["telegram"].get("chat_id")
    if not chat or not tg.configured():
        return
    conn = get_db()
    rows = [dict(r) for r in conn.execute(
        "SELECT id, symbol, side, setup, decision, reasons, mech_r, mech_why, mech_exit_ts FROM cp_alerts "
        "WHERE mech_r IS NOT NULL AND decision IS NOT NULL AND result_sent_at IS NULL AND mech_exit_ts >= ? "
        "ORDER BY id", (now_ts - 2 * 86400,))]
    st = _stats() if rows else None
    for r in rows:
        try:
            tg.send(chat, _tg_result_text(r, st))
        except tg.TelegramError as e:
            cp_state["tg_error"] = f"{datetime.now(UTC):%H:%M} UTC {e}"
            print(f"[CP] telegram: result of #{r['id']} not sent ({e}) - retried next minute")
            break
        sent = datetime.now(UTC).isoformat()
        conn.execute("UPDATE cp_alerts SET result_sent_at=? WHERE id=?", (sent, r["id"]))
        conn.commit()
        cp_state.update(tg_error=None, tg_sent_at=sent)
        print(f"[CP] telegram: result of #{r['id']} sent")
    conn.close()


def tg_link(app_url=None) -> dict:
    """Relie le téléphone : le dernier message privé reçu par le bot (moins de 15 min)
    donne le chat. Un message de confirmation part aussitôt."""
    if not tg.configured():
        raise SettingsError(f"No Telegram bot yet - add {tg.TOKEN_KEY} to .env first (steps in the app)")
    try:
        me = tg.call("getMe")
        ups = tg.call("getUpdates", timeout=0, allowed_updates=["message"])
    except tg.TelegramError as e:
        raise SettingsError(str(e))
    bot = me.get("username")
    now_ts = int(datetime.now(UTC).timestamp())
    msgs = [u["message"] for u in ups if (u.get("message") or {}).get("chat", {}).get("type") == "private"
            and now_ts - int(u["message"].get("date", 0)) <= LINK_WINDOW_S]
    if not msgs:
        raise SettingsError(f"No recent message to @{bot} - open it in Telegram, tap Start (or send any message), "
                            "then tap Link again within 15 minutes")
    chat = msgs[-1]["chat"]
    old = cp_state["telegram"]
    if not (isinstance(app_url, str) and app_url.startswith(("http://", "https://")) and len(app_url) <= 200):
        app_url = old.get("app_url")
    cp_state["telegram"] = {"chat_id": chat["id"], "name": chat.get("first_name") or chat.get("username") or "you",
                            "bot": bot, "app_url": app_url, "linked_at": datetime.now(UTC).isoformat()}
    try:
        tg.send(chat["id"], "✅ <b>CryptoOracle co-pilot linked.</b>\nVAH / VAL and LVN setups on BTC and gold will "
                            "arrive here. Answer TAKE or SKIP in the app within 30 minutes.")
        tg.call("getUpdates", offset=ups[-1]["update_id"] + 1, timeout=0)    # messages lus : on vide la file
    except tg.TelegramError as e:
        cp_state["telegram"] = old
        raise SettingsError(str(e))
    cp_state["tg_error"] = None
    _persist()
    print(f"[CP] telegram linked to {cp_state['telegram']['name']} via @{bot}")
    return cp_status()


def tg_test() -> dict:
    chat = cp_state["telegram"].get("chat_id")
    if not chat:
        raise SettingsError("Telegram is not linked yet")
    try:
        tg.send(chat, "🔔 Test from the CryptoOracle co-pilot - notifications work.")
    except tg.TelegramError as e:
        cp_state["tg_error"] = f"{datetime.now(UTC):%H:%M} UTC {e}"
        raise SettingsError(str(e))
    cp_state.update(tg_error=None, tg_sent_at=datetime.now(UTC).isoformat())
    return cp_status()


def tg_unlink() -> dict:
    cp_state["telegram"] = {}
    cp_state["tg_error"] = None
    _persist()
    print("[CP] telegram unlinked")
    return cp_status()


def _tg_status() -> dict:
    t = cp_state["telegram"]
    return {"configured": tg.configured(), "linked": bool(t.get("chat_id")), "name": t.get("name"),
            "bot": t.get("bot"), "app_url": t.get("app_url"), "last_sent": cp_state.get("tg_sent_at"),
            "last_error": cp_state.get("tg_error")}


# ── décisions de l'utilisateur ───────────────────────────────────────────────
def decide(alert_id: int, decision: str, reasons=None, note=None) -> dict:
    """take / skip sur une alerte encore ouverte au vote. Une seule réponse, non
    modifiable : c'est la décision prise SANS connaître la suite."""
    _ensure_ready()
    if decision not in ("take", "skip"):
        raise SettingsError("decision must be 'take' or 'skip'")
    reasons = reasons or []
    if not isinstance(reasons, list) or any(r not in REASONS for r in reasons):
        raise SettingsError(f"reasons must be chosen from: {', '.join(REASONS)}")
    if note is not None and (not isinstance(note, str) or len(note) > 300):
        raise SettingsError("note must be text of 300 characters or less")
    now_ts = int(datetime.now(UTC).timestamp())
    conn = get_db()
    row = conn.execute("SELECT symbol, decision, expires_ts FROM cp_alerts WHERE id=?", (int(alert_id),)).fetchone()
    if row is None:
        conn.close()
        raise SettingsError(f"alert #{alert_id} not found")
    if row["decision"] is not None:
        conn.close()
        raise SettingsError(f"alert #{alert_id} already answered ({row['decision']})")
    if now_ts > row["expires_ts"] + GRACE_S:
        conn.execute("UPDATE cp_alerts SET decision='missed' WHERE id=? AND decision IS NULL", (int(alert_id),))
        conn.commit()
        conn.close()
        raise SettingsError(f"alert #{alert_id} expired - answers are only kept within 30 min of the candle close")
    ensure_mt5()
    tick = mt5.symbol_info_tick(SYMBOL_MAP.get(row["symbol"]))
    conn.execute("UPDATE cp_alerts SET decision=?, decided_at=?, decision_price=?, reasons=?, note=? WHERE id=?",
                 (decision, datetime.now(UTC).isoformat(), tick.bid if tick else None, json.dumps(reasons),
                  (note or "").strip() or None, int(alert_id)))
    conn.commit()
    conn.close()
    print(f"[CP] alert #{alert_id}: user says {decision.upper()} {reasons or ''}")
    return cp_status()


def set_result(alert_id: int, profit_usd) -> dict:
    """Résultat réel (en $) d'une alerte prise, saisi par l'utilisateur. Modifiable."""
    _ensure_ready()
    if isinstance(profit_usd, bool) or not isinstance(profit_usd, (int, float)) or not math.isfinite(profit_usd) \
            or abs(profit_usd) > 1_000_000:
        raise SettingsError("profit_usd must be a number (negative for a loss)")
    conn = get_db()
    row = conn.execute("SELECT decision, risk_usd FROM cp_alerts WHERE id=?", (int(alert_id),)).fetchone()
    if row is None or row["decision"] != "take":
        conn.close()
        raise SettingsError(f"alert #{alert_id} was not taken - results are only for taken setups")
    r = round(profit_usd / row["risk_usd"], 3) if row["risk_usd"] else None
    conn.execute("UPDATE cp_alerts SET result_usd=?, result_r=?, result_at=? WHERE id=?",
                 (round(float(profit_usd), 2), r, datetime.now(UTC).isoformat(), int(alert_id)))
    conn.commit()
    conn.close()
    return cp_status()


# ── état pour l'app ──────────────────────────────────────────────────────────
_LIST_COLS = ("id, created_at, symbol, side, kind, bar_ts, expires_ts, price, entry, fill, stop, target, poc, vah, "
              "val, atr, risk_dist, reward_r, balance_usd, risk_pct, lot, risk_usd, min_lot, min_lot_risk_usd, "
              "decision, decided_at, reasons, note, result_usd, result_r, mech_r, mech_why, mech_exit_ts, "
              "setup, lvn, nodes")


def _row(r, with_snapshot=False) -> dict:
    d = dict(r)
    d["label"] = LABEL.get(d["symbol"], d["symbol"])
    d["reasons"] = json.loads(d["reasons"]) if d.get("reasons") else []
    d["setup"] = d.get("setup") or "vahval"
    try:
        d["nodes"] = json.loads(d["nodes"]) if d.get("nodes") else None
    except ValueError:
        d["nodes"] = None
    if with_snapshot:
        d["snapshot"] = json.loads(d["snapshot"]) if d.get("snapshot") else None
    return d


def _group(rows, decision=None) -> dict:
    sel = [r for r in rows if decision is None or r["decision"] == decision]
    done = np.array([r["mech_r"] for r in sel if r["mech_r"] is not None], dtype=float)
    return {"n": len(sel), "resolved": int(len(done)),
            "avg_r": round(float(done.mean()), 3) if len(done) else None,
            "sum_r": round(float(done.sum()), 2) if len(done) else None,
            "win_pct": round(float(100 * (done > 0).mean()), 1) if len(done) else None}


def _stats() -> dict:
    conn = get_db()
    rows = [dict(r) for r in conn.execute("SELECT decision, mech_r, result_usd, result_r, "
                                          "COALESCE(setup, 'vahval') AS setup FROM cp_alerts")]
    conn.close()
    real = [r for r in rows if r["decision"] == "take" and r["result_usd"] is not None]
    rr = [r["result_r"] for r in real if r["result_r"] is not None]
    return {"total": len(rows), "pending": sum(r["decision"] is None for r in rows),
            "answered": sum(r["decision"] in ("take", "skip") for r in rows),
            "goal": 100,
            "all": _group(rows), "take": _group(rows, "take"), "skip": _group(rows, "skip"),
            "missed": _group(rows, "missed"),
            "by_setup": {st: _group([r for r in rows if r["setup"] == st]) for st in SETUP_LABEL},
            "real": {"n": len(real), "sum_usd": round(sum(r["result_usd"] for r in real), 2),
                     "avg_r": round(float(np.mean(rr)), 3) if rr else None}}


def _where(price, lv, A):
    if price is None or lv is None:
        return None
    t = TOUCH * (A or 0)
    if price > lv["vah"]:
        return "above VAH"
    if price >= lv["vah"] - t:
        return "at VAH"
    if price < lv["val"]:
        return "below VAL"
    if price <= lv["val"] + t:
        return "at VAL"
    return "inside value"


def cp_status() -> dict:
    ensure_mt5()
    _ensure_ready()
    now = datetime.now(UTC)
    now_ts = int(now.timestamp())
    s = cp_state["settings"]
    symbols = {}
    for symbol in ALLOWED:
        mt5sym = SYMBOL_MAP.get(symbol)
        si, tick = mt5.symbol_info(mt5sym), mt5.symbol_info_tick(mt5sym)
        info = {"label": LABEL[symbol], "enabled": symbol in s["symbols"],
                "last_check": cp_state["last_check"].get(symbol)}
        if si is not None and tick is not None:
            # session du dernier tick (et non de l'heure actuelle) : l'or garde ses niveaux le week-end
            lv = _levels(symbol, mt5sym, si.point, int(session_keys([tick.time], symbol in METALS)[0]))
            m15 = mt5.copy_rates_from_pos(mt5sym, mt5.TIMEFRAME_M15, 0, M15_BARS)
            A = float(atr_series(m15)[-1]) if m15 is not None and len(m15) > 15 else None
            info.update(price=tick.bid, spread=round(tick.ask - tick.bid, 5), atr_m15=A, where=_where(tick.bid, lv, A))
            if lv is not None:
                info.update(poc=lv["poc"], vah=lv["vah"], val=lv["val"], session_start=lv.get("session_start"))
            nl = _nodes(symbol, mt5sym, si.point, int(tick.time) // 86400)
            if nl is not None:
                info["nodes"] = _nodes_brief(nl) | nd.nearest(nl, tick.bid)
        symbols[symbol] = info
    conn = get_db()
    pending = [_row(r, with_snapshot=True) for r in conn.execute(
        f"SELECT {_LIST_COLS}, snapshot FROM cp_alerts WHERE decision IS NULL AND expires_ts + ? >= ? ORDER BY id",
        (GRACE_S, now_ts))]
    conn.close()
    for p in pending:
        p["seconds_left"] = max(0, p["expires_ts"] - now_ts)
    ls = cp_state.get("last_scan")
    return {"bot": "vp_copilot", "enabled": cp_state["enabled"], "settings": s, "reasons": list(REASONS),
            "rules": {"profile": "previous session, 24 rows, 70% value area", "confirm": "M15 rejection or engulfing",
                      "stop": "beyond the last 2 candles + 0.1 ATR", "target": "POC (at least 1R)",
                      "lvn": "5-day profile HVN/LVN; M15 rejection at an LVN, stop beyond the candle + 0.1 ATR, "
                             "target the HVN it came from (at least 1R), 24 h - tested 14/12: -0.11R per trade",
                      "answer_minutes": ANSWER_S // 60, "orders": "none - alerts only"},
            "last_scan": ls,
            "last_scan_age_min": round((now - datetime.fromisoformat(ls)).total_seconds() / 60, 1) if ls else None,
            "last_error": cp_state.get("last_error"),
            "symbols": symbols, "pending": pending, "stats": _stats(), "telegram": _tg_status()}


def cp_alerts(limit: int = 30) -> dict:
    _ensure_ready()
    conn = get_db()
    rows = [_row(r) for r in conn.execute(f"SELECT {_LIST_COLS} FROM cp_alerts ORDER BY id DESC LIMIT ?",
                                          (max(1, min(int(limit), 500)),))]
    conn.close()
    return {"bot": "vp_copilot", "alerts": rows}


def cp_alert(alert_id: int) -> dict | None:
    _ensure_ready()
    conn = get_db()
    r = conn.execute(f"SELECT {_LIST_COLS}, snapshot FROM cp_alerts WHERE id=?", (int(alert_id),)).fetchone()
    conn.close()
    return _row(r, with_snapshot=True) if r else None
