from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from ai_api.models import ConfirmationRecord
from orchestrator.confirmation_request import ConfirmationRequest
from tool_catalog.registry import prepare_tool_call


class ConfirmationRecordError(Exception):
    pass


def save_confirmation_record(user, request):
    if not user or not user.is_authenticated:
        raise ConfirmationRecordError("Usuario no autenticado.")

    if not isinstance(request, ConfirmationRequest):
        raise ConfirmationRecordError("Solicitud de confirmación inválida.")

    return ConfirmationRecord.objects.create(
        request_id=request.request_id,
        user=user,
        tool_name=request.tool_name,
        parameters=request.parameters,
        risk_level=request.risk_level,
        message=request.message,
        status="pending",
        expires_at=timezone.now() + timedelta(minutes=5),
    )


def consume_confirmation_record(request_id, user, granted_permissions=None):
    if not user or not user.is_authenticated:
        raise ConfirmationRecordError("Usuario no autenticado.")

    expired = False

    with transaction.atomic():
        try:
            record = (
                ConfirmationRecord.objects
                .select_for_update()
                .get(request_id=request_id, user=user)
            )
        except ConfirmationRecord.DoesNotExist:
            raise ConfirmationRecordError(
                "La confirmación no existe o no pertenece al usuario."
            )

        if record.status != "pending":
            raise ConfirmationRecordError(
                "La confirmación ya fue utilizada o no está pendiente."
            )

        if timezone.now() >= record.expires_at:
            record.status = "expired"
            record.save(update_fields=["status"])
            expired = True
        else:
            payload = prepare_tool_call(
                record.tool_name,
                record.parameters,
                granted_permissions=granted_permissions,
                confirmed=True,
            )

            record.status = "confirmed"
            record.consumed_at = timezone.now()
            record.save(update_fields=["status", "consumed_at"])

    if expired:
        raise ConfirmationRecordError("La confirmación ha expirado.")

    return payload


def close_confirmation_record(request_id, user, status):
    if status not in ("rejected", "cancelled"):
        raise ConfirmationRecordError("Estado de confirmación inválido.")

    if not user or not user.is_authenticated:
        raise ConfirmationRecordError("Usuario no autenticado.")

    updated = ConfirmationRecord.objects.filter(
        request_id=request_id,
        user=user,
        status="pending",
        expires_at__gt=timezone.now(),
    ).update(status=status)

    if not updated:
        raise ConfirmationRecordError(
            "La confirmación no existe, expiró o ya fue utilizada."
        )

    return True
