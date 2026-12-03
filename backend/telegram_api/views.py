import json
import os
import secrets
import logging

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .telegram_client import send_message, TelegramClientError


logger = logging.getLogger(__name__)


@csrf_exempt
@require_POST
def telegram_webhook(request):

    expected_secret = os.getenv(
        "TELEGRAM_WEBHOOK_SECRET", ""
    )

    received_secret = request.headers.get(
        "X-Telegram-Bot-Api-Secret-Token", ""
    )

    if (
        not expected_secret
        or expected_secret == "changeme-telegram-webhook-secret"
        or not secrets.compare_digest(
            expected_secret.encode("utf-8"),
            received_secret.encode("utf-8"),
        )
    ):
        return JsonResponse(
            {"error": "Solicitud no autorizada."},
            status=403,
        )
    try:
        update = json.loads(request.body)
    except (ValueError, UnicodeError):
        return JsonResponse(
            {"error": "JSON invalido."},
            status=400,
        )

    if not isinstance(update, dict):
        return JsonResponse(
            {"error": "Formato invalido."},
            status=400,
        )

    message = update.get("message")

    if not isinstance(message, dict):
        return JsonResponse({"ok": True})

    chat = message.get("chat")
    text = message.get("text")

    if not isinstance(chat, dict):
        return JsonResponse({"ok": True})

    if chat.get("type") != "private":
        return JsonResponse({"ok": True})

    chat_id = chat.get("id")

    if type(chat_id) is not int:
        return JsonResponse({"ok": True})

    if not isinstance(text, str) or not text.strip():
        return JsonResponse({"ok": True})

    if text.strip() == "/start":
        reply = (
            "¡Hola! Soy KEFA AI. "
            "Tu asistente virtual."
        )
    else:
        reply = (
            "Tu mensaje fue recibido correctamente "
            "por el backend de KEFA AI."
        )

    try:
        send_message(chat_id, reply)

    except TelegramClientError:
        logger.error(
            "No se pudo confirmar la respuesta de Telegram."
        )
        return JsonResponse(
            {"error": "Error de comunicacion con Telegram."},
            status=502,
        )

    return JsonResponse({"ok": True})
