
import logging

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from ai_api.confirmation_service import (
    save_confirmation_record,
    consume_confirmation_record,
    close_confirmation_record,
    ConfirmationRecordError,
)
from ai_api.execution_service import (
    start_tool_execution,
    finish_tool_execution,
)
from ai_api.conversation_service import (
    ConversationAccessError,
    get_or_create_conversation,
    get_recent_history,
    save_message,
)
from config.gemini_client import GeminiAPIError
from orchestrator.tool_calling_bridge import ToolCallingBridge
from orchestrator.decision_flow import DecisionType
from orchestrator.n8n_dispatch import (
    is_dispatch_enabled,
    dispatch_prepared_call,
    dispatch_confirmed_call,
    DispatchRejectedError,
    DispatchDisabledError,
)
from tool_catalog.n8n_client import N8NClientError
from tool_catalog.errors import (
    ToolCatalogError,
    PermissionDeniedError,
)
from orchestrator.confirmation_store import confirmation_store
from orchestrator.user_permissions import get_kefa_permissions
from orchestrator.automatic_intent import allows_automatic_creation

logger = logging.getLogger(__name__)


def conversation_response(conversation, payload, response_status=200):
    """Guarda la respuesta del asistente y devuelve el ID de conversación."""

    messages = [
        item.get("message", "")
        for item in payload.get("resultados", [])
        if isinstance(item.get("message"), str)
        and item.get("message", "").strip()
    ]

    assistant_text = payload.get("error", "")

    if messages:
        assistant_text = "\n".join(messages)

    if not assistant_text:
        assistant_text = "La solicitud fue procesada."

    save_message(conversation, "assistant", assistant_text)

    response_data = dict(payload)
    response_data["conversation_id"] = str(conversation.pk)

    return Response(response_data, status=response_status)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def tool_calling(request):
    mensaje = request.data.get("mensaje")

    if not isinstance(mensaje, str) or not mensaje.strip():
        return Response(
            {"error": "El mensaje es obligatorio."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    ejecutar = request.data.get("ejecutar", False)

    if not isinstance(ejecutar, bool):
        return Response(
            {"error": "ejecutar debe ser booleano."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        conversation = get_or_create_conversation(
            request.user,
            request.data.get("conversation_id"),
        )

        history = get_recent_history(conversation)
        save_message(conversation, "user", mensaje)

    except ConversationAccessError as exc:
        return Response(
            {"error": str(exc)},
            status=status.HTTP_400_BAD_REQUEST,
        )

    bridge = ToolCallingBridge()
    granted_permissions = get_kefa_permissions(request.user)

    try:
        decisiones = bridge.procesar(
            mensaje,
            granted_permissions=granted_permissions,
            confirmed=False,
            user_id=str(request.user.pk),
            history=history,
        )

    except GeminiAPIError as exc:
        logger.warning(
            "Fallo en Gemini (HTTP %s): %s",
            exc.http_status,
            str(exc),
        )

        return conversation_response(
            conversation,
            {"error": str(exc)},
            (
                status.HTTP_429_TOO_MANY_REQUESTS
                if exc.http_status == 429
                else status.HTTP_502_BAD_GATEWAY
            ),
        )

    except ValueError as exc:
        if (
            "GEMINI_API_KEY" in str(exc)
            or "ANTHROPIC_API_KEY" in str(exc)
        ):
            logger.warning("Proveedor LLM sin clave configurada.")

            return conversation_response(
                conversation,
                {"error": str(exc)},
                status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        logger.exception(
            "Error de validación del orquestador para el usuario %s",
            request.user.pk,
        )

        return conversation_response(
            conversation,
            {"error": "No se pudo procesar la instrucción."},
            status.HTTP_502_BAD_GATEWAY,
        )

    except Exception:
        logger.exception(
            "Error al procesar Tool Calling para el usuario %s",
            request.user.pk,
        )

        return conversation_response(
            conversation,
            {"error": "No se pudo procesar la instrucción."},
            status.HTTP_502_BAD_GATEWAY,
        )

    # Persistir en PostgreSQL las solicitudes de confirmación.
    for item in decisiones:
        decision = item["decision"]

        if decision.decision != DecisionType.REQUEST_CONFIRMATION:
            continue

        request_id = item.get("request_id")

        if not request_id:
            continue

        solicitud = confirmation_store.get(request_id)

        if solicitud is None:
            logger.warning(
                "No se encontró la solicitud %s en confirmation_store.",
                request_id,
            )
            continue

        try:
            save_confirmation_record(
                request.user,
                solicitud,
            )
        except Exception:
            logger.exception(
                "Error al guardar la confirmación %s en PostgreSQL.",
                request_id,
            )

            return conversation_response(
                conversation,
                {
                    "error": (
                        "No se pudo registrar la solicitud de confirmación."
                    )
                },
                status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    resultados = []

    for item in decisiones:
        decision = item["decision"]

        resultados.append({
            "decision": decision.decision.value,
            "tool": decision.tool_name,
            "reason": decision.reason,
            "status": item["status"],
            "request_id": item.get("request_id"),
            "message": item.get("message"),
        })

    if not ejecutar:
        return conversation_response(
            conversation,
            {"resultados": resultados},
        )

    if (
        len(decisiones) == 1
        and decisiones[0]["decision"].decision == DecisionType.RESPOND
    ):
        return conversation_response(
            conversation,
            {"resultados": resultados},
        )

    # No ejecutar acciones múltiples ni pendientes de confirmación.
    if (
        len(decisiones) != 1
        or decisiones[0]["decision"].decision != DecisionType.EXECUTE
    ):
        return conversation_response(
            conversation,
            {
                "error": (
                    "Se requiere una única acción autorizada "
                    "y sin confirmación pendiente."
                ),
                "resultados": resultados,
            },
            status.HTTP_409_CONFLICT,
        )

    propuesta = decisiones[0]

    if not allows_automatic_creation(
        mensaje,
        propuesta["decision"].tool_name,
    ):
        return conversation_response(
            conversation,
            {
                "resultados": [{
                    "decision": "respond",
                    "tool": None,
                    "reason": "Se requiere una instrucción explícita.",
                    "status": "response",
                    "message": (
                        "Para evitar crear algo por equivocación, dime "
                        "directamente «crea una tarea…» o "
                        "«agenda un evento…», con sus datos."
                    ),
                    "request_id": None,
                }]
            },
        )

    if not is_dispatch_enabled():
        return conversation_response(
            conversation,
            {
                "error": (
                    "La creación automática de tareas y eventos "
                    "no está habilitada en el servidor."
                )
            },
            status.HTTP_503_SERVICE_UNAVAILABLE,
        )

    if propuesta.get("status") != "prepared":
        return conversation_response(
            conversation,
            {"error": "La herramienta no está preparada."},
            status.HTTP_409_CONFLICT,
        )

    try:
        ejecucion = start_tool_execution(
            request.user,
            conversation,
            propuesta.get("payload"),
        )
    except Exception:
        logger.exception("No se pudo registrar la ejecución automática.")

        return conversation_response(
            conversation,
            {"error": "No se pudo registrar la ejecución."},
            status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    try:
        entrega = dispatch_prepared_call(
            propuesta.get("payload"),
            user_id=str(request.user.pk),
            granted_permissions=granted_permissions,
        )

    except DispatchDisabledError:
        finish_tool_execution(
            ejecucion,
            "error",
            error_message="La ejecución en n8n está deshabilitada.",
        )

        return conversation_response(
            conversation,
            {"error": "La ejecución en n8n está deshabilitada."},
            status.HTTP_503_SERVICE_UNAVAILABLE,
        )

    except DispatchRejectedError:
        finish_tool_execution(
            ejecucion,
            "rejected",
            error_message="Acción rechazada por las validaciones del servidor.",
        )

        return conversation_response(
            conversation,
            {"error": "Acción rechazada por las validaciones del servidor."},
            status.HTTP_403_FORBIDDEN,
        )

    except (N8NClientError, OSError, KeyError, ValueError) as exc:
        finish_tool_execution(
            ejecucion,
            "error",
            error_message=str(exc),
        )

        return conversation_response(
            conversation,
            {
                "error": (
                    "No se pudo confirmar la recepción por n8n. "
                    "Verifica antes de reintentar."
                )
            },
            status.HTTP_502_BAD_GATEWAY,
        )

    finish_tool_execution(
        ejecucion,
        entrega["status"],
        result=entrega,
        http_status=entrega["http_status"],
    )

    resultados[0]["status"] = entrega["status"]
    resultados[0]["http_status"] = entrega["http_status"]
    resultados[0]["response"] = entrega.get("response")

    return conversation_response(
        conversation,
        {"resultados": resultados},
    )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def confirmar_accion(request):
    request_id = request.data.get("request_id")
    respuesta = request.data.get("respuesta")

    if not isinstance(request_id, str) or not request_id.strip():
        return Response(
            {"error": "El request_id es obligatorio."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if not isinstance(respuesta, str):
        return Response(
            {"error": "La respuesta debe ser texto."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    request_id = request_id.strip()
    respuesta = respuesta.strip().lower()

    if respuesta not in ("confirmar", "rechazar", "cancelar"):
        return Response(
            {"error": "Respuesta de confirmación inválida."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    user = request.user
    user_id = str(user.pk)

    # Rechazar o cancelar exclusivamente desde PostgreSQL.
    if respuesta in ("rechazar", "cancelar"):
        estado = (
            "rejected" if respuesta == "rechazar" else "cancelled"
        )

        try:
            close_confirmation_record(
                request_id,
                user,
                estado,
            )

            return Response(
                {
                    "status": estado,
                    "request_id": request_id,
                },
                status=status.HTTP_200_OK,
            )

        except ConfirmationRecordError as exc:
            logger.warning(
                "No se pudo cerrar la confirmación %s del usuario %s: %s",
                request_id,
                user_id,
                exc,
            )

            return Response(
                {
                    "error": (
                        "La solicitud no existe, venció, "
                        "ya fue utilizada o no te pertenece."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

    # No consumir la confirmación si n8n está deshabilitado.
    if not is_dispatch_enabled():
        return Response(
            {
                "error": (
                    "La ejecución con n8n está deshabilitada. "
                    "La confirmación permanece pendiente."
                )
            },
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )

    granted_permissions = get_kefa_permissions(user)

    # Consumir la confirmación desde PostgreSQL.
    try:
        prepared_call = consume_confirmation_record(
            request_id,
            user,
            granted_permissions=granted_permissions,
        )

    except PermissionDeniedError:
        return Response(
            {"error": "No tienes permisos para realizar esta acción."},
            status=status.HTTP_403_FORBIDDEN,
        )

    except (ConfirmationRecordError, ToolCatalogError) as exc:
        logger.warning(
            "No se pudo confirmar la solicitud %s del usuario %s: %s",
            request_id,
            user_id,
            exc,
        )

        return Response(
            {"error": str(exc)},
            status=status.HTTP_400_BAD_REQUEST,
        )

    except Exception:
        logger.exception(
            "Error preparando la confirmación %s del usuario %s.",
            request_id,
            user_id,
        )

        return Response(
            {"error": "No se pudo preparar la acción confirmada."},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    # Registrar la ejecución antes de enviarla a n8n.
    try:
        ejecucion = start_tool_execution(
            user,
            None,
            prepared_call,
        )

    except Exception:
        logger.exception(
            "No se pudo registrar la ejecución confirmada %s.",
            request_id,
        )

        return Response(
            {
                "error": (
                    "La confirmación fue consumida, pero no se pudo "
                    "registrar la ejecución. Verifica el estado antes "
                    "de volver a solicitar la acción."
                ),
                "request_id": request_id,
            },
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    # Enviar mediante la ruta exclusiva para acciones confirmadas.
    try:
        entrega = dispatch_confirmed_call(
            prepared_call,
            user_id=user_id,
            granted_permissions=granted_permissions,
        )

        finish_tool_execution(
            ejecucion,
            "accepted",
            result=entrega,
            http_status=entrega.get("http_status"),
        )

        return Response(
            {
                "status": "accepted",
                "message": (
                    "n8n recibió la acción confirmada. "
                    "Esto no significa que su ejecución haya terminado."
                ),
                "request_id": request_id,
                "tool": prepared_call["tool"],
                "execution_id": ejecucion.pk,
                "response": entrega.get("response"),
            },
            status=status.HTTP_200_OK,
        )

    except (
        DispatchDisabledError,
        DispatchRejectedError,
        N8NClientError,
        OSError,
        KeyError,
        ValueError,
    ) as exc:
        logger.exception(
            "Falló el envío de la acción confirmada %s.",
            request_id,
        )

        finish_tool_execution(
            ejecucion,
            "error",
            error_message=str(exc),
        )

        return Response(
            {
                "error": "No se pudo enviar la acción confirmada a n8n.",
                "request_id": request_id,
                "execution_id": ejecucion.pk,
            },
            status=status.HTTP_502_BAD_GATEWAY,
        )

    except Exception:
        logger.exception(
            "Error inesperado enviando la acción confirmada %s.",
            request_id,
        )

        finish_tool_execution(
            ejecucion,
            "error",
            error_message="Error inesperado durante el envío a n8n.",
        )

        return Response(
            {
                "error": "Ocurrió un error al enviar la acción confirmada.",
                "request_id": request_id,
                "execution_id": ejecucion.pk,
            },
            status=status.HTTP_502_BAD_GATEWAY,
        )
