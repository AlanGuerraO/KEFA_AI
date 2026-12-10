"""Pruebas HTTP con ejecutor simulado; nunca se contacta Gmail ni n8n."""
from unittest.mock import Mock, patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIRequestFactory, force_authenticate

from ai_api.views import confirmar_accion
from orchestrator.confirmation_request import ConfirmationRequest
from orchestrator.confirmation_store import confirmation_store
from tool_catalog.errors import ValidationError
from tool_catalog.registry import prepare_tool_call
from google_api.models import GoogleAccount


class GmailConfirmationEndpointTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.user = User.objects.create_user(
            username="gmail-confirmation-user", email="gmail-confirmation@example.invalid",
        )
        cls.other_user = User.objects.create_user(
            username="gmail-other-user", email="gmail-other@example.invalid",
        )

    def setUp(self):
        self.factory = APIRequestFactory()
        self.params = {"to": "test@example.invalid", "subject": "Prueba", "body": "Hola"}
        self.pending = self.make_request()
        self.sender = Mock(return_value={"status": "accepted", "response": "interno"})
        self.permissions = self.start_patch("ai_api.views.get_kefa_permissions", return_value=["gmail:send"])
        self.enabled = self.start_patch("orchestrator.gmail_confirmation_dispatch.is_dispatch_enabled", return_value=True)
        self.adapter = self.start_patch("orchestrator.gmail_confirmation_dispatch.get_gmail_sender", return_value=self.sender)
        self.prepare = self.start_patch("orchestrator.confirmed_action.prepare_tool_call", side_effect=self.prepare_fake)

    def start_patch(self, target, **kwargs):
        patcher = patch(target, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def make_request(self, tool="gmail.send_email", parameters=None):
        pending = ConfirmationRequest(request_id=str(uuid4()), tool_name=tool,
                                      parameters=(self.params if parameters is None else parameters).copy(),
                                      risk_level="high", message="Confirmar")
        confirmation_store.save(pending, user_id=str(self.user.pk))
        # TestCase revierte las filas al terminar cada prueba.
        return pending

    @staticmethod
    def prepare_fake(tool, params, **kwargs):
        return {"tool": tool, "parameters": params, "execution": {"method": "n8n"}}

    def post(self, response="confirmar", user=None, pending=None, **extra):
        pending = pending or self.pending
        data = {"request_id": pending.request_id, "respuesta": response, **extra}
        request = self.factory.post("/api/ai/confirmar-accion/", data, format="json")
        force_authenticate(request, user=self.user if user is None else user)
        return confirmar_accion(request)

    def test_accepts_once_and_ignores_client_fields(self):
        result = self.post(user_id="999", granted_permissions=["admin:all"],
                           confirmed=True, parameters={"to": "other@example.invalid"})
        self.assertEqual(result.status_code, 202)
        self.assertEqual(result.data, {"status": "accepted", "request_id": self.pending.request_id})
        self.prepare.assert_called_once_with("gmail.send_email", self.params,
                                             granted_permissions=["gmail:send"], confirmed=True)
        self.sender.assert_called_once_with(user_id=str(self.user.pk), request_id=self.pending.request_id,
                                            payload=self.prepare_fake("gmail.send_email", self.params))
        self.assertEqual(self.post().status_code, 400)
        self.assertEqual(self.sender.call_count, 1)

    def test_wrong_user(self):
        other = self.other_user
        self.assertEqual(self.post(user=other).status_code, 400)
        self.assertEqual(self.post("cancelar", user=other).status_code, 400)
        self.assertIsNotNone(confirmation_store.get(self.pending.request_id))
        self.sender.assert_not_called()
        self.prepare.assert_not_called()

    def test_cancel(self):
        self.assertEqual(self.post("cancelar").data["status"], "cancelled")
        self.assertEqual(self.post().status_code, 400)
        self.sender.assert_not_called()

    def test_permission_from_server(self):
        self.permissions.return_value = []
        self.assertEqual(self.post(granted_permissions=["gmail:send"]).status_code, 403)
        self.assertIsNotNone(confirmation_store.get(self.pending.request_id))
        self.sender.assert_not_called()

    def test_disabled_preserves_request(self):
        self.enabled.return_value = False
        self.assertEqual(self.post().status_code, 503)
        self.assertIsNotNone(confirmation_store.get(self.pending.request_id))
        self.prepare.assert_not_called()
        self.sender.assert_not_called()

    def test_no_adapter_preserves_request(self):
        self.adapter.return_value = None
        self.assertEqual(self.post().status_code, 503)
        self.assertIsNotNone(confirmation_store.get(self.pending.request_id))
        self.prepare.assert_not_called()
        self.sender.assert_not_called()

    def test_catalog_rejection_preserves_request(self):
        self.prepare.side_effect = ValidationError("invalid")
        self.assertEqual(self.post().status_code, 400)
        self.assertIsNotNone(confirmation_store.get(self.pending.request_id))
        self.sender.assert_not_called()

    def test_uncertain_delivery_not_repeated(self):
        self.sender.side_effect = TimeoutError("interno")
        self.assertEqual(self.post().status_code, 502)
        self.assertEqual(self.post().status_code, 400)
        self.sender.assert_called_once()

    def test_other_sensitive_tool_stays_disabled(self):
        other = self.make_request("calendar.delete_event", {"event_id": "event-test"})
        with patch("orchestrator.n8n_dispatch.is_dispatch_enabled", return_value=False), \
                patch("orchestrator.n8n_dispatch.execute_n8n_tool") as execute:
            self.assertEqual(self.post(pending=other).status_code, 503)
            execute.assert_not_called()
        self.assertIsNotNone(confirmation_store.get(other.request_id))
        self.sender.assert_not_called()
        self.prepare.assert_not_called()

    def test_gmail_permission_does_not_authorize_calendar(self):
        other = self.make_request("calendar.delete_event", {"event_id": "event-test"})
        GoogleAccount.objects.create(
            user=self.user, google_subject="gmail-test-google-subject",
            email="gmail-test-google@example.invalid",
            refresh_token_encrypted="test-ciphertext", scopes=[],
        )
        # Usar el catalogo real para comprobar la separacion de permisos.
        self.prepare.side_effect = prepare_tool_call
        with patch("orchestrator.n8n_dispatch.is_dispatch_enabled", return_value=True), \
                patch("orchestrator.n8n_dispatch.execute_n8n_tool") as execute:
            self.assertEqual(self.post(pending=other).status_code, 403)
            execute.assert_not_called()
        self.assertIsNotNone(confirmation_store.get(other.request_id))
        self.sender.assert_not_called()

    def test_ambiguous_response_does_not_execute(self):
        self.assertEqual(self.post("sí").status_code, 400)
        self.sender.assert_not_called()

    def test_unauthenticated(self):
        request = self.factory.post("/api/ai/confirmar-accion/", {
            "request_id": self.pending.request_id, "respuesta": "confirmar",
        }, format="json")
        self.assertIn(confirmar_accion(request).status_code, (401, 403))
        self.sender.assert_not_called()
