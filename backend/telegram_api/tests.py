
import json
import os
from unittest.mock import patch

from django.test import SimpleTestCase
from django.urls import reverse

from .telegram_client import TelegramClientError


class TelegramWebhookTests(SimpleTestCase):

    def setUp(self):
        self.url = reverse("telegram_webhook")
        self.secret = "secreto-exclusivo-de-pruebas"

        env_patch = patch.dict(
            os.environ,
            {"TELEGRAM_WEBHOOK_SECRET": self.secret}
        )

        env_patch.start()
        self.addCleanup(env_patch.stop)

    def enviar(self, payload, secret=None):
        return self.client.post(
            self.url,
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN=(
                self.secret if secret is None else secret
            ),
        )

    def mensaje(self, texto, tipo="private"):
        return {
            "update_id": 123456,
            "message": {
                "message_id": 1,
                "chat": {
                    "id": 123456789,
                    "type": tipo,
                },
                "text": texto,
            },
        }

    def test_sin_secreto(self):
        response = self.client.post(
            self.url,
            data="{}",
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 403)

    def test_secreto_incorrecto(self):
        response = self.enviar({}, "incorrecto")
        self.assertEqual(response.status_code, 403)

    def test_secreto_correcto(self):
        response = self.enviar({})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"ok": True})

    def test_metodo_get(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 405)

    def test_json_invalido(self):
        response = self.client.post(
            self.url,
            data="{invalido}",
            content_type="application/json",
            HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN=self.secret,
        )
        self.assertEqual(response.status_code, 400)

    def test_formato_invalido(self):
        response = self.enviar([])
        self.assertEqual(response.status_code, 400)

    @patch("telegram_api.views.send_message")
    def test_comando_start(self, mock_send):
        response = self.enviar(self.mensaje("/start"))

        self.assertEqual(response.status_code, 200)

        mock_send.assert_called_once_with(
            123456789,
            "¡Hola! Soy KEFA AI. Tu asistente virtual. "
            "Para vincular tu cuenta, envía /start seguido "
            "del código generado desde KEFA.",
        )

    @patch("telegram_api.views.send_message")
    def test_mensaje_privado(self, mock_send):
        response = self.enviar(self.mensaje("Hola"))

        self.assertEqual(response.status_code, 200)

        mock_send.assert_called_once_with(
            123456789,
            "Tu mensaje fue recibido correctamente "
            "por el backend de KEFA AI.",
        )

    @patch("telegram_api.views.send_message")
    def test_ignorar_grupos(self, mock_send):
        response = self.enviar(
            self.mensaje("Hola", "group")
        )

        self.assertEqual(response.status_code, 200)
        mock_send.assert_not_called()

    @patch("telegram_api.views.send_message")
    def test_ignorar_texto_vacio(self, mock_send):
        response = self.enviar(self.mensaje("   "))

        self.assertEqual(response.status_code, 200)
        mock_send.assert_not_called()

    @patch("telegram_api.views.send_message")
    def test_ignorar_mensaje_sin_texto(self, mock_send):
        payload = self.mensaje("Hola")
        del payload["message"]["text"]

        response = self.enviar(payload)

        self.assertEqual(response.status_code, 200)
        mock_send.assert_not_called()

    @patch("telegram_api.views.send_message")
    def test_error_comunicacion(self, mock_send):
        mock_send.side_effect = TelegramClientError(
            "Error simulado"
        )

        response = self.enviar(self.mensaje("Hola"))

        self.assertEqual(response.status_code, 502)
        mock_send.assert_called_once()
    @patch("telegram_api.views.send_message")
    def test_secreto_ficticio(self, mock_send):
        secret = "changeme-telegram-webhook-secret"

        with patch.dict(os.environ, {
            "TELEGRAM_WEBHOOK_SECRET": secret
        }):
            response = self.client.post(
                reverse("telegram_webhook"),
                data=json.dumps({}),
                content_type="application/json",
                HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN=secret,
            )

        self.assertEqual(response.status_code, 403)
        mock_send.assert_not_called()