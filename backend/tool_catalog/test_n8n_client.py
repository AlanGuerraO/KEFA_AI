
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
            result = execute_n8n_tool(self.call, user_id="user-1")

        return result, mock_urlopen

    def test_rejects_invalid_call(self):
        with self.assertRaises(ValueError):
            execute_n8n_tool({"tool": "tasks.create"}, user_id="user-1")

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

        request = mock_urlopen.call_args.args[0]
        sent_payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(sent_payload["user_id"], "user-1")
        self.assertEqual(sent_payload["tool"], "tasks.create")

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
                execute_n8n_tool(self.call, user_id="user-1")

    @patch("tool_catalog.n8n_client.urlopen")
    @patch(
        "pathlib.Path.read_text",
        return_value="test_password",
    )
    def test_connection_error(self, mock_secret, mock_urlopen):
        mock_urlopen.side_effect = URLError("Connection refused")

        with patch.dict("os.environ", self.environment):
            with self.assertRaises(N8NClientError):
                execute_n8n_tool(self.call, user_id="user-1")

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
                execute_n8n_tool(self.call, user_id="user-1")

    @patch(
        "pathlib.Path.read_text",
        return_value="",
    )
    def test_empty_password(self, mock_secret):
        with patch.dict("os.environ", self.environment):
            with self.assertRaises(N8NClientError):
                execute_n8n_tool(self.call, user_id="user-1")

    def test_missing_environment_variable(self):
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(KeyError):
                execute_n8n_tool(self.call, user_id="user-1")


if __name__ == "__main__":
    unittest.main()
