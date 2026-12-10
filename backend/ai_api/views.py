import logging
import os

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from config.gemini_client import GeminiAPIError
from services.tool_calling_service import ToolCallingService
from orchestrator.tool_calling_bridge import ToolCallingBridge
from orchestrator.decision_flow import DecisionType
from orchestrator.n8n_dispatch import (
    is_dispatch_enabled,
    dispatch_prepared_call,
    DispatchRejectedError,
    DispatchDisabledError,
    GoogleAccountNotLinkedError,
    DuplicateActionSuppressedError,
)
from tool_catalog.n8n_client import N8NClientError
from tool_catalog.errors import ToolCatalogError
from orchestrator.confirmation_store import confirmation_store
from orchestrator.confirmed_action import (
    InvalidConfirmationError,
    execute_confirmed_action,
)
from orchestrator.gmail_confirmation_dispatch import (
    dispatch_gmail_confirmation, GmailDeliveryUncertainError,
)
from orchestrator.user_permissions import get_kefa_permissions
from orchestrator.automatic_intent import allows_automatic_creation
from conversation_history.decorators import persist_tool_call

logger = logging.getLogger(__name__)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@persist_tool_call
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

    granted_permissions = get_kefa_permissions(request.user)
    if (os.getenv("KEFA_GMAIL_SEND_PROPOSALS_ENABLED", "false").strip().lower() == "true"
            and "gmail:send" in granted_permissions):
        bridge = ToolCallingBridge(ToolCallingService(gmail_send_proposals=True))
    else:
        bridge = ToolCallingBridge()

    try:
        decisiones = bridge.procesar(
            mensaje,
            granted_permissions=granted_permissions,
            confirmed=False,
            user_id=str(request.user.pk),
        )
    except GeminiAPIError as exc:
        logger.warning(
            "Fallo en Gemini (HTTP %s): %s",
            exc.http_status,
            str(exc),
        )
        return Response(
            {"error": str(exc)},
            status=(
                status.HTTP_429_TOO_MANY_REQUESTS
                if exc.http_status == 429
                else status.HTTP_502_BAD_GATEWAY
            ),
        )
    except ValueError as exc:
        if "GEMINI_API_KEY" in str(exc) or "ANTHROPIC_API_KEY" in str(exc):
            logger.warning("Proveedor LLM sin clave configurada.")
            return Response(
                {"error": str(exc)},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        logger.exception(
            "Error de validación del orquestador para el usuario %s",
            request.user.pk,
        )
        return Response(
            {"error": "No se pudo procesar la instrucción."},
            status=status.HTTP_502_BAD_GATEWAY,
        )
    except Exception:
        logger.exception(
            "Error al procesar Tool Calling para el usuario %s",
            request.user.pk,
        )
        return Response(
            {"error": "No se pudo procesar la instrucción."},
            status=status.HTTP_502_BAD_GATEWAY,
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
        return Response({"resultados": resultados})

    # Las preguntas y aclaraciones no necesitan ejecutarse en n8n.
    if (
        len(decisiones) == 1
        and decisiones[0]["decision"].decision == DecisionType.RESPOND
    ):
        return Response({"resultados": resultados})

    # No ejecutar múltiples acciones ni acciones pendientes de confirmación.
    if (
        len(decisiones) != 1
        or decisiones[0]["decision"].decision != DecisionType.EXECUTE
    ):
        return Response(
            {
                "error": (
                    "Se requiere una única acción autorizada "
                    "y sin confirmación pendiente."
                ),
                "resultados": resultados,
            },
            status=status.HTTP_409_CONFLICT,
        )

    propuesta = decisiones[0]

    # Evitar creaciones automáticas por instrucciones ambiguas.
    if not allows_automatic_creation(
        mensaje,
        propuesta["decision"].tool_name,
    ):
        return Response({
            "resultados": [{
                "decision": "respond",
                "tool": None,
                "reason": "Se requiere una instrucción explícita.",
                "status": "response",
                "message": (
                    "Para evitar crear algo por equivocación, dime directamente "
                    "«crea una tarea…» o «agenda un evento…», con sus datos."
                ),
                "request_id": None,
            }]
        })

    if not is_dispatch_enabled():
        return Response(
            {
                "error": (
                    "La creación automática de tareas y eventos "
                    "no está habilitada en el servidor."
                )
            },
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )

    if propuesta.get("status") != "prepared":
        return Response(
            {"error": "La herramienta no está preparada."},
            status=status.HTTP_409_CONFLICT,
        )

    try:
        entrega = dispatch_prepared_call(
            propuesta.get("payload"),
            granted_permissions=granted_permissions,
            user_id=str(request.user.pk),
        )
    except DispatchDisabledError:
        return Response(
            {"error": "La ejecución en n8n está deshabilitada."},
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    except DuplicateActionSuppressedError:
        return Response(
            {"error": "Esta acción ya se está procesando o su resultado es incierto; no se repitió."},
            status=status.HTTP_409_CONFLICT,
        )
    except GoogleAccountNotLinkedError:
        return Response(
            {"error": "Vincula una cuenta de Google antes de ejecutar tareas o eventos."},
            status=status.HTTP_409_CONFLICT,
        )
    except DispatchRejectedError:
        return Response(
            {"error": "Acción rechazada por las validaciones del servidor."},
            status=status.HTTP_403_FORBIDDEN,
        )
    except (N8NClientError, OSError, KeyError, ValueError):
        # No reintentar automáticamente: podría duplicar una operación.
        return Response(
            {
                "error": (
                    "No se pudo confirmar la recepción por n8n. "
                    "Verifica antes de reintentar."
                )
            },
            status=status.HTTP_502_BAD_GATEWAY,
        )

    # Conservar el estado de recepción y la respuesta original de n8n.
    resultados[0]["status"] = entrega["status"]
    resultados[0]["http_status"] = entrega["http_status"]
    resultados[0]["response"] = entrega.get("response")
    if entrega.get("external_id"):
        resultados[0]["external_id"] = entrega["external_id"]
    if entrega.get("duplicate"):
        resultados[0]["duplicate"] = True

    return Response({"resultados": resultados})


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

    respuesta = respuesta.strip().lower()
    request_id = request_id.strip()

    if respuesta not in ("confirmar", "rechazar", "cancelar"):
        return Response(
            {"error": "Respuesta de confirmación inválida."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    user_id = str(request.user.pk)

    if respuesta in ("rechazar", "cancelar"):
        solicitud = confirmation_store.get_for_user(request_id, user_id)

        if solicitud is None:
            return Response(
                {"error": "Solicitud inválida o vencida."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        decision = "rejected" if respuesta == "rechazar" else "cancelled"
        consumida = confirmation_store.consume(
            request_id,
            user_id,
            tool_name=solicitud.tool_name,
            parameters=solicitud.parameters,
            decision=decision,
        )

        if consumida is None:
            return Response(
                {"error": "Solicitud inválida o no autorizada."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(
            {
                "status": "cancelled",
                "decision": respuesta,
                "request_id": request_id,
            },
            status=status.HTTP_200_OK,
        )

    # La identidad y los permisos provienen de la sesión del servidor.
    solicitud = confirmation_store.get_for_user(request_id, user_id)
    if solicitud is None:
        return Response(
            {"error": "Solicitud inválida, vencida o no autorizada."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if solicitud.tool_name == "gmail.send_email":
        granted_permissions = get_kefa_permissions(request.user)
        if not isinstance(granted_permissions, (list, tuple, set)) or (
            "gmail:send" not in granted_permissions
        ):
            return Response(
                {"error": "Permiso de envío no autorizado."},
                status=status.HTTP_403_FORBIDDEN,
            )
        try:
            entrega = dispatch_gmail_confirmation(
                request_id, user_id, granted_permissions=granted_permissions,
            )
        except DispatchDisabledError:
            return Response(
                {"error": "El envío confirmado de Gmail todavía está deshabilitado."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except (InvalidConfirmationError, ToolCatalogError):
            return Response(
                {"error": "Solicitud inválida, vencida o no autorizada."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except GoogleAccountNotLinkedError:
            return Response({"error": "Vincula Google y concede el permiso de envío Gmail."}, status=409)
        except GmailDeliveryUncertainError:
            return Response(
                {"error": "No se pudo confirmar la entrega. Verifica antes de reintentar."},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        if entrega["status"] == "verified":
            return Response({"status": "verified", "request_id": request_id,
                             "external_id": entrega["external_id"]}, status=200)
        return Response(
            {"status": entrega["status"], "request_id": request_id},
            status=status.HTTP_202_ACCEPTED,
        )


    granted_permissions = get_kefa_permissions(request.user)
    try:
        result = execute_confirmed_action(
            request_id,
            user_id,
            granted_permissions=granted_permissions,
        )
    except DispatchDisabledError:
        return Response(
            {"error": "La ejecución en n8n está deshabilitada."},
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    except InvalidConfirmationError:
        return Response(
            {"error": "Solicitud inválida, vencida o no autorizada."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    except (PermissionError, ToolCatalogError):
        return Response(
            {"error": "La acción no está autorizada."},
            status=status.HTTP_403_FORBIDDEN,
        )

    except GoogleAccountNotLinkedError:
        return Response(
            {"error": "Vincula una cuenta de Google antes de ejecutar esta acción."},
            status=status.HTTP_409_CONFLICT,
        )
    except DispatchRejectedError:
        return Response(
            {"error": "Acción rechazada por las validaciones del servidor."},
            status=status.HTTP_403_FORBIDDEN,
        )
    except (N8NClientError, OSError, KeyError, ValueError):
        return Response(
            {"error": "No se pudo confirmar el resultado de n8n."},
            status=status.HTTP_502_BAD_GATEWAY,
        )

    return Response(
        {
            "status": result["status"],
            "request_id": request_id,
            "http_status": result.get("http_status"),
            "response": result.get("response"),
        }
    )
