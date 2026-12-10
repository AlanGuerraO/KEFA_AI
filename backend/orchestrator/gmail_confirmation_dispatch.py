"""Puerta independiente para Gmail; cerrada hasta integrar el backend real."""

from orchestrator.confirmed_action import (
    InvalidConfirmationError, resolve_gmail_confirmation,
)
from orchestrator.n8n_dispatch import (DispatchDisabledError, DispatchRejectedError, is_dispatch_enabled)


class GmailDeliveryUncertainError(DispatchRejectedError):
    """No se puede asegurar si la operación llegó al proveedor."""


def get_gmail_sender(user_id):
    """Preflight local; no consume la confirmación ni contacta Google."""
    from orchestrator.gmail_delivery import (
        GmailAuthorizationError, gmail_execution_enabled, linked_send_account,
        reserve_gmail_delivery, mark_gmail_unknown, verify_gmail_delivery,
    )
    from orchestrator.n8n_dispatch import GoogleAccountNotLinkedError
    from tool_catalog.n8n_client import execute_n8n_tool
    import os

    if not gmail_execution_enabled():
        return None
    if not all(os.getenv(key) for key in ("N8N_GMAIL_WEBHOOK_URL", "N8N_BASIC_AUTH_USER", "N8N_BASIC_AUTH_PASSWORD_FILE")):
        raise DispatchDisabledError("El webhook Gmail no está configurado.")
    try:
        subject = linked_send_account(user_id).google_subject
    except GmailAuthorizationError as exc:
        raise GoogleAccountNotLinkedError(str(exc)) from exc

    def send(*, user_id, request_id, payload):
        record = reserve_gmail_delivery(request_id, user_id, payload["parameters"], subject)
        try:
            response = execute_n8n_tool(payload, user_id=user_id, request_id=request_id)
            body = response.get("response") if isinstance(response, dict) else None
            email = body.get("email") if isinstance(body, dict) else None
            message_id = email.get("id") if isinstance(email, dict) else None
            if (response.get("status") != "accepted" or not isinstance(body, dict)
                    or body.get("ok") is not True or not isinstance(message_id, str)
                    or not message_id.strip() or len(message_id) > 255):
                raise ValueError("Gmail no devolvió un ID verificable.")
            verify_gmail_delivery(record, message_id)
            return {"status": "verified", "external_id": message_id}
        except Exception:
            mark_gmail_unknown(record)
            raise

    return send


def dispatch_gmail_confirmation(request_id, user_id, *, granted_permissions=None):
    """Consume una autorización y entrega la acción a un adaptador interno."""
    if not isinstance(granted_permissions, (list, tuple, set)) or (
        "gmail:send" not in granted_permissions
    ):
        raise InvalidConfirmationError("Permiso de envío no autorizado.")
    if not is_dispatch_enabled():
        raise DispatchDisabledError("La ejecución con n8n está deshabilitada.")
    sender = get_gmail_sender(user_id)
    if not callable(sender):
        # No consumir la confirmación si el ejecutor seguro no está disponible.
        raise DispatchDisabledError("El adaptador seguro de Gmail no está disponible.")

    result = resolve_gmail_confirmation(
        request_id, user_id, "confirmar", granted_permissions=granted_permissions,
    )
    # La solicitud ya fue consumida. No restaurarla ni repetir ante fallos.
    try:
        payload = result["payload"]
        if (
            result.get("status") != "prepared"
            or payload.get("tool") != "gmail.send_email"
            or payload.get("execution", {}).get("method") != "n8n"
            or not isinstance(payload.get("parameters"), dict)
        ):
            raise ValueError("Acción preparada inesperada.")
        delivery = sender(user_id=user_id, request_id=request_id, payload=payload)
        if not isinstance(delivery, dict) or delivery.get("status") not in ("accepted", "verified"):
            raise ValueError("El ejecutor no confirmó la recepción.")
    except Exception as exc:
        # No devolver datos del correo ni detalles internos al cliente.
        raise GmailDeliveryUncertainError("Resultado del envío no confirmado.") from exc
    if delivery["status"] == "verified":
        return {"status": "verified", "external_id": delivery["external_id"]}
    return {"status": "accepted"}
