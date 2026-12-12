from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIRequestFactory

from conversation_history.models import ActionIdempotencyRecord, PendingConfirmation
from google_api.models import GoogleAccount
from google_api.oauth import GMAIL_SEND_SCOPE, GOOGLE_SCOPES
from google_api.views import internal_google_access_token
from orchestrator.confirmation_request import ConfirmationRequest
from orchestrator.confirmation_store import confirmation_store
from orchestrator.gmail_confirmation_dispatch import dispatch_gmail_confirmation, GmailDeliveryUncertainError
from orchestrator.gmail_delivery import claim_gmail_delivery, GmailAuthorizationError
from orchestrator.n8n_dispatch import GoogleAccountNotLinkedError


@patch.dict("os.environ", {"KEFA_N8N_EXECUTION_ENABLED": "true", "KEFA_GMAIL_SEND_EXECUTION_ENABLED": "true", "N8N_GMAIL_WEBHOOK_URL": "https://example.invalid/gmail", "N8N_BASIC_AUTH_USER": "test", "N8N_BASIC_AUTH_PASSWORD_FILE": "unused-test"})
class GmailAuthorizedDeliveryTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="gmail-delivery", email="delivery@example.invalid")
        self.user.user_permissions.add(Permission.objects.get(content_type__app_label="users", codename="kefa_gmail_send"))
        self.account = GoogleAccount.objects.create(user=self.user, google_subject="subject-1", email="linked@example.invalid", refresh_token_encrypted="not-used", scopes=[GMAIL_SEND_SCOPE])
        self.uid = str(self.user.pk)
        self.params = {"to": "test@example.invalid", "subject": "Prueba", "body": "Hola"}
        self.request = ConfirmationRequest(request_id=str(uuid4()), tool_name="gmail.send_email", parameters=self.params, risk_level="high", message="Confirmar")
        confirmation_store.save(self.request, user_id=self.uid)
        self.rid = self.request.request_id

    def dispatch(self):
        return dispatch_gmail_confirmation(self.rid, self.uid, granted_permissions=["gmail:send"])

    def token_request(self, **changes):
        data = {"tool": "gmail.send_email", "user_id": self.uid, "request_id": self.rid, "parameters": self.params}
        data.update(changes)
        return internal_google_access_token(APIRequestFactory().post("/api/google/internal/access-token/", data, format="json"))

    @patch("google_api.views._valid_n8n_authorization", return_value=True)
    @patch("google_api.views.issue_access_token")
    def test_pending_cannot_issue_token(self, issue, auth):
        self.assertEqual(self.token_request().status_code, 403)
        issue.assert_not_called()

    @patch("google_api.views._valid_n8n_authorization", return_value=False)
    @patch("google_api.views.issue_access_token")
    def test_missing_service_auth(self, issue, auth):
        self.assertEqual(self.token_request().status_code, 401)
        issue.assert_not_called()

    @patch("tool_catalog.n8n_client.execute_n8n_tool")
    def test_missing_scope_preserves_pending(self, send):
        self.account.scopes = []
        self.account.save(update_fields=["scopes"])
        with self.assertRaises(GoogleAccountNotLinkedError):
            self.dispatch()
        self.assertIsNotNone(confirmation_store.get_for_user(self.rid, self.uid))
        send.assert_not_called()

    @patch("google_api.views._valid_n8n_authorization", return_value=True)
    @patch("google_api.views.issue_access_token")
    @patch("tool_catalog.n8n_client.execute_n8n_tool")
    def test_exact_payload_claim_once_and_verify(self, send, issue, auth):
        issue.return_value = ("fake-token", 3600, self.account)
        def fake_workflow(payload, *, user_id, request_id):
            self.assertEqual(user_id, self.uid)
            self.assertEqual(request_id, self.rid)
            self.assertEqual(payload["parameters"], self.params)
            self.assertEqual(self.token_request(parameters={**self.params, "body": "alterado"}).status_code, 403)
            self.assertEqual(self.token_request(user_id="999999").status_code, 403)
            granted = self.token_request()
            self.assertEqual(granted.status_code, 200)
            self.assertIs(granted.data["gmail_authorized"], True)
            self.assertEqual(granted.data["parameters"], self.params)
            self.assertEqual(self.token_request().status_code, 403)
            return {"status": "accepted", "response": {"ok": True, "email": {"id": "message-id"}}}
        send.side_effect = fake_workflow
        self.assertEqual(self.dispatch(), {"status": "verified", "external_id": "message-id"})
        issue.assert_called_once_with(self.uid, required_scope=GMAIL_SEND_SCOPE, expected_subject="subject-1")
        self.assertEqual(ActionIdempotencyRecord.objects.get(user=self.user).status, "verified")
        from orchestrator.confirmed_action import InvalidConfirmationError
        with self.assertRaises(InvalidConfirmationError):
            self.dispatch()
        send.assert_called_once()

    @patch("tool_catalog.n8n_client.execute_n8n_tool", side_effect=TimeoutError)
    def test_timeout_blocks_claim_and_replay(self, send):
        with self.assertRaises(GmailDeliveryUncertainError):
            self.dispatch()
        with self.assertRaises(GmailAuthorizationError):
            claim_gmail_delivery(self.rid, self.uid, self.params)
        self.assertEqual(ActionIdempotencyRecord.objects.get(user=self.user).status, "unknown")
        send.assert_called_once()

    @patch("tool_catalog.n8n_client.execute_n8n_tool", return_value={"status": "accepted", "response": {"ok": True, "email": {"id": "fake-id"}}})
    def test_success_without_claim_is_not_verified(self, send):
        with self.assertRaises(GmailDeliveryUncertainError):
            self.dispatch()
        self.assertEqual(ActionIdempotencyRecord.objects.get(user=self.user).status, "unknown")

    @patch("tool_catalog.n8n_client.execute_n8n_tool")
    def test_changed_account_rejected(self, send):
        def fake_workflow(*args, **kwargs):
            self.account.google_subject = "new-subject"
            self.account.save(update_fields=["google_subject"])
            with self.assertRaises(GmailAuthorizationError):
                claim_gmail_delivery(self.rid, self.uid, self.params)
            raise TimeoutError()
        send.side_effect = fake_workflow
        with self.assertRaises(GmailDeliveryUncertainError):
            self.dispatch()

    @patch("google_api.oauth.encrypt_secret", return_value="encrypted")
    @patch("google_api.oauth._configuration", return_value=("client", "secret", "https://example.invalid/callback"))
    def test_oauth_preserves_kevin_gmail_scopes(self, config, encrypt):
        from urllib.parse import urlparse, parse_qs
        from google_api.oauth import create_authorization_url
        def scopes(user):
            return parse_qs(urlparse(create_authorization_url(user)).query)["scope"][0].split()
        self.assertIn(GMAIL_SEND_SCOPE, scopes(self.user))
        other = get_user_model().objects.create_user(username="gmail-no-permission", email="other@example.invalid")
        self.assertIn(GMAIL_SEND_SCOPE, scopes(other))
        self.assertIn("https://www.googleapis.com/auth/gmail.readonly", scopes(other))
        from orchestrator.user_permissions import get_kefa_permissions
        self.assertNotIn("gmail:send", get_kefa_permissions(other))

    @patch("tool_catalog.n8n_client.execute_n8n_tool")
    def test_disabled_preserves_pending(self, send):
        from orchestrator.n8n_dispatch import DispatchDisabledError
        with patch.dict("os.environ", {"KEFA_GMAIL_SEND_EXECUTION_ENABLED": "false"}):
            with self.assertRaises(DispatchDisabledError):
                self.dispatch()
        self.assertIsNotNone(confirmation_store.get_for_user(self.rid, self.uid))
        send.assert_not_called()

    @patch("orchestrator.n8n_dispatch.execute_n8n_tool")
    def test_generic_dispatch_never_sends_gmail(self, send):
        from orchestrator.n8n_dispatch import dispatch_confirmed_call, DispatchRejectedError
        with self.assertRaises(DispatchRejectedError):
            dispatch_confirmed_call({"tool": "gmail.send_email", "parameters": self.params},
                                    granted_permissions=["gmail:send"], user_id=self.uid)
        send.assert_not_called()
        self.assertIsNotNone(confirmation_store.get_for_user(self.rid, self.uid))

    @patch("google_api.views._valid_n8n_authorization", return_value=True)
    @patch("google_api.views.issue_access_token")
    def test_missing_request_id_denies_send_token(self, issue, auth):
        self.assertEqual(self.token_request(request_id=None).status_code, 403)
        issue.assert_not_called()

    @patch("tool_catalog.n8n_client.urlopen")
    def test_transport_rejects_send_without_request_id(self, open_url):
        from tool_catalog.n8n_client import execute_n8n_tool
        with self.assertRaises(ValueError):
            execute_n8n_tool({"tool": "gmail.send_email", "parameters": self.params,
                              "execution": {"method": "n8n"}}, user_id=self.uid)
        open_url.assert_not_called()

    @patch("pathlib.Path.read_text", return_value="test-secret")
    @patch("tool_catalog.n8n_client.urlopen")
    def test_transport_carries_request_id(self, open_url, read_secret):
        import json
        from tool_catalog.n8n_client import execute_n8n_tool
        response = open_url.return_value.__enter__.return_value
        response.status = 200
        response.read.return_value = b'{"ok":true}'
        execute_n8n_tool({"tool": "gmail.send_email", "parameters": self.params,
                          "execution": {"method": "n8n"}}, user_id=self.uid, request_id=self.rid)
        outbound = json.loads(open_url.call_args.args[0].data)
        self.assertEqual(outbound, {"tool": "gmail.send_email", "parameters": self.params,
                                   "user_id": self.uid, "request_id": self.rid})
        open_url.assert_called_once()

    @patch("orchestrator.gmail_confirmation_dispatch.dispatch_gmail_confirmation")
    def test_shared_confirmation_routes_to_gmail(self, dispatch):
        from orchestrator.confirmed_action import execute_confirmed_action
        dispatch.return_value = {"status": "verified", "external_id": "message-id"}
        result = execute_confirmed_action(self.rid, self.uid, granted_permissions=["gmail:send"])
        self.assertEqual(result["external_id"], "message-id")
        dispatch.assert_called_once_with(self.rid, self.uid, granted_permissions=["gmail:send"])
