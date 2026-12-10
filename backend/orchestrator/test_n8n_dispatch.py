"""KEFA-183: sin red; pruebas con clientes simulados."""
import os
import unittest
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from unittest.mock import patch
from datetime import timedelta
from conversation_history.models import ActionIdempotencyRecord
from google_api.models import GoogleAccount

from orchestrator.n8n_dispatch import (
    DispatchDisabledError,
    DispatchRejectedError,
    GoogleAccountNotLinkedError,
    dispatch_prepared_call,
    dispatch_confirmed_call,
)


class N8NDispatchTests(TestCase):

    def setUp(self):
        self.call = {
            "tool": "tasks.create",
            "parameters": {"title": "Comprar materiales"},
            "execution": {"method": "n8n"},
        }
        self.user = get_user_model().objects.create_user(
            username="n8n-dispatch-user",
            email="n8n-dispatch@example.com",
            password="PasswordPrueba123!",
        )
        GoogleAccount.objects.create(
            user=self.user,
            google_subject="google-subject-123",
            email="google@example.com",
            refresh_token_encrypted="test-ciphertext",
            scopes=[],
        )

        self.flag = patch.dict(
            os.environ,
            {"KEFA_N8N_EXECUTION_ENABLED": "true"},
        )
        self.flag.start()
        self.addCleanup(self.flag.stop)

    def dispatch(self, prepared_call, **kwargs):
        user = kwargs.pop("user", self.user)
        return dispatch_prepared_call(
            prepared_call,
            user_id=str(user.pk),
            **kwargs,
        )

    @patch("orchestrator.n8n_dispatch.execute_n8n_tool")
    def test_accepts_valid_tool_with_permissions(self, sender):
        response_body = {
            "message": "Workflow was started",
            "executionId": "12345",
        }

        sender.return_value = {
            "status": "accepted",
            "http_status": 200,
            "response": response_body,
        }

        result = self.dispatch(
            self.call,
            granted_permissions=["tasks:write"],
        )

        self.assertEqual(
            result,
            {
                "status": "accepted",
                "http_status": 200,
                "response": response_body,
                "external_id": None,
            },
        )

        sender.assert_called_once()

    @patch("orchestrator.n8n_dispatch.execute_n8n_tool")
    def test_returns_real_google_task_id_as_verified(self, sender):
        sender.return_value = {
            "status": "accepted",
            "http_status": 200,
            "response": {"id": "google-task-456", "title": "Comprar"},
        }

        result = self.dispatch(
            self.call,
            granted_permissions=["tasks:write"],
        )

        self.assertEqual(result["status"], "verified")
        self.assertEqual(result["external_id"], "google-task-456")

    @patch("orchestrator.n8n_dispatch.execute_n8n_tool")
    def test_returns_real_calendar_event_id_from_nested_response(self, sender):
        sender.return_value = {
            "status": "accepted",
            "http_status": 200,
            "response": {"data": [{"event_id": "google-event-789"}]},
        }
        self.call = {
            "tool": "calendar.create_event",
            "parameters": {
                "title": "Reunión",
                "start": "2026-12-10T10:00:00-06:00",
                "end": "2026-12-10T11:00:00-06:00",
            },
        }

        result = self.dispatch(
            self.call,
            granted_permissions=["calendar:write"],
        )

        self.assertEqual(result["status"], "verified")
        self.assertEqual(result["external_id"], "google-event-789")

    @patch("orchestrator.n8n_dispatch.execute_n8n_tool")
    def test_execution_id_is_not_mistaken_for_google_resource_id(self, sender):
        sender.return_value = {
            "status": "accepted",
            "http_status": 200,
            "response": {"message": "Workflow was started", "executionId": "n8n-123"},
        }

        result = self.dispatch(
            self.call,
            granted_permissions=["tasks:write"],
        )

        self.assertEqual(result["status"], "accepted")
        self.assertIsNone(result["external_id"])

    @patch("orchestrator.n8n_dispatch.execute_n8n_tool")
    def test_rejects_missing_permissions(self, sender):
        with self.assertRaises(DispatchRejectedError):
            self.dispatch(
                self.call,
                granted_permissions=[],
            )

        sender.assert_not_called()

    @patch("orchestrator.n8n_dispatch.execute_n8n_tool")
    def test_rejects_invalid_parameters(self, sender):
        self.call["parameters"] = {"title": "   "}

        with self.assertRaises(DispatchRejectedError):
            self.dispatch(
                self.call,
                granted_permissions=["tasks:write"],
            )

        sender.assert_not_called()

    @patch("orchestrator.n8n_dispatch.execute_n8n_tool")
    def test_rejects_sensitive_tool_even_with_permission(self, sender):
        self.call = {
            "tool": "tasks.delete",
            "parameters": {"task_id": "123"},
        }

        with self.assertRaises(DispatchRejectedError):
            self.dispatch(
                self.call,
                granted_permissions=["tasks:write"],
            )

        sender.assert_not_called()

    @patch("orchestrator.n8n_dispatch.execute_n8n_tool")
    def test_rejects_unknown_tool(self, sender):
        with self.assertRaises(DispatchRejectedError):
            self.dispatch(
                {
                    "tool": "shell.run",
                    "parameters": {},
                },
                granted_permissions=["tasks:write"],
            )

        sender.assert_not_called()

    @patch("orchestrator.n8n_dispatch.execute_n8n_tool")
    def test_rebuilds_execution_metadata_from_catalog(self, sender):
        sender.return_value = {
            "status": "accepted",
            "http_status": 202,
            "response": {"message": "Workflow was started"},
        }

        self.call["execution"] = {
            "method": "shell",
            "command": "unsafe",
        }

        self.dispatch(
            self.call,
            granted_permissions=["tasks:write"],
        )

        forwarded = sender.call_args.args[0]

        self.assertEqual(
            forwarded["execution"]["method"],
            "n8n",
        )
        self.assertNotIn(
            "command",
            forwarded["execution"],
        )

    @patch("orchestrator.n8n_dispatch.execute_n8n_tool")
    def test_disabled_by_default_or_flag_false(self, sender):
        with patch.dict(
            os.environ,
            {"KEFA_N8N_EXECUTION_ENABLED": "false"},
        ):
            with self.assertRaises(DispatchDisabledError):
                self.dispatch(
                    self.call,
                    granted_permissions=["tasks:write"],
                )

        sender.assert_not_called()

    @patch("orchestrator.n8n_dispatch.execute_n8n_tool")
    def test_unconfirmed_response_is_not_success(self, sender):
        sender.return_value = {"status": "failed"}

        with self.assertRaises(DispatchRejectedError):
            self.dispatch(
                self.call,
                granted_permissions=["tasks:write"],
            )

    @patch("orchestrator.n8n_dispatch.execute_n8n_tool")
    def test_identical_create_is_returned_without_second_n8n_call(self, sender):
        sender.return_value = {
            "status": "accepted",
            "http_status": 200,
            "response": {"id": "google-task-deduped", "title": "Comprar materiales"},
        }

        first = self.dispatch(self.call, granted_permissions=["tasks:write"])
        second = self.dispatch(self.call, granted_permissions=["tasks:write"])

        self.assertEqual(first["status"], "verified")
        self.assertEqual(second["external_id"], "google-task-deduped")
        self.assertTrue(second["duplicate"])
        sender.assert_called_once()

    @patch("orchestrator.n8n_dispatch.execute_n8n_tool", side_effect=TimeoutError("unknown outcome"))
    def test_uncertain_create_is_not_retried(self, sender):
        with self.assertRaises(TimeoutError):
            self.dispatch(self.call, granted_permissions=["tasks:write"])

        with self.assertRaises(DispatchRejectedError):
            self.dispatch(self.call, granted_permissions=["tasks:write"])

        sender.assert_called_once()

    @patch("orchestrator.n8n_dispatch.execute_n8n_tool")
    def test_same_create_can_be_requested_again_after_dedupe_window(self, sender):
        sender.side_effect = [
            {
                "status": "accepted",
                "http_status": 200,
                "response": {"id": "task-first"},
            },
            {
                "status": "accepted",
                "http_status": 200,
                "response": {"id": "task-second"},
            },
        ]
        self.dispatch(self.call, granted_permissions=["tasks:write"])
        fingerprint = ActionIdempotencyRecord.objects.get(user=self.user).fingerprint
        ActionIdempotencyRecord.objects.filter(
            user=self.user,
            fingerprint=fingerprint,
        ).update(dedupe_until=timezone.now() - timedelta(seconds=1))

        result = self.dispatch(self.call, granted_permissions=["tasks:write"])

        self.assertEqual(result["external_id"], "task-second")
        self.assertNotIn("duplicate", result)
        self.assertEqual(sender.call_count, 2)

    @patch("orchestrator.n8n_dispatch.execute_n8n_tool")
    def test_same_create_from_different_kefta_user_is_not_deduped(self, sender):
        sender.return_value = {
            "status": "accepted",
            "http_status": 200,
            "response": {"id": "user-two-task"},
        }
        other_user = get_user_model().objects.create_user(
            username="n8n-dispatch-other-user",
            email="n8n-dispatch-other@example.com",
            password="PasswordPrueba123!",
        )
        GoogleAccount.objects.create(
            user=other_user,
            google_subject="google-subject-other",
            email="other-google@example.com",
            refresh_token_encrypted="test-ciphertext",
            scopes=[],
        )
        self.dispatch(self.call, granted_permissions=["tasks:write"])
        result = self.dispatch(
            self.call,
            user=other_user,
            granted_permissions=["tasks:write"],
        )

        self.assertNotIn("duplicate", result)
        self.assertEqual(sender.call_count, 2)

    @patch("orchestrator.n8n_dispatch.execute_n8n_tool")
    def test_google_create_rejects_unlinked_user(self, sender):
        GoogleAccount.objects.filter(user=self.user).delete()

        with self.assertRaises(GoogleAccountNotLinkedError):
            self.dispatch(self.call, granted_permissions=["tasks:write"])

        sender.assert_not_called()


    @patch("orchestrator.n8n_dispatch.execute_n8n_tool")
    def test_gmail_cannot_bypass_dedicated_confirmation_dispatch(self, sender):
        call = {
            "tool": "gmail.send_email",
            "parameters": {"to": "test@example.invalid", "subject": "Test", "body": "Test"},
        }
        for dispatch in (dispatch_prepared_call, dispatch_confirmed_call):
            with self.assertRaises(DispatchRejectedError):
                dispatch(call, granted_permissions=["gmail:send"], user_id=str(self.user.pk))
        sender.assert_not_called()


if __name__ == "__main__":
    unittest.main()
