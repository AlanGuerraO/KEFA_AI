
import unittest
import json
from unittest.mock import patch, MagicMock
from urllib.error import HTTPError, URLError

from tool_catalog.n8n_client import (
    execute_n8n_tool,
    N8NClientError,
)


class N8NClientTests(unittest.TestCase):

    def setUp(self):
        self.call = {
            "tool": "tasks.create",
            "parameters": {"title": "Prueba"},
            "execution": {"method": "n8n"},
        }

        self.environment = {
            "N8N_WEBHOOK_URL": "http://n8n:5678/webhook/test",
            "N8N_GMAIL_WEBHOOK_URL": "http://n8n:5678/webhook/kefa-gmail",
            "N8N_BASIC_AUTH_USER": "test_user",
            "N8N_BASIC_AUTH_PASSWORD_FILE": "/run/secrets/test",
        }

    def execute_with_response(self, response_body):
        response = MagicMock()
        response.status = 200
        response.read.return_value = response_body

        mock_urlopen = MagicMock()
        mock_urlopen.return_value.__enter__.return_value = response

        with patch(
            "tool_catalog.n8n_client.urlopen",
            mock_urlopen,
        ), patch(
            "pathlib.Path.read_text",
            return_value="test_password",
        ), patch.dict(
            "os.environ",
            self.environment,
        ):
            result = execute_n8n_tool(self.call, user_id="42")

        return result, mock_urlopen

    def test_rejects_invalid_call(self):
        with self.assertRaises(ValueError):
            execute_n8n_tool({"tool": "tasks.create"}, user_id="42")

    def test_successful_json_response(self):
        result, mock_urlopen = self.execute_with_response(
            b'{"message":"Workflow was started"}'
        )

        self.assertEqual(result["http_status"], 200)
        self.assertEqual(result["status"], "accepted")
        self.assertEqual(
            result["response"],
            {"message": "Workflow was started"},
        )
        mock_urlopen.assert_called_once()
        outbound_request = mock_urlopen.call_args.args[0]
        self.assertEqual(json.loads(outbound_request.data)["user_id"], "42")

    def test_successful_text_response(self):
        result, _ = self.execute_with_response(
            b"Workflow was started"
        )

        self.assertEqual(result["status"], "accepted")
        self.assertEqual(
            result["response"],
            "Workflow was started",
        )

    def test_empty_response(self):
        result, _ = self.execute_with_response(b"")

        self.assertEqual(result["status"], "accepted")
        self.assertIsNone(result["response"])

    @patch("tool_catalog.n8n_client.urlopen")
    @patch(
        "pathlib.Path.read_text",
        return_value="test_password",
    )
    def test_http_error(self, mock_secret, mock_urlopen):
        mock_urlopen.side_effect = HTTPError(
            "http://n8n:5678",
            403,
            "Forbidden",
            None,
            None,
        )

        with patch.dict("os.environ", self.environment):
            with self.assertRaises(N8NClientError):
                execute_n8n_tool(self.call, user_id="42")

    @patch("tool_catalog.n8n_client.urlopen")
    @patch(
        "pathlib.Path.read_text",
        return_value="test_password",
    )
    def test_connection_error(self, mock_secret, mock_urlopen):
        mock_urlopen.side_effect = URLError("Connection refused")

        with patch.dict("os.environ", self.environment):
            with self.assertRaises(N8NClientError):
                execute_n8n_tool(self.call, user_id="42")

    @patch("tool_catalog.n8n_client.urlopen")
    @patch(
        "pathlib.Path.read_text",
        return_value="test_password",
    )
    def test_timeout_error(self, mock_secret, mock_urlopen):
        mock_urlopen.side_effect = TimeoutError(
            "Connection timed out"
        )

        with patch.dict("os.environ", self.environment):
            with self.assertRaises(TimeoutError):
                execute_n8n_tool(self.call, user_id="42")

    @patch(
        "pathlib.Path.read_text",
        return_value="",
    )
    def test_empty_password(self, mock_secret):
        with patch.dict("os.environ", self.environment):
            with self.assertRaises(N8NClientError):
                execute_n8n_tool(self.call, user_id="42")

    def test_missing_environment_variable(self):
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(KeyError):
                execute_n8n_tool(self.call, user_id="42")

    # Pruebas de direccionamiento de webhooks.

    @patch("tool_catalog.n8n_client.urlopen")
    @patch(
        "pathlib.Path.read_text",
        return_value="test_password",
    )
    def verify_webhook(
        self, tool, parameters, expected_url,
        mock_secret, mock_urlopen
    ):
        response = MagicMock()
        response.status = 200
        response.read.return_value = b'{"ok":true}'
        mock_urlopen.return_value.__enter__.return_value = response

        prepared_call = {
            "tool": tool,
            "parameters": parameters,
            "execution": {"method": "n8n"},
        }

        with patch.dict("os.environ", self.environment):
            result = execute_n8n_tool(prepared_call, user_id="42", request_id="e6d12e26-3181-4e77-8e6d-0f156473f234" if tool == "gmail.send_email" else None)

        request = mock_urlopen.call_args.args[0]

        self.assertEqual(request.full_url, expected_url)
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(result["http_status"], 200)
        self.assertEqual(result["status"], "accepted")
        mock_urlopen.assert_called_once()

    def test_gmail_list_emails(self):
        self.verify_webhook(
            "gmail.list_emails",
            {},
            self.environment["N8N_GMAIL_WEBHOOK_URL"],
        )

    def test_gmail_search_emails(self):
        self.verify_webhook(
            "gmail.search_emails",
            {"query": "subject:Prueba"},
            self.environment["N8N_GMAIL_WEBHOOK_URL"],
        )

    def test_gmail_read_email(self):
        self.verify_webhook(
            "gmail.read_email",
            {"message_id": "test-message-id"},
            self.environment["N8N_GMAIL_WEBHOOK_URL"],
        )

    def test_gmail_send_email(self):
        self.verify_webhook(
            "gmail.send_email",
            {
                "to": "prueba@example.invalid",
                "subject": "Prueba",
                "body": "Mensaje de prueba",
            },
            self.environment["N8N_GMAIL_WEBHOOK_URL"],
        )

    def test_tasks_preserves_original_webhook(self):
        self.verify_webhook(
            "tasks.create",
            {"title": "Prueba"},
            self.environment["N8N_WEBHOOK_URL"],
        )

    def test_calendar_preserves_original_webhook(self):
        self.verify_webhook(
            "calendar.create_event",
            {
                "title": "Evento de prueba",
                "start": "2026-12-06T10:00:00-06:00",
                "end": "2026-12-06T11:00:00-06:00",
            },
            self.environment["N8N_WEBHOOK_URL"],
        )


if __name__ == "__main__":
    unittest.main()
