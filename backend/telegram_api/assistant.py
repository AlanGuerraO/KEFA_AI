import logging
import os

from conversation_history.models import Conversation, ToolExecution
from orchestrator.automatic_intent import allows_automatic_creation
from orchestrator.confirmation_store import confirmation_store
from orchestrator.confirmed_action import (
    InvalidConfirmationError,
    execute_confirmed_action,
)
from orchestrator.decision_flow import DecisionType
from orchestrator.n8n_dispatch import (
    DispatchDisabledError,
    GoogleAccountNotLinkedError,
    DuplicateActionSuppressedError,
    DispatchRejectedError,
    dispatch_prepared_call,
    is_dispatch_enabled,
)
from orchestrator.tool_calling_bridge import ToolCallingBridge
from services.tool_calling_service import ToolCallingService
from orchestrator.user_permissions import get_kefa_permissions
from tool_catalog.n8n_client import N8NClientError
from tool_catalog.errors import ToolCatalogError


logger = logging.getLogger(__name__)


def _record_execution(user, tool_name, result=None, *, status="accepted", error=""):
    conversation = Conversation.objects.filter(
        user=user,
        channel=Conversation.Channel.TELEGRAM,
    ).order_by("-updated_at", "-pk").first()
    response = result.get("response") if isinstance(result, dict) else None
    if not isinstance(response, (dict, list)):
        response = {}
    external_id = ""
    if isinstance(result, dict) and result.get("external_id"):
        external_id = str(result["external_id"])[:255]
    ToolExecution.objects.create(
        user=user,
        conversation=conversation,
        tool_name=tool_name,
        status=status,
        external_id=external_id,
        result=response,
        error_code=("dispatch_error" if error else ""),
        error_message=error[:2000],
    )


def _dispatch(user, payload, permissions):
    tool_name = payload.get("tool", "")
    try:
        if not is_dispatch_enabled():
            raise DispatchDisabledError("La ejecución en n8n está deshabilitada.")
        result = dispatch_prepared_call(
            payload,
            granted_permissions=permissions,
            user_id=str(user.pk),
        )
        _record_execution(user, tool_name, result, status=result.get("status", "accepted"))
        return result
    except (DispatchDisabledError, DispatchRejectedError, N8NClientError, OSError, KeyError, ValueError) as exc:
        _record_execution(
            user,
            tool_name or "telegram_tool_call",
            status=ToolExecution.Status.FAILED,
            error=str(exc),
        )
        raise


def _handle_confirmation_command(user, text, permissions):
    parts = text.strip().split(maxsplit=1)
    command = parts[0].split("@", 1)[0].lower()
    request_id = parts[1].strip() if len(parts) == 2 else ""
    if not request_id:
        return "Indica el código de confirmación: /confirmar <código> o /cancelar <código>."

    user_id = str(user.pk)
    pending = confirmation_store.get_for_user(request_id, user_id)
    if pending is None:
        return "La confirmación no existe, venció o no pertenece a tu cuenta KEFA vinculada."

    if command in ("/rechazar", "/cancelar"):
        decision = "rejected" if command == "/rechazar" else "cancelled"
        consumed = confirmation_store.consume(
            request_id,
            user_id,
            tool_name=pending.tool_name,
            parameters=pending.parameters,
            decision=decision,
        )
        if consumed is None:
            return "La confirmación ya se utilizó o venció."
        return "Acción rechazada." if decision == "rejected" else "Acción cancelada."

    if not is_dispatch_enabled():
        return "La ejecución está deshabilitada en el servidor. La confirmación sigue pendiente."

    try:
        result = execute_confirmed_action(
            request_id,
            user_id,
            granted_permissions=permissions,
        )
        _record_execution(
            user,
            pending.tool_name,
            result,
            status=result.get("status", "accepted"),
        )
    except InvalidConfirmationError:
        return "La confirmación ya se utilizó, venció o no pertenece a tu cuenta."
    except GoogleAccountNotLinkedError:
        return "Primero vincula tu cuenta de Google desde KEFA para ejecutar esta acción."
    except (PermissionError, ToolCatalogError):
        return "Tu cuenta KEFA no tiene permiso para esta acción."
    except DispatchDisabledError:
        return "La ejecución está deshabilitada en el servidor."
    except (DispatchRejectedError, N8NClientError, OSError, KeyError, ValueError):
        return "No se pudo confirmar el resultado de la acción. Revisa la actividad antes de volver a intentarlo."

    if result.get("status") == "verified":
        return f"Acción completada. ID externo: {result.get('external_id')}"
    return "La acción fue aceptada por n8n; todavía no hay un resultado externo verificado."


