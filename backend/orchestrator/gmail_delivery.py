"""Autorización de entrega Gmail de un solo uso, sin nueva tabla.

El registro de idempotencia se conserva hasta después de vencer la confirmación.
Nunca se reutiliza ni se restaura una autorización de resultado incierto.
"""
import hashlib
import os
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from conversation_history.models import ActionIdempotencyRecord, PendingConfirmation
from google_api.models import GoogleAccount
from google_api.oauth import GMAIL_SEND_SCOPE
from orchestrator.user_permissions import get_kefa_permissions


class GmailAuthorizationError(Exception):
    pass


def gmail_execution_enabled():
    return all(os.getenv(key, "false").strip().lower() == "true" for key in (
        "KEFA_N8N_EXECUTION_ENABLED", "KEFA_GMAIL_SEND_EXECUTION_ENABLED",
    ))


def _fingerprint(request_id):
    return hashlib.sha256(("gmail-confirmation:" + request_id).encode("utf-8")).hexdigest()


def linked_send_account(user_id):
    if not isinstance(user_id, str) or not user_id.isascii() or not user_id.isdigit():
        raise GmailAuthorizationError("Identidad inválida.")
    user = get_user_model().objects.filter(pk=user_id, is_active=True).first()
    if user is None or "gmail:send" not in get_kefa_permissions(user):
        raise GmailAuthorizationError("Permiso Gmail no autorizado.")
    account = GoogleAccount.objects.filter(user_id=user_id).first()
    if account is None or not isinstance(account.scopes, list) or GMAIL_SEND_SCOPE not in account.scopes:
        raise GmailAuthorizationError("Vincula Google y concede el permiso de envío Gmail.")
    return account


def _confirmed(request_id, user_id, parameters):
    if (not isinstance(request_id, str) or not request_id or len(request_id) > 36
            or not isinstance(parameters, dict) or set(parameters) != {"to", "subject", "body"}):
        raise GmailAuthorizationError("Autorización inválida.")
    pending = PendingConfirmation.objects.select_for_update().filter(
        pk=request_id, user_id=user_id, tool_name="gmail.send_email",
        status=PendingConfirmation.Status.CONFIRMED,
        expires_at__gt=timezone.now(), decided_at__isnull=False,
    ).first()
    if pending is None or pending.parameters != parameters:
        raise GmailAuthorizationError("Confirmación no válida.")
    return pending


def reserve_gmail_delivery(request_id, user_id, parameters, account_subject):
    if not gmail_execution_enabled():
        raise GmailAuthorizationError("Gmail deshabilitado.")
    with transaction.atomic():
        pending = _confirmed(request_id, user_id, parameters)
        if linked_send_account(user_id).google_subject != account_subject:
            raise GmailAuthorizationError("La cuenta Google cambió.")
        record, created = ActionIdempotencyRecord.objects.get_or_create(
            user_id=user_id, fingerprint=_fingerprint(request_id),
            defaults={"tool_name": "gmail.send_email",
                      "status": ActionIdempotencyRecord.Status.PROCESSING,
                      "response": {"account_subject": account_subject},
                      "dedupe_until": pending.expires_at + timedelta(days=1)},
        )
        if not created:
            raise GmailAuthorizationError("El envío ya fue reservado.")
        return record


def claim_gmail_delivery(request_id, user_id, parameters):
    """El webhook autorizado puede reclamar la entrega exactamente una vez."""
    if not gmail_execution_enabled():
        raise GmailAuthorizationError("Gmail deshabilitado.")
    with transaction.atomic():
        _confirmed(request_id, user_id, parameters)
        record = ActionIdempotencyRecord.objects.select_for_update().filter(
            user_id=user_id, fingerprint=_fingerprint(request_id),
            tool_name="gmail.send_email", status=ActionIdempotencyRecord.Status.PROCESSING,
            dedupe_until__gt=timezone.now(),
        ).first()
        account = linked_send_account(user_id)
        if record is None or record.response.get("account_subject") != account.google_subject:
            raise GmailAuthorizationError("Entrega no autorizada o ya reclamada.")
        # UNKNOWN bloquea repetición incluso si la renovación o Gmail fallan.
        updated = ActionIdempotencyRecord.objects.filter(
            pk=record.pk, status=ActionIdempotencyRecord.Status.PROCESSING,
        ).update(status=ActionIdempotencyRecord.Status.UNKNOWN, updated_at=timezone.now())
        if updated != 1:
            raise GmailAuthorizationError("Entrega ya reclamada.")
        return account.google_subject


def mark_gmail_unknown(record):
    ActionIdempotencyRecord.objects.filter(pk=record.pk, status=ActionIdempotencyRecord.Status.PROCESSING).update(
        status=ActionIdempotencyRecord.Status.UNKNOWN, updated_at=timezone.now(),
    )


def verify_gmail_delivery(record, message_id):
    updated = ActionIdempotencyRecord.objects.filter(
        pk=record.pk, status=ActionIdempotencyRecord.Status.UNKNOWN,
    ).update(status=ActionIdempotencyRecord.Status.VERIFIED, response={},
             external_id=message_id, updated_at=timezone.now())
    if updated != 1:
        raise GmailAuthorizationError("No existe una entrega reclamada.")
