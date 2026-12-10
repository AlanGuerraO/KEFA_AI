"""KEFA-183: envío explícito y controlado de una propuesta a n8n.

No acepta permisos del cliente ni afirmaciones de confirmación. Revalida contra
 el catálogo justo antes del envío. Las acciones confirmables solo se envían
 por la ruta que primero consume una confirmación persistida del usuario.
"""

import os

from tool_catalog.catalog import get_tool
from tool_catalog.errors import ToolCatalogError
from tool_catalog.n8n_client import execute_n8n_tool
from tool_catalog.registry import prepare_tool_call


class DispatchDisabledError(Exception):
    """La integración está desactivada deliberadamente."""


class DispatchRejectedError(Exception):
    """La propuesta no es apta para envío automático."""


class GoogleAccountNotLinkedError(DispatchRejectedError):
    """The authenticated KEFA user has no Google account linked."""


class DuplicateActionSuppressedError(DispatchRejectedError):
    """An identical create is still processing or has an uncertain outcome."""


def extract_external_id(response_body, tool_name):
    """Return a Google resource ID from the final n8n node output, if present."""
    if tool_name == "tasks.create":
        keys = ("task_id", "id")
    elif tool_name == "calendar.create_event":
        keys = ("event_id", "id")
    else:
        return None

    candidates = [response_body]
    while candidates:
        current = candidates.pop(0)
        if isinstance(current, list):
            candidates[0:0] = current
            continue
        if not isinstance(current, dict):
            continue
        for key in keys:
            value = current.get(key)
            if isinstance(value, (str, int)) and not isinstance(value, bool):
                value = str(value).strip()
                if value:
                    return value
        for key in ("data", "result", "response", "body"):
            if key in current:
                candidates.append(current[key])
    return None


def is_dispatch_enabled():
    return os.getenv("KEFA_N8N_EXECUTION_ENABLED", "false").strip().lower() == "true"


def _dispatch_prepared_call(
    prepared_call,
    *,
    granted_permissions=None,
    confirmed=False,
    user_id=None,
):
    """Envía una sola acción validada; nunca considera aceptada = completada.

    Solo el servidor debe suministrar granted_permissions. No recibe confirmed,
    request_id ni otros datos de autorización desde el cliente.
    """
    if not is_dispatch_enabled():
        raise DispatchDisabledError("La ejecución con n8n está deshabilitada.")

    if not isinstance(prepared_call, dict):
        raise DispatchRejectedError("Solicitud preparada inválida.")

    name = prepared_call.get("tool")
    parameters = prepared_call.get("parameters")

    tool = get_tool(name) if isinstance(name, str) else None

    if tool is None:
        raise DispatchRejectedError("Herramienta desconocida.")

    if name == "gmail.send_email":
        raise DispatchRejectedError(
            "Gmail requiere el despachador de confirmación dedicado."
        )

    if name.startswith(("calendar.", "tasks.")):
        if not isinstance(user_id, (str, int)) or not str(user_id).isdigit():
            raise DispatchRejectedError("Se requiere la identidad KEFA del usuario.")
        from google_api.models import GoogleAccount

        if not GoogleAccount.objects.filter(user_id=user_id).exists():
            raise GoogleAccountNotLinkedError(
                "El usuario no tiene una cuenta Google vinculada."
            )

    # La entrada pública siempre usa confirmed=False. Solo la ruta de
    # confirmación validada por el servidor puede usar confirmed=True.
    if tool.get("risk", {}).get("requires_confirmation") and not confirmed:
        raise DispatchRejectedError(
            "Acción sensible: requiere flujo confirmado independiente."
        )

    # No confiamos en `execution` ni en cualquier otra propiedad del payload.
    try:
        validated = prepare_tool_call(
            name,
            parameters,
            granted_permissions=granted_permissions,
            confirmed=confirmed,
        )
    except ToolCatalogError as exc:
        raise DispatchRejectedError(
            "La propuesta no superó la validación del catálogo."
        ) from exc

    if validated.get("execution", {}).get("method") != "n8n":
        raise DispatchRejectedError("Método de ejecución no admitido.")

    idempotency_record = None
    from orchestrator.idempotency import (
        CREATE_TOOLS,
        DuplicateActionInProgress,
        complete_action,
        duplicate_result,
        mark_action_unknown,
        reserve_action,
    )

    if name in CREATE_TOOLS:
        try:
            idempotency_record, is_new = reserve_action(
                str(user_id),
                name,
                validated["parameters"],
            )
            if not is_new:
                return duplicate_result(idempotency_record)
        except DuplicateActionInProgress as exc:
            raise DuplicateActionSuppressedError(
                "La misma creación sigue en proceso o tuvo un resultado incierto; no se reintentó."
            ) from exc
        except Exception as exc:
            raise DispatchRejectedError(
                "No se pudo registrar la protección contra acciones duplicadas."
            ) from exc

    # Ejecutar únicamente después de validar y reservar la creación.
    try:
        response = execute_n8n_tool(validated, user_id=str(user_id))
    except Exception:
        if idempotency_record is not None:
            mark_action_unknown(idempotency_record)
        raise

    if not isinstance(response, dict) or response.get("status") != "accepted":
        if idempotency_record is not None:
            mark_action_unknown(idempotency_record)
        raise DispatchRejectedError(
            "n8n no confirmó la recepción de la solicitud."
        )

    external_id = extract_external_id(response.get("response"), name)
    result = {
        "status": "verified" if external_id else "accepted",
        "http_status": response.get("http_status"),
        "response": response.get("response"),
        "external_id": external_id,
    }
    if idempotency_record is not None:
        complete_action(
            idempotency_record,
            status=result["status"],
            response=result["response"],
            external_id=external_id,
        )
    return result


def dispatch_prepared_call(prepared_call, *, granted_permissions=None, user_id=None):
    """Dispatch an action that does not require user confirmation."""
    return _dispatch_prepared_call(
        prepared_call,
        granted_permissions=granted_permissions,
        confirmed=False,
        user_id=user_id,
    )


def dispatch_confirmed_call(prepared_call, *, granted_permissions=None, user_id=None):
    """Dispatch a sensitive action after the persistent store consumed consent."""
    return _dispatch_prepared_call(
        prepared_call,
        granted_permissions=granted_permissions,
        confirmed=True,
        user_id=user_id,
    )
