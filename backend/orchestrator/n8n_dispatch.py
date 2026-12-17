
"""KEFA-183: envío explícito y controlado de propuestas a n8n.

La ruta automática rechaza acciones que requieren confirmación.
La ruta confirmada es independiente y solo debe recibir propuestas
obtenidas de una confirmación persistida y consumida por el servidor.
"""

import os

from tool_catalog.catalog import get_tool
from tool_catalog.errors import ToolCatalogError
from tool_catalog.n8n_client import execute_n8n_tool
from tool_catalog.registry import prepare_tool_call


class DispatchDisabledError(Exception):
    """La integración está desactivada deliberadamente."""


class DispatchRejectedError(Exception):
    """La propuesta no es apta para envío."""


def is_dispatch_enabled():
    return (
        os.getenv("KEFA_N8N_EXECUTION_ENABLED", "false")
        .strip()
        .lower()
        == "true"
    )


def _validate_identity(user_id):
    if not isinstance(user_id, str) or not user_id.strip():
        raise DispatchRejectedError("Identidad de usuario inválida.")


def _send_to_n8n(validated, user_id):
    """Envía una propuesta validada y comprueba su aceptación."""
    response = execute_n8n_tool(validated, user_id=user_id)

    if not isinstance(response, dict) or response.get("status") != "accepted":
        raise DispatchRejectedError(
            "n8n no confirmó la recepción de la solicitud."
        )

    return {
        "status": "accepted",
        "http_status": response.get("http_status"),
        "response": response.get("response"),
    }


def dispatch_prepared_call(
    prepared_call,
    *,
    user_id,
    granted_permissions=None,
):
    """Envía una acción no sensible validada.

    Nunca acepta acciones que requieren confirmación.
    Los permisos deben proceder exclusivamente del servidor.
    """
    _validate_identity(user_id)

    if not is_dispatch_enabled():
        raise DispatchDisabledError(
            "La ejecución con n8n está deshabilitada."
        )

    if not isinstance(prepared_call, dict):
        raise DispatchRejectedError("Solicitud preparada inválida.")

    name = prepared_call.get("tool")
    parameters = prepared_call.get("parameters")

    tool = get_tool(name) if isinstance(name, str) else None

    if tool is None:
        raise DispatchRejectedError("Herramienta desconocida.")

    if tool.get("risk", {}).get("requires_confirmation"):
        raise DispatchRejectedError(
            "Acción sensible: requiere flujo confirmado independiente."
        )

    try:
        validated = prepare_tool_call(
            name,
            parameters,
            granted_permissions=granted_permissions,
            confirmed=False,
        )
    except ToolCatalogError as exc:
        raise DispatchRejectedError(
            "La propuesta no superó la validación del catálogo."
        ) from exc

    if validated.get("execution", {}).get("method") != "n8n":
        raise DispatchRejectedError(
            "Método de ejecución no admitido."
        )

    return _send_to_n8n(validated, user_id)


def dispatch_confirmed_call(
    prepared_call,
    *,
    user_id,
    granted_permissions=None,
):
    """Envía una acción sensible después de una confirmación del servidor.

    Esta función no recibe autorización desde el cliente. El llamador debe
    consumir primero el registro de confirmación persistido en PostgreSQL.
    """
    _validate_identity(user_id)

    if not is_dispatch_enabled():
        raise DispatchDisabledError(
            "La ejecución con n8n está deshabilitada."
        )

    if not isinstance(prepared_call, dict):
        raise DispatchRejectedError("Solicitud preparada inválida.")

    name = prepared_call.get("tool")
    parameters = prepared_call.get("parameters")

    tool = get_tool(name) if isinstance(name, str) else None

    if tool is None:
        raise DispatchRejectedError("Herramienta desconocida.")

    if not tool.get("risk", {}).get("requires_confirmation"):
        raise DispatchRejectedError(
            "La herramienta no requiere confirmación."
        )

    try:
        validated = prepare_tool_call(
            name,
            parameters,
            granted_permissions=granted_permissions,
            confirmed=True,
        )
    except ToolCatalogError as exc:
        raise DispatchRejectedError(
            "La acción confirmada no superó la validación del catálogo."
        ) from exc

    if validated.get("execution", {}).get("method") != "n8n":
        raise DispatchRejectedError(
            "Método de ejecución no admitido."
        )

    return _send_to_n8n(validated, user_id)
