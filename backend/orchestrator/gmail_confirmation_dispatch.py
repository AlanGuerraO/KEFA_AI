"""Puerta independiente para Gmail; cerrada hasta integrar el backend real."""

from orchestrator.confirmed_action import (
    InvalidConfirmationError, resolve_gmail_confirmation,
)
from orchestrator.n8n_dispatch import (DispatchDisabledError, DispatchRejectedError, is_dispatch_enabled)


class GmailDeliveryUncertainError(DispatchRejectedError):
    """No se puede asegurar si la operación llegó al proveedor."""


def get_gmail_sender():
    """Punto de integración deliberadamente sin implementar.

    Antes de sustituirlo, verificar almacenamiento compartido y atómico de
    confirmaciones, identidad vinculada, credenciales Gmail por usuario,
    y control de duplicados persistente por request_id en el ejecutor.
    El adaptador interno debe aceptar user_id, request_id y payload como
    argumentos nombrados; nunca elegir la cuenta a partir del payload.
    Debe devolver {"status": "accepted"} solo si el ejecutor acepta la acción.
    No debe reintentar automáticamente un envío de resultado incierto.
    No conectar directamente execute_n8n_tool: no transporta la identidad.
    """
    return None


def dispatch_gmail_confirmation(request_id, user_id, *, granted_permissions=None):
    """Consume una autorización y entrega la acción a un adaptador interno."""
    if not isinstance(granted_permissions, (list, tuple, set)) or (
        "gmail:send" not in granted_permissions
    ):
        raise InvalidConfirmationError("Permiso de envío no autorizado.")
    if not is_dispatch_enabled():
        raise DispatchDisabledError("La ejecución con n8n está deshabilitada.")
    sender = get_gmail_sender()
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
        if not isinstance(delivery, dict) or delivery.get("status") != "accepted":
            raise ValueError("El ejecutor no confirmó la recepción.")
    except Exception as exc:
        # No devolver datos del correo ni detalles internos al cliente.
        raise GmailDeliveryUncertainError("Resultado del envío no confirmado.") from exc
    return {"status": "accepted"}
