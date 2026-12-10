import json
import os
from unittest.mock import patch, MagicMock
from urllib.error import URLError

from django.test import SimpleTestCase

from .telegram_client import send_message, TelegramClientError


class TelegramClientTests(SimpleTestCase):

    def setUp(self):
        env = patch.dict(
            os.environ,
            {"TELEGRAM_BOT_TOKEN": "123456:token-ficticio"}
        )
        env.start()
        self.addCleanup(env.stop)

    def mock_response(self, mock_urlopen, payload):
        response = MagicMock()
        response.read.return_value = json.dumps(payload).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = response

    @patch("telegram_api.telegram_client.urlopen")
    def test_envio_correcto(self, mock_urlopen):
        self.mock_response(mock_urlopen, {
            "ok": True,
            "result": {"message_id": 123}
        })

        result = send_message(123456789, "Hola")

        self.assertEqual(result["message_id"], 123)
        mock_urlopen.assert_called_once()

        request = mock_urlopen.call_args.args[0]

        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(json.loads(request.data), {
            "chat_id": 123456789,
            "text": "Hola"
        })
        self.assertEqual(mock_urlopen.call_args.kwargs["timeout"], 15)

    @patch("telegram_api.telegram_client.urlopen")
    def test_token_vacio(self, mock_urlopen):
        with patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": ""}):
            with self.assertRaises(TelegramClientError):
                send_message(123456789, "Hola")

        mock_urlopen.assert_not_called()

    @patch("telegram_api.telegram_client.urlopen")
    def test_token_ficticio(self, mock_urlopen):
        with patch.dict(os.environ, {
            "TELEGRAM_BOT_TOKEN": "changeme-telegram-bot-token"
        }):
            with self.assertRaises(TelegramClientError):
                send_message(123456789, "Hola")

        mock_urlopen.assert_not_called()

    @patch("telegram_api.telegram_client.urlopen")
    def test_error_conexion(self, mock_urlopen):
        mock_urlopen.side_effect = URLError("Error simulado")

        with self.assertRaises(TelegramClientError):
            send_message(123456789, "Hola")

        mock_urlopen.assert_called_once()

    @patch("telegram_api.telegram_client.urlopen")
    def test_json_invalido(self, mock_urlopen):
        response = MagicMock()
        response.read.return_value = b"JSON invalido"
        mock_urlopen.return_value.__enter__.return_value = response

        with self.assertRaises(TelegramClientError):
            send_message(123456789, "Hola")

    @patch("telegram_api.telegram_client.urlopen")
    def test_respuesta_rechazada(self, mock_urlopen):
        self.mock_response(mock_urlopen, {"ok": False})

        with self.assertRaises(TelegramClientError):
            send_message(123456789, "Hola")

    @patch("telegram_api.telegram_client.urlopen")
    def test_resultado_ausente(self, mock_urlopen):
        self.mock_response(mock_urlopen, {"ok": True})

        with self.assertRaises(TelegramClientError):
            send_message(123456789, "Hola")

    @patch("telegram_api.telegram_client.urlopen")
    def test_resultado_invalido(self, mock_urlopen):
        self.mock_response(mock_urlopen, {
            "ok": True,
            "result": None
        })

        with self.assertRaises(TelegramClientError):
            send_message(123456789, "Hola")