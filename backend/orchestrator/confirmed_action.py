"""KEFA-017: preparación segura de acciones confirmadas."""

from tool_catalog.registry import prepare_tool_call
from orchestrator.confirmation_store import confirmation_store


class InvalidConfirmationError(Exception):
    """La confirmación no es válida o ya fue consumida."""


def prepare_confirmed_action(
    request_id: str,
    user_id: str,
    granted_permissions=None,
    *,
    expected_tool=None,
):
    """
    Valida y consume una confirmación pendiente.

    No ejecuta herramientas externas.
    """

    if not isinstance(request_id, str) or not request_id.strip():
        raise InvalidConfirmationError(
            "El identificador de confirmación es obligatorio."
        )

    if not isinstance(user_id, str) or not user_id.strip():
        raise InvalidConfirmationError(
            "El identificador del usuario es obligatorio."
        )

    # Los permisos deben proceder del servidor.
    if not isinstance(granted_permissions, (list, tuple, set)):
        raise InvalidConfirmationError(
            "Se requieren permisos validados por el servidor."
        )

    solicitud = confirmation_store.get_for_user(request_id, user_id)

    if solicitud is None:
        raise InvalidConfirmationError(
            "Solicitud inexistente o vencida."
        )

    # Validar herramienta, parámetros y permisos antes de consumir.
    if expected_tool is not None and solicitud.tool_name != expected_tool:
        raise InvalidConfirmationError("Confirmación no válida para esta herramienta.")

    payload = prepare_tool_call(
        solicitud.tool_name,
        solicitud.parameters,
        granted_permissions=granted_permissions,
        confirmed=True,
    )

    # El consumo verifica atómicamente usuario, vigencia,
    # herramienta, parámetros y uso único.
    consumida = confirmation_store.consume(
        request_id,
        user_id,
        tool_name=solicitud.tool_name,
        parameters=solicitud.parameters,
    )

    if consumida is None:
        raise InvalidConfirmationError(
            "Confirmación no autorizada, vencida o ya utilizada."
        )

    return payload


def resolve_gmail_confirmation(
    request_id: str,
    user_id: str,
    response: str,
    *,
    granted_permissions=None,
):
    """Resuelve una respuesta explícita de Gmail sin ejecutar n8n.

    Uso interno: el backend autentica al usuario, obtiene sus permisos
    y vincula la respuesta explícita a la solicitud que mostró al usuario.
    El modelo y el cliente no suministran identidad ni permisos.
    El payload preparado es interno; no se devuelve al cliente.
    """
    if not isinstance(request_id, str) or not request_id.strip():
        raise InvalidConfirmationError("Identificador de confirmación obligatorio.")
    if not isinstance(user_id, str) or not user_id.strip():
        raise InvalidConfirmationError("Usuario autenticado obligatorio.")
    if not isinstance(response, str):
        raise InvalidConfirmationError("Se requiere una respuesta explícita.")
    decision = response.strip().lower()
    if decision not in ("confirmar", "cancelar", "rechazar"):
        raise InvalidConfirmationError("Responde confirmar o cancelar.")

    tool = "gmail.send_email"
    if decision == "confirmar":
        if not isinstance(granted_permissions, (list, tuple, set)) or (
            "gmail:send" not in granted_permissions
        ):
            raise InvalidConfirmationError("Permiso de envío no autorizado.")
        # Esta función consume la solicitud una sola vez. No llamar primero
        # a ConfirmationValidator.validate(), que también la consume.
        payload = prepare_confirmed_action(
            request_id,
            user_id,
            granted_permissions=granted_permissions,
            expected_tool=tool,
        )
        return {"status": "prepared", "payload": payload}

    solicitud = confirmation_store.get_for_user(request_id, user_id)
    if solicitud is None or solicitud.tool_name != tool:
        raise InvalidConfirmationError("Confirmación no válida.")
    consumida = confirmation_store.consume(
        request_id, user_id, tool_name=tool, parameters=solicitud.parameters,
        decision="rejected" if decision == "rechazar" else "cancelled",
    )
    if consumida is None:
        raise InvalidConfirmationError("Confirmación no autorizada o vencida.")
    return {"status": "cancelled"}


def execute_confirmed_action(
    request_id: str,
    user_id: str,
    granted_permissions=None,
):
    """Consume persisted consent, then dispatch through the trusted n8n path."""
    from orchestrator.n8n_dispatch import (
        DispatchDisabledError,
        dispatch_confirmed_call,
        is_dispatch_enabled,
    )

    if not is_dispatch_enabled():
        raise DispatchDisabledError("La ejecución en n8n está deshabilitada.")

    pending = confirmation_store.get_for_user(request_id, user_id)
    if pending is None:
        raise InvalidConfirmationError("Solicitud inexistente o vencida.")
    if pending.tool_name == "gmail.send_email":
        from orchestrator.gmail_confirmation_dispatch import dispatch_gmail_confirmation
        return dispatch_gmail_confirmation(
            request_id, user_id, granted_permissions=granted_permissions,
        )
    if pending.tool_name.startswith(("calendar.", "tasks.")):
        from google_api.models import GoogleAccount
        from orchestrator.n8n_dispatch import GoogleAccountNotLinkedError

        if not GoogleAccount.objects.filter(user_id=user_id).exists():
            raise GoogleAccountNotLinkedError(
                "El usuario no tiene una cuenta Google vinculada."
            )

    payload = prepare_confirmed_action(
        request_id,
        user_id,
        granted_permissions=granted_permissions,
    )
    return dispatch_confirmed_call(
        payload,
        granted_permissions=granted_permissions,
        user_id=user_id,
    )
