
"""KEFA-183: sin red; pruebas con clientes simulados."""
import os
import unittest
from unittest.mock import patch

from orchestrator.n8n_dispatch import (
    DispatchDisabledError,
    DispatchRejectedError,
    dispatch_prepared_call,
)


class N8NDispatchTests(unittest.TestCase):

    def setUp(self):
        self.call = {
            "tool": "tasks.create",
            "parameters": {"title": "Comprar materiales"},
            "execution": {"method": "n8n"},
        }

        self.flag = patch.dict(
            os.environ,
            {"KEFA_N8N_EXECUTION_ENABLED": "true"},
        )
        self.flag.start()
        self.addCleanup(self.flag.stop)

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

        result = dispatch_prepared_call(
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

        result = dispatch_prepared_call(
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

        result = dispatch_prepared_call(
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

        result = dispatch_prepared_call(
            self.call,
            granted_permissions=["tasks:write"],
        )

        self.assertEqual(result["status"], "accepted")
        self.assertIsNone(result["external_id"])

    @patch("orchestrator.n8n_dispatch.execute_n8n_tool")
    def test_rejects_missing_permissions(self, sender):
        with self.assertRaises(DispatchRejectedError):
            dispatch_prepared_call(
                self.call,
                granted_permissions=[],
            )

        sender.assert_not_called()

    @patch("orchestrator.n8n_dispatch.execute_n8n_tool")
    def test_rejects_invalid_parameters(self, sender):
        self.call["parameters"] = {"title": "   "}

        with self.assertRaises(DispatchRejectedError):
            dispatch_prepared_call(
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
            dispatch_prepared_call(
                self.call,
                granted_permissions=["tasks:write"],
            )

        sender.assert_not_called()

    @patch("orchestrator.n8n_dispatch.execute_n8n_tool")
    def test_rejects_unknown_tool(self, sender):
        with self.assertRaises(DispatchRejectedError):
            dispatch_prepared_call(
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

        dispatch_prepared_call(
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
                dispatch_prepared_call(
                    self.call,
                    granted_permissions=["tasks:write"],
                )

        sender.assert_not_called()

    @patch("orchestrator.n8n_dispatch.execute_n8n_tool")
    def test_unconfirmed_response_is_not_success(self, sender):
        sender.return_value = {"status": "failed"}

        with self.assertRaises(DispatchRejectedError):
            dispatch_prepared_call(
                self.call,
                granted_permissions=["tasks:write"],
            )


if __name__ == "__main__":
    unittest.main()
