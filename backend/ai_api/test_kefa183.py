
"""KEFA-183: pruebas de autorización y puerta de ejecución HTTP."""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from rest_framework.test import APIRequestFactory, force_authenticate

from orchestrator.decision_flow import DecisionType, OrchestratorDecision
from ai_api.models import ToolExecution
from ai_api.views import tool_calling

User = get_user_model()


class KEFA183EndpointTests(TestCase):

    def setUp(self):
        self.factory = APIRequestFactory()
        self.user = User.objects.create_user(
            username="kefa183_test",
            email="kefa183_test@example.com",
            password="Test-Secure-9472!",
        )

        permission = Permission.objects.get(
            content_type__app_label="users",
            codename="kefa_tasks_write",
        )
        self.user.user_permissions.add(permission)

    def post(self, data):
        request = self.factory.post(
            "/api/ai/tool-calling/",
            data,
            format="json",
        )
        force_authenticate(request, user=self.user)
        return tool_calling(request)

    @patch("ai_api.views.dispatch_prepared_call")
    @patch("ai_api.views.is_dispatch_enabled", return_value=False)
    @patch("ai_api.views.ToolCallingBridge")
    def test_disabled_allows_questions_but_not_actions(
        self, bridge, enabled, sender
    ):
        bridge.return_value.procesar.return_value = [{
            "decision": OrchestratorDecision(
                DecisionType.RESPOND,
                reason="Hola",
            ),
            "status": "response",
            "message": "Hola",
        }]

        response = self.post({
            "mensaje": "¿Cómo puedo organizarme?",
            "ejecutar": True,
        })

        self.assertEqual(response.status_code, 200)
        sender.assert_not_called()

        bridge.return_value.procesar.return_value = [{
            "decision": OrchestratorDecision(
                DecisionType.EXECUTE,
                "tasks.create",
            ),
            "status": "prepared",
            "payload": {"tool": "tasks.create"},
        }]

        response = self.post({
            "mensaje": "Crea tarea",
            "ejecutar": True,
        })

        self.assertEqual(response.status_code, 503)
        sender.assert_not_called()

    @patch("ai_api.views.dispatch_prepared_call")
    @patch("ai_api.views.is_dispatch_enabled", return_value=True)
    @patch("ai_api.views.ToolCallingBridge")
    def test_ambiguous_user_message_does_not_trigger_n8n(
        self, bridge, enabled, sender
    ):
        bridge.return_value.procesar.return_value = [{
            "decision": OrchestratorDecision(
                DecisionType.EXECUTE,
                "calendar.create_event",
            ),
            "status": "prepared",
            "payload": {"tool": "calendar.create_event"},
        }]

        response = self.post({
            "mensaje": "Tengo que estudiar mañana",
            "ejecutar": True,
        })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["resultados"][0]["decision"],
            "respond",
        )
        sender.assert_not_called()

    @patch("ai_api.views.dispatch_prepared_call")
    @patch("ai_api.views.is_dispatch_enabled", return_value=True)
    @patch("ai_api.views.ToolCallingBridge")
    def test_confused_task_and_event_stays_in_chat(
        self, bridge, enabled, sender
    ):
        bridge.return_value.procesar.return_value = [{
            "decision": OrchestratorDecision(
                DecisionType.EXECUTE,
                "calendar.create_event",
            ),
            "status": "prepared",
            "payload": {"tool": "calendar.create_event"},
        }]

        response = self.post({
            "mensaje": "Crea una tarea llamada examen",
            "ejecutar": True,
        })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["resultados"][0]["decision"],
            "respond",
        )
        sender.assert_not_called()

    @patch("ai_api.views.dispatch_prepared_call")
    @patch("ai_api.views.is_dispatch_enabled", return_value=True)
    @patch("ai_api.views.ToolCallingBridge")
    def test_explicit_execution_uses_server_permissions(
        self, bridge, enabled, sender
    ):
        bridge.return_value.procesar.return_value = [{
            "decision": OrchestratorDecision(
                DecisionType.EXECUTE,
                "tasks.create",
            ),
            "status": "prepared",
            "payload": {
                "tool": "tasks.create",
                "parameters": {"title": "Compra"},
            },
        }]

        sender.return_value = {
            "status": "accepted",
            "http_status": 200,
        }

        response = self.post({
            "mensaje": "Crea tarea",
            "ejecutar": True,
            "granted_permissions": ["admin:all"],
            "confirmed": True,
        })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["resultados"][0]["status"],
            "accepted",
        )

        # Verifica la persistencia de la ejecución.
        ejecucion = ToolExecution.objects.get(user=self.user)

        self.assertEqual(ejecucion.tool_name, "tasks.create")
        self.assertEqual(ejecucion.parameters, {"title": "Compra"})
        self.assertEqual(ejecucion.status, "accepted")
        self.assertEqual(ejecucion.http_status, 200)
        self.assertEqual(
            str(ejecucion.conversation_id),
            response.data["conversation_id"],
        )
        self.assertIsNotNone(ejecucion.finished_at)

        sender.assert_called_once_with(
            bridge.return_value.procesar.return_value[0]["payload"],
            user_id=str(self.user.pk),
            granted_permissions=["tasks:write"],
        )

        bridge.return_value.procesar.assert_called_once_with(
            "Crea tarea",
            granted_permissions=["tasks:write"],
            confirmed=False,
            user_id=str(self.user.pk),
            history=[],
        )

    @patch("ai_api.views.dispatch_prepared_call")
    @patch("ai_api.views.is_dispatch_enabled", return_value=True)
    @patch("ai_api.views.ToolCallingBridge")
    def test_registra_error_de_n8n(
        self, bridge, enabled, sender
    ):
        from tool_catalog.n8n_client import N8NClientError

        bridge.return_value.procesar.return_value = [{
            "decision": OrchestratorDecision(
                DecisionType.EXECUTE,
                "tasks.create",
            ),
            "status": "prepared",
            "payload": {
                "tool": "tasks.create",
                "parameters": {"title": "Compra"},
            },
        }]

        sender.side_effect = N8NClientError(
            "Error de conexión con n8n"
        )

        response = self.post({
            "mensaje": "Crea tarea",
            "ejecutar": True,
        })

        self.assertEqual(response.status_code, 502)

        ejecucion = ToolExecution.objects.get(user=self.user)

        self.assertEqual(ejecucion.tool_name, "tasks.create")
        self.assertEqual(ejecucion.parameters, {"title": "Compra"})
        self.assertEqual(ejecucion.status, "error")
        self.assertEqual(
            ejecucion.error_message,
            "Error de conexión con n8n",
        )
        self.assertIsNotNone(ejecucion.finished_at)
        self.assertIsNotNone(ejecucion.conversation_id)

    @patch("ai_api.views.dispatch_prepared_call")
    @patch("ai_api.views.is_dispatch_enabled", return_value=True)
    @patch("ai_api.views.ToolCallingBridge")
    def test_multiple_calls_do_not_execute(
        self, bridge, enabled, sender
    ):
        one = {
            "decision": OrchestratorDecision(
                DecisionType.EXECUTE,
                "tasks.create",
            ),
            "status": "prepared",
            "payload": {"tool": "tasks.create"},
        }

        bridge.return_value.procesar.return_value = [one, one]

        response = self.post({
            "mensaje": "Dos tareas",
            "ejecutar": True,
        })

        self.assertEqual(response.status_code, 409)
        sender.assert_not_called()

    @patch("ai_api.views.dispatch_prepared_call")
    @patch("ai_api.views.is_dispatch_enabled", return_value=True)
    @patch("ai_api.views.ToolCallingBridge")
    def test_pending_confirmation_does_not_execute(
        self, bridge, enabled, sender
    ):
        bridge.return_value.procesar.return_value = [{
            "decision": OrchestratorDecision(
                DecisionType.REQUEST_CONFIRMATION,
                "tasks.delete",
            ),
            "status": "not_prepared",
            "request_id": "abc",
        }]

        response = self.post({
            "mensaje": "Eliminar tarea",
            "ejecutar": True,
        })

        self.assertEqual(response.status_code, 409)
        sender.assert_not_called()

    @patch("ai_api.views.ToolCallingBridge")
    def test_bad_execute_type(self, bridge):
        response = self.post({
            "mensaje": "Crea tarea",
            "ejecutar": "true",
        })

        self.assertEqual(response.status_code, 400)
        bridge.assert_not_called()
