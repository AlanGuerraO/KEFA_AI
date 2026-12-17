
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import (
    APIClient,
    APIRequestFactory,
    force_authenticate,
)

from ai_api.confirmation_service import ConfirmationRecordError
from orchestrator.decision_flow import (
    DecisionType,
    OrchestratorDecision,
)

User = get_user_model()


class TestToolCallingEndpoint(TestCase):

    def setUp(self):
        self.client = APIClient()
        self.url = "/api/ai/tool-calling/"
        self.confirmacion_url = "/api/ai/confirmar-accion/"

        self.user = User.objects.create_user(
            username="test_views_user",
            email="test_views@example.com",
            password="Test-Secure-9472!",
        )

    def crear_usuario(self):
        return self.user

    def test_requiere_autenticacion(self):
        response = self.client.post(
            self.url,
            {"mensaje": "Crea una tarea"},
            format="json",
        )

        self.assertEqual(response.status_code, 401)

    @patch("ai_api.views.ToolCallingBridge")
    def test_no_procesa_sin_autenticacion(self, bridge_mock):
        response = self.client.post(
            self.url,
            {"mensaje": "Elimina todos mis eventos"},
            format="json",
        )

        self.assertEqual(response.status_code, 401)
        bridge_mock.assert_not_called()

    @patch("ai_api.views.ToolCallingBridge")
    def test_no_acepta_permisos_del_cliente(self, bridge_mock):
        from ai_api.views import tool_calling

        request = APIRequestFactory().post(
            self.url,
            {
                "mensaje": "Crea una tarea",
                "granted_permissions": ["tasks:write"],
                "confirmed": True,
            },
            format="json",
        )

        force_authenticate(request, user=self.crear_usuario())
        bridge_mock.return_value.procesar.return_value = []

        response = tool_calling(request)

        self.assertEqual(response.status_code, 200)

        bridge_mock.return_value.procesar.assert_called_once_with(
            "Crea una tarea",
            granted_permissions=[],
            confirmed=False,
            user_id=str(self.user.pk),
            history=[],
        )

    @patch("ai_api.views.ToolCallingBridge")
    def test_mensaje_vacio(self, bridge_mock):
        from ai_api.views import tool_calling

        request = APIRequestFactory().post(
            self.url,
            {"mensaje": ""},
            format="json",
        )

        force_authenticate(request, user=self.crear_usuario())

        response = tool_calling(request)

        self.assertEqual(response.status_code, 400)
        bridge_mock.assert_not_called()

    @patch("ai_api.views.ToolCallingBridge")
    def test_devuelve_request_id_confirmacion(self, bridge_mock):
        from ai_api.views import tool_calling

        request = APIRequestFactory().post(
            self.url,
            {"mensaje": "Elimina mi evento"},
            format="json",
        )

        force_authenticate(request, user=self.crear_usuario())

        decision = OrchestratorDecision(
            decision=DecisionType.REQUEST_CONFIRMATION,
            tool_name="calendar.delete_event",
            reason="La operación requiere confirmación.",
        )

        bridge_mock.return_value.procesar.return_value = [
            {
                "decision": decision,
                "status": "not_prepared",
                "request_id": "solicitud_prueba_123",
            }
        ]

        response = tool_calling(request)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["resultados"]), 1)

        resultado = response.data["resultados"][0]

        self.assertEqual(
            resultado["decision"],
            "request_confirmation",
        )
        self.assertEqual(
            resultado["tool"],
            "calendar.delete_event",
        )
        self.assertEqual(
            resultado["request_id"],
            "solicitud_prueba_123",
        )
        self.assertEqual(
            resultado["status"],
            "not_prepared",
        )

        bridge_mock.return_value.procesar.assert_called_once_with(
            "Elimina mi evento",
            granted_permissions=[],
            confirmed=False,
            user_id=str(self.user.pk),
            history=[],
        )

    # KEFA-017: PRUEBAS DE CONFIRMACION

    def test_confirmacion_requiere_autenticacion(self):
        response = self.client.post(
            self.confirmacion_url,
            {
                "request_id": "solicitud_prueba_123",
                "respuesta": "confirmar",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 401)

    def test_confirmacion_sin_request_id(self):
        from ai_api.views import confirmar_accion

        request = APIRequestFactory().post(
            self.confirmacion_url,
            {"respuesta": "confirmar"},
            format="json",
        )

        force_authenticate(request, user=self.crear_usuario())

        response = confirmar_accion(request)

        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.data)

    def test_confirmacion_respuesta_invalida(self):
        from ai_api.views import confirmar_accion

        request = APIRequestFactory().post(
            self.confirmacion_url,
            {
                "request_id": "solicitud_prueba_123",
                "respuesta": "ejecutar_sin_confirmacion",
            },
            format="json",
        )

        force_authenticate(request, user=self.crear_usuario())

        response = confirmar_accion(request)

        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.data)

    def test_confirmacion_no_habilita_ejecucion(self):
        from ai_api.views import confirmar_accion

        request = APIRequestFactory().post(
            self.confirmacion_url,
            {
                "request_id": "solicitud_prueba_123",
                "respuesta": "confirmar",
            },
            format="json",
        )

        force_authenticate(request, user=self.crear_usuario())

        response = confirmar_accion(request)

        self.assertEqual(response.status_code, 503)
        self.assertIn("error", response.data)

    # CANCELACION Y RECHAZO: POSTGRESQL COMO FUENTE DE VERDAD

    @patch("ai_api.views.confirmation_store")
    @patch("ai_api.views.close_confirmation_record")
    def test_cancelacion_usuario_correcto(
        self,
        close_mock,
        store_mock,
    ):
        from ai_api.views import confirmar_accion

        close_mock.return_value = True

        request = APIRequestFactory().post(
            self.confirmacion_url,
            {
                "request_id": "solicitud_prueba_123",
                "respuesta": "cancelar",
            },
            format="json",
        )

        force_authenticate(request, user=self.crear_usuario())

        response = confirmar_accion(request)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "cancelled")

        close_mock.assert_called_once_with(
            "solicitud_prueba_123",
            self.user,
            "cancelled",
        )

        store_mock.get.assert_not_called()
        store_mock.consume.assert_not_called()

    @patch("ai_api.views.confirmation_store")
    @patch("ai_api.views.close_confirmation_record")
    def test_cancelacion_usuario_incorrecto(
        self,
        close_mock,
        store_mock,
    ):
        from ai_api.views import confirmar_accion

        close_mock.side_effect = ConfirmationRecordError(
            "La confirmación no existe o no pertenece al usuario."
        )

        request = APIRequestFactory().post(
            self.confirmacion_url,
            {
                "request_id": "solicitud_prueba_123",
                "respuesta": "cancelar",
            },
            format="json",
        )

        force_authenticate(request, user=self.crear_usuario())

        response = confirmar_accion(request)

        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.data)

        close_mock.assert_called_once_with(
            "solicitud_prueba_123",
            self.user,
            "cancelled",
        )

        store_mock.get.assert_not_called()
        store_mock.consume.assert_not_called()

    @patch("ai_api.views.confirmation_store")
    @patch("ai_api.views.close_confirmation_record")
    def test_cancelacion_no_reutilizable(
        self,
        close_mock,
        store_mock,
    ):
        from ai_api.views import confirmar_accion

        close_mock.side_effect = [
            True,
            ConfirmationRecordError(
                "La confirmación ya fue utilizada."
            ),
        ]

        def enviar_cancelacion():
            request = APIRequestFactory().post(
                self.confirmacion_url,
                {
                    "request_id": "solicitud_prueba_123",
                    "respuesta": "cancelar",
                },
                format="json",
            )

            force_authenticate(request, user=self.crear_usuario())

            return confirmar_accion(request)

        primera = enviar_cancelacion()
        segunda = enviar_cancelacion()

        self.assertEqual(primera.status_code, 200)
        self.assertEqual(primera.data["status"], "cancelled")

        self.assertEqual(segunda.status_code, 400)
        self.assertIn("error", segunda.data)

        self.assertEqual(close_mock.call_count, 2)

        store_mock.get.assert_not_called()
        store_mock.consume.assert_not_called()
