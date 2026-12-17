"""HVN / LVN du co-pilote (14/12/2026) — même calcul que le test vp_lvn_study.py.

Demande utilisateur (14/12) : « show hvn and lvn on the chart and alerts and use them
in take decisions and open trades », puis le choix « Add LVN trades » : la règle F du
test (rejet M15 à une LVN, objectif = la HVN d'où vient le prix) devient une alerte du
co-pilote, tradée par le bot VP sur le compte DÉMO.

RÉSULTAT DU TEST (enregistré, lancé une fois le 14/12) : la règle F a ÉCHOUÉ —
1 460 trades, -0.112R par trade (intervalle 97.5 % -0.240..+0.026), négative sur BTC,
ETH et l'or et dans les deux moitiés. L'utilisateur l'a demandée en connaissant ce
résultat. Les règles ci-dessous sont celles du test, sans réglage nouveau :

  * profil recalculé chaque jour UTC D depuis les 5 derniers jours « avec données »
    (>= 60 bougies M1) avant D ; ATR journalier = moyenne simple des 14 derniers vrais
    écarts (jours avec données avant D) ; case = 0.05 x ATR ; volume de chaque bougie
    réparti également sur ses cases ; lissage 1-2-3-2-1 ;
  * HVN = case >= 30 % du maximum, strictement au-dessus des 3 cases du dessous et au
    moins égale aux 3 du dessus ; LVN = plus petite case entre deux HVN voisines, si
    <= 50 % de la plus petite des deux ;
  * VENTE : une bougie M15 ouvre sous la LVN, son haut l'atteint, elle clôture sous la
    LVN ; stop = haut + 0.1 x ATR M15 (moyenne simple de 14) ; objectif = HVN du
    dessous. ACHAT : le miroir. Objectif à au moins 1R (au cours de clôture). Une
    alerte LVN à la fois par symbole, une par LVN, sens et jour ; sortie à 24 h.

ÉCART CONNU : pour BTC le test utilisait le volume Binance ; en direct c'est le volume
tick Exness (comme pour les alertes VAH / VAL). L'or est identique (Exness dans le test).
"""
import math

import numpy as np

PROFILE_DAYS = 5
ATR_DAYS = 14
MIN_DAY_BARS = 60
BIN_ATR = 0.05
HVN_MIN, LVN_MAX, HVN_WIN = 0.30, 0.50, 3
STOP_ATR = 0.10
FETCH_DAYS = 35            # jours calendaires de M1 lus pour avoir 15 jours de données avant D


# ── calcul (fonctions pures, copies de vp_lvn_study.py) ──────────────────────
def data_days(t, high, low, close):
    """Jours UTC avec >= 60 bougies : (jours, début, fin, vrai écart journalier)."""
    d = np.asarray(t, dtype=np.int64) // 86400
    days, start = np.unique(d, return_index=True)
    end = np.r_[start[1:], len(d)]
    keep = (end - start) >= MIN_DAY_BARS
    days, start, end = days[keep], start[keep], end[keep]
    hi = np.array([high[a:b].max() for a, b in zip(start, end)])
    lo = np.array([low[a:b].min() for a, b in zip(start, end)])
    cl = close[end - 1]
    tr = np.full(len(days), np.nan)
    if len(days) > 1:
        pc = cl[:-1]
        tr[1:] = np.maximum(hi[1:] - lo[1:], np.maximum(np.abs(hi[1:] - pc), np.abs(lo[1:] - pc)))
    return days, start, end, tr


def profile(lo, hi, v, b):
    """Profil en cases de taille b : (prix du centre de chaque case, volume lissé)."""
    g0 = math.floor(lo.min() / b) * b
    il = np.clip(np.floor((lo - g0) / b).astype(np.int64), 0, None)
    ih = np.maximum(np.floor((hi - g0) / b).astype(np.int64), il)
    n = int(ih.max()) + 1
    share = v / (ih - il + 1)
    diff = np.zeros(n + 1)
    np.add.at(diff, il, share)
    np.add.at(diff, ih + 1, -share)
    vol = np.cumsum(diff)[:n]
    sm = np.convolve(np.pad(vol, 2), np.array([1, 2, 3, 2, 1]) / 9.0, mode="valid")
    return g0 + (np.arange(n) + 0.5) * b, sm


