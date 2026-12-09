import json
import os
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError


class TelegramClientError(Exception):
    pass


def send_message(chat_id, text):
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()

    if not token or token == "changeme-telegram-bot-token":
        raise TelegramClientError(
            "Token de Telegram no configurado."
        )

    url = f"https://api.telegram.org/bot{token}/sendMessage"

    payload = {
        "chat_id": chat_id,
        "text": text,
    }

    try:
        request = Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        with urlopen(request, timeout=15) as response:
            result = json.loads(response.read().decode("utf-8"))

    except (HTTPError, URLError, OSError, ValueError):
        raise TelegramClientError(
            "No se pudo confirmar el envío del mensaje."
        ) from None

    if (
        not isinstance(result, dict)
        or result.get("ok") is not True
        or not isinstance(result.get("result"), dict)
    ):
        raise TelegramClientError(
            "Telegram no confirmó el envío del mensaje."
        )

    return result["result"]