def process_linked_telegram_message(account, text):
    """Process Telegram messages under the KEFA user linked to that Telegram ID."""
    user = account.user
    if not user.is_active:
        return "Tu cuenta KEFA está inactiva. No puedo procesar esta solicitud."

    permissions = get_kefa_permissions(user)
    normalized = text.strip()
    command = normalized.split(maxsplit=1)[0].split("@", 1)[0].lower()
    if command in ("/confirmar", "/rechazar", "/cancelar"):
        return _handle_confirmation_command(user, normalized, permissions)

    try:
        if (os.getenv("KEFA_GMAIL_SEND_PROPOSALS_ENABLED", "false").strip().lower() == "true"
                and "gmail:send" in permissions):
            bridge = ToolCallingBridge(ToolCallingService(gmail_send_proposals=True))
        else:
            bridge = ToolCallingBridge()
        decisions = bridge.procesar(
            normalized,
            granted_permissions=permissions,
            confirmed=False,
            user_id=str(user.pk),
        )
    except Exception:
        logger.exception("No se pudo procesar Telegram para el usuario KEFA %s", user.pk)
        return "No pude procesar tu mensaje. Inténtalo de nuevo más tarde."

    if len(decisions) != 1:
        return "Tu solicitud necesita aclaración antes de poder continuar."

    item = decisions[0]
    decision = item["decision"].decision
    if decision == DecisionType.RESPOND:
        return item.get("message") or item["decision"].reason or "No tengo una respuesta para eso."
    if decision == DecisionType.REJECT:
        return item["decision"].reason or "La acción no está permitida."
    if decision == DecisionType.REQUEST_CONFIRMATION:
        request_id = item.get("request_id")
        return (
            f"{item['decision'].reason}\n\n"
            f"Para aprobar: /confirmar {request_id}\n"
            f"Para cancelar: /cancelar {request_id}"
        )

    payload = item.get("payload")
    if item.get("status") != "prepared" or not isinstance(payload, dict):
        return "La acción no está lista para ejecutarse."
    if not allows_automatic_creation(normalized, item["decision"].tool_name):
        return "Dame una instrucción explícita para ejecutar esta acción."

    try:
        result = _dispatch(user, payload, permissions)
    except DuplicateActionSuppressedError:
        return "La misma tarea o evento ya se está procesando; no lo repetí para evitar un duplicado."
    except GoogleAccountNotLinkedError:
        return "Primero vincula tu cuenta de Google desde KEFA para crear tareas o eventos."
    except DispatchDisabledError:
        return "La ejecución está deshabilitada en el servidor."
    except (DispatchRejectedError, N8NClientError, OSError, KeyError, ValueError):
        return "No se pudo verificar la ejecución. Revisa la actividad antes de volver a intentarlo."

    if result.get("duplicate"):
        if result.get("external_id"):
            return f"No lo dupliqué. Ya existía con ID: {result['external_id']}"
        return "No lo dupliqué; n8n ya había aceptado esta solicitud recientemente."
    if result.get("status") == "verified":
        return f"Acción completada. ID externo: {result.get('external_id')}"
    return "La acción fue aceptada por n8n; todavía no hay un resultado externo verificado."