def nodes(sm):
    """Indices des HVN, et des LVN sous forme (HVN du dessous, LVN, HVN du dessus)."""
    mx = sm.max()
    H = []
    for i in range(len(sm)):
        if sm[i] <= 0 or sm[i] < HVN_MIN * mx:
            continue
        left, right = sm[max(0, i - HVN_WIN):i], sm[i + 1:i + 1 + HVN_WIN]
        if (left.size == 0 or sm[i] > left.max()) and (right.size == 0 or sm[i] >= right.max()):
            H.append(i)
    L = []
    for a, c in zip(H, H[1:]):
        if c - a < 2:
            continue
        k = a + 1 + int(np.argmin(sm[a + 1:c]))
        if sm[k] <= LVN_MAX * min(sm[a], sm[c]):
            L.append((a, k, c))
    return H, L


def levels_for_day(m1, day: int):
    """HVN / LVN du jour UTC `day`, depuis les bougies M1 (champs time, high, low,
    close, tick_volume) des jours d'avant. None s'il manque des jours de données."""
    m1 = m1[m1["time"] // 86400 < day]
    if not len(m1):
        return None
    days, start, end, tr = data_days(m1["time"], m1["high"], m1["low"], m1["close"])
    j = len(days)                                      # D se placerait ici (après tous les jours d'avant)
    if j < ATR_DAYS + 1:
        return None
    atr = float(np.mean(tr[j - ATR_DAYS:j]))
    if not atr > 0:
        return None
    idx = np.concatenate([np.arange(start[q], end[q]) for q in range(j - PROFILE_DAYS, j)])
    px, sm = profile(m1["low"][idx], m1["high"][idx], m1["tick_volume"][idx].astype(float), BIN_ATR * atr)
    H, L = nodes(sm)
    return {"day": int(day), "atr_d1": atr, "bin": BIN_ATR * atr,
            "hvn": [float(px[i]) for i in H],
            "lvn": [(float(px[a]), float(px[k]), float(px[c])) for a, k, c in L],
            "from_day": int(days[j - PROFILE_DAYS]), "to_day": int(days[j - 1])}


def atr_m15(m15, k: int) -> float:
    """ATR M15 du test : moyenne simple des 14 vrais écarts finissant à la bougie k."""
    if k < 14:
        return float("nan")
    h, l, c = (np.asarray(m15[x][k - 14:k + 1], dtype=float) for x in ("high", "low", "close"))
    pc = c[:-1]
    tr = np.maximum(h[1:] - l[1:], np.maximum(np.abs(h[1:] - pc), np.abs(l[1:] - pc)))
    return float(tr.mean())


def candidates(o: float, h: float, l: float, c: float, A: float, lvns) -> list:
    """Signaux de la règle F sur une bougie M15 terminée, dans l'ordre du test (prix de
    la LVN, achats d'abord). Chaque : dict(side 1/-1, lvn, entry, stop, target)."""
    out = []
    if not A > 0:
        return out
    for lo_h, x, up_h in lvns:
        cand = []
        if o < x <= h and c < x:
            cand.append((-1, h + STOP_ATR * A, lo_h))
        if o > x >= l and c > x:
            cand.append((1, l - STOP_ATR * A, up_h))
        for side, stop, tg in cand:
            rew, rsk = ((tg - c), (c - stop)) if side == 1 else ((c - tg), (stop - c))
            if rsk > 0 and rew > 0 and rew >= rsk:
                out.append({"side": side, "lvn": x, "entry": c, "stop": stop, "target": tg})
    out.sort(key=lambda s: (s["lvn"], s["side"] != 1))
    return out


def nearest(lv, price: float) -> dict:
    """Pour l'app : HVN / LVN les plus proches au-dessus et au-dessous du prix."""
    if lv is None or price is None:
        return {}
    xs = [x for _, x, _ in lv["lvn"]]
    up = lambda arr: min((p for p in arr if p >= price), default=None)
    dn = lambda arr: max((p for p in arr if p < price), default=None)
    return {"hvn_above": up(lv["hvn"]), "hvn_below": dn(lv["hvn"]), "lvn_above": up(xs), "lvn_below": dn(xs)}
