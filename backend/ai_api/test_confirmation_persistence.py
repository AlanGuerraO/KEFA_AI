from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIRequestFactory, force_authenticate

from conversation_history.models import PendingConfirmation
from google_api.models import GoogleAccount
from orchestrator.confirmation_request import create_confirmation_request
from orchestrator.confirmation_store import confirmation_store
from ai_api.views import confirmar_accion


User = get_user_model()


class ConfirmationEndpointPersistenceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="api-confirmation-user",
            email="api-confirmation@example.com",
            password="PasswordPrueba123!",
        )
        self.other_user = User.objects.create_user(
            username="api-other-user",
            email="api-other@example.com",
            password="PasswordPrueba123!",
        )
        self.request = create_confirmation_request(
            "calendar.delete_event",
            {"event_id": "event-api-123"},
        )
        confirmation_store.save(self.request, user_id=str(self.user.pk))
        self.factory = APIRequestFactory()

    def post(self, user, request_id, response="confirmar"):
        request = self.factory.post(
            "/api/ai/confirmar-accion/",
            {"request_id": request_id, "respuesta": response},
            format="json",
        )
        force_authenticate(request, user=user)
        return confirmar_accion(request)

    @patch("orchestrator.n8n_dispatch.dispatch_confirmed_call")
    @patch("ai_api.views.get_kefa_permissions", return_value=["calendar:write"])
    @patch("orchestrator.n8n_dispatch.is_dispatch_enabled", return_value=True)
    def test_confirm_executes_once_and_persists_decision(self, enabled, permissions, dispatch):
        GoogleAccount.objects.create(
            user=self.user,
            google_subject="api-google-subject",
            email="api-google@example.com",
            refresh_token_encrypted="ciphertext",
            scopes=[],
        )
        dispatch.return_value = {
            "status": "accepted",
            "http_status": 200,
            "response": {"message": "Workflow was started"},
        }

        response = self.post(self.user, self.request.request_id)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "accepted")
        self.assertEqual(
            PendingConfirmation.objects.get(pk=self.request.request_id).status,
            PendingConfirmation.Status.CONFIRMED,
        )
        dispatch.assert_called_once()

        repeated = self.post(self.user, self.request.request_id)
        self.assertEqual(repeated.status_code, 400)
        dispatch.assert_called_once()

    @patch("orchestrator.n8n_dispatch.dispatch_confirmed_call")
    @patch("ai_api.views.get_kefa_permissions", return_value=["calendar:write"])
    @patch("orchestrator.n8n_dispatch.is_dispatch_enabled", return_value=True)
    def test_confirmation_is_bound_to_authenticated_user(self, enabled, permissions, dispatch):
        response = self.post(self.other_user, self.request.request_id)

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            PendingConfirmation.objects.get(pk=self.request.request_id).status,
            PendingConfirmation.Status.PENDING,
        )
        dispatch.assert_not_called()

    @patch("orchestrator.n8n_dispatch.is_dispatch_enabled", return_value=False)
    def test_disabled_dispatch_does_not_consume_confirmation(self, enabled):
        response = self.post(self.user, self.request.request_id)

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            PendingConfirmation.objects.get(pk=self.request.request_id).status,
            PendingConfirmation.Status.PENDING,
        )

    @patch("orchestrator.n8n_dispatch.dispatch_confirmed_call")
    @patch("ai_api.views.get_kefa_permissions", return_value=["calendar:write"])
    @patch("orchestrator.n8n_dispatch.is_dispatch_enabled", return_value=True)
    def test_confirmation_stays_pending_until_google_account_is_linked(
        self,
        enabled,
        permissions,
        dispatch,
    ):
        response = self.post(self.user, self.request.request_id)

        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            PendingConfirmation.objects.get(pk=self.request.request_id).status,
            PendingConfirmation.Status.PENDING,
        )
        dispatch.assert_not_called()
