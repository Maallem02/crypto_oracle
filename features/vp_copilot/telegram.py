"""Client Telegram minimal du co-pilote (2026-11-02) — notifications seulement.

Demande utilisateur (02/11) : « yes add telegram notifications » — une alerte
doit atteindre le téléphone même quand l'app est fermée.

Le jeton du bot (créé par l'utilisateur avec @BotFather) est lu dans .env
(TELEGRAM_BOT_TOKEN) à chaque appel : pas de redémarrage après l'avoir ajouté.
Il n'apparaît JAMAIS dans un message d'erreur, un journal ou une réponse de l'API
(l'URL de Telegram le contient : on le masque partout).
"""
import os

import requests
from dotenv import dotenv_values

TOKEN_KEY = "TELEGRAM_BOT_TOKEN"
_ENV_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), ".env")
TIMEOUT = 10


class TelegramError(Exception):
    """Échec d'un appel Telegram — message sans le jeton, affiché dans l'app."""


def token() -> str:
    try:
        v = dotenv_values(_ENV_FILE).get(TOKEN_KEY)
    except OSError:
        v = None
    return (v or os.environ.get(TOKEN_KEY) or "").strip()


def configured() -> bool:
    return bool(token())


def _hide(text: str, tok: str) -> str:
    return text.replace(tok, "<token>") if tok else text


def call(method: str, **params):
    """Appel de l'API Bot ; retourne `result` ou lève TelegramError (jeton masqué)."""
    tok = token()
    if not tok:
        raise TelegramError(f"no {TOKEN_KEY} in .env")
    try:
        r = requests.post(f"https://api.telegram.org/bot{tok}/{method}", json=params, timeout=TIMEOUT)
        d = r.json()
    except requests.RequestException as e:
        raise TelegramError(_hide(f"Telegram not reachable ({type(e).__name__})", tok)) from None
    except ValueError:
        raise TelegramError(f"Telegram answered HTTP {r.status_code} without JSON") from None
    if not d.get("ok"):
        if r.status_code == 401:
            raise TelegramError("Telegram refused the bot token (check TELEGRAM_BOT_TOKEN in .env)")
        raise TelegramError(_hide(f"Telegram error {d.get('error_code', r.status_code)}: "
                                  f"{d.get('description', 'unknown')}", tok))
    return d.get("result")


def send(chat_id: int, text: str) -> None:
    call("sendMessage", chat_id=chat_id, text=text, parse_mode="HTML", disable_web_page_preview=True)
