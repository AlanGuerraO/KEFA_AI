
import hashlib
import json
import logging
import os
import secrets
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import TelegramAccount, TelegramLinkToken
from .telegram_client import TelegramClientError, send_message
from .assistant import process_linked_telegram_message
from conversation_history.telegram import record_linked_telegram_turn


logger = logging.getLogger(__name__)


def link_telegram_account(token, telegram_user_id, chat_id, username):
    """
    Vincula una cuenta de Telegram con un usuario de KEFA
    mediante un código temporal de un solo uso.
    """
    token_hash = hashlib.sha256(
        token.encode("utf-8")
    ).hexdigest()

    try:
        with transaction.atomic():
            link_token = (
                TelegramLinkToken.objects
                .select_for_update()
                .select_related("user")
                .get(token_hash=token_hash)
            )

            if not link_token.is_valid():
                return "invalid"

            user = link_token.user

            if not user.is_active:
                return "inactive"

            # Comprobar si Telegram ya está vinculado.
            existing_telegram = TelegramAccount.objects.filter(
                telegram_user_id=telegram_user_id
            ).first()

            if existing_telegram:
                return "already_linked"

            # Comprobar si el usuario de KEFA ya tiene Telegram.
            existing_user = TelegramAccount.objects.filter(
                user=user
            ).first()

            if existing_user:
                return "user_already_linked"

            TelegramAccount.objects.create(
                user=user,
                telegram_user_id=telegram_user_id,
                chat_id=chat_id,
                telegram_username=username or None,
            )

            link_token.used_at = timezone.now()
            link_token.save(update_fields=["used_at"])

        return "success"

    except TelegramLinkToken.DoesNotExist:
        return "invalid"

    except IntegrityError:
        return "already_linked"


@csrf_exempt
@require_POST
def telegram_webhook(request):
    """
    Recibe mensajes enviados por Telegram y procesa
    las solicitudes de vinculación.
    """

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
            {"error": "JSON inválido."},
            status=400,
        )

    if not isinstance(update, dict):
        return JsonResponse(
            {"error": "Formato inválido."},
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

    text = text.strip()
    telegram_user = message.get("from")

    # Vinculación mediante /start CODIGO
    if text.startswith("/start "):
        parts = text.split(maxsplit=1)
        code = parts[1].strip() if len(parts) == 2 else ""

        if (
            not isinstance(telegram_user, dict)
            or type(telegram_user.get("id")) is not int
            or not code
        ):
            reply = "No pude validar tu solicitud de vinculación."

        else:
            result = link_telegram_account(
                token=code,
                telegram_user_id=telegram_user["id"],
                chat_id=chat_id,
                username=telegram_user.get("username"),
            )

            messages = {
                "success": (
                    "¡Tu cuenta de Telegram quedó vinculada "
                    "correctamente con KEFA AI!"
                ),
                "invalid": (
                    "El código es inválido, ya fue utilizado "
                    "o ha vencido. Genera uno nuevo desde KEFA."
                ),
                "inactive": (
                    "Tu cuenta de KEFA está desactivada. "
                    "No es posible vincularla."
                ),
                "already_linked": (
                    "Esta cuenta de Telegram ya está vinculada "
                    "a una cuenta de KEFA."
                ),
                "user_already_linked": (
                    "Tu usuario de KEFA ya tiene otra cuenta "
                    "de Telegram vinculada. Desvincúlala primero."
                ),
            }

            reply = messages[result]

    # Inicio del bot sin código.
    elif text == "/start":
        reply = (
            "¡Hola! Soy KEFA AI. Tu asistente virtual. "
            "Para vincular tu cuenta, envía /start seguido "
            "del código generado desde KEFA."
        )

    # Las instrucciones de un usuario vinculado se procesan con su identidad KEFA.
    else:
        linked_account = None
        if (
            isinstance(telegram_user, dict)
            and type(telegram_user.get("id")) is int
        ):
            linked_account = TelegramAccount.objects.select_related("user").filter(
                telegram_user_id=telegram_user["id"],
                chat_id=chat_id,
            ).first()

        if linked_account is not None:
            reply = process_linked_telegram_message(linked_account, text)
        elif text.split(maxsplit=1)[0].split("@", 1)[0].lower() in (
            "/confirmar", "/rechazar", "/cancelar"
        ):
            reply = "Vincula tu cuenta KEFA antes de responder confirmaciones."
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
            {"error": "Error de comunicación con Telegram."},
            status=502,
        )

    if isinstance(telegram_user, dict):
        record_linked_telegram_turn(
            telegram_user.get("id"),
            text,
            reply,
        )

    return JsonResponse({"ok": True})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def generate_link_token(request):
    """
    Genera un código temporal para vincular Telegram.
    """

    if TelegramAccount.objects.filter(user=request.user).exists():
        return Response(
            {"error": "Tu cuenta de Telegram ya está vinculada."},
            status=status.HTTP_409_CONFLICT,
        )

    token = secrets.token_urlsafe(24)

    token_hash = hashlib.sha256(
        token.encode("utf-8")
    ).hexdigest()

    expires_at = timezone.now() + timedelta(minutes=10)

    with transaction.atomic():
        TelegramLinkToken.objects.update_or_create(
            user=request.user,
            defaults={
                "token_hash": token_hash,
                "expires_at": expires_at,
                "used_at": None,
            },
        )

    return Response(
        {
            "token": token,
            "expires_at": expires_at.isoformat(),
            "instructions": (
                "Envía al bot de KEFA AI el comando "
                "/start seguido de tu código."
            ),
        },
        status=status.HTTP_201_CREATED,
    )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def telegram_status(request):
    """
    Consulta si el usuario tiene Telegram vinculado.
    """

    account = TelegramAccount.objects.filter(
        user=request.user
    ).first()

    if account is None:
        return Response({
            "linked": False,
        })

    return Response({
        "linked": True,
        "telegram_username": account.telegram_username,
        "linked_at": account.linked_at.isoformat(),
    })


@api_view(["DELETE"])
@permission_classes([IsAuthenticated])
def unlink_telegram(request):
    """
    Desvincula la cuenta de Telegram del usuario.
    """

    with transaction.atomic():
        TelegramAccount.objects.filter(
            user=request.user
        ).delete()

        TelegramLinkToken.objects.filter(
            user=request.user
        ).delete()

    return Response({
        "linked": False,
        "message": "La cuenta de Telegram fue desvinculada.",
    })
