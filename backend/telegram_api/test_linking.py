
import hashlib
import json
import os
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from rest_framework.test import APITestCase

from .models import TelegramAccount, TelegramLinkToken


User = get_user_model()


class TelegramLinkingTests(APITestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            username="usuario_prueba",
            email="prueba@example.com",
            password="PasswordPrueba123!",
        )

        self.client.force_authenticate(user=self.user)

        self.token_url = reverse("telegram_link_token")
        self.status_url = reverse("telegram_status")
        self.unlink_url = reverse("telegram_unlink")

    def test_generar_codigo_vinculacion(self):
        response = self.client.post(
            self.token_url,
            {},
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertIn("token", response.data)
        self.assertIn("expires_at", response.data)

        token = response.data["token"]

        token_hash = hashlib.sha256(
            token.encode("utf-8")
        ).hexdigest()

        registro = TelegramLinkToken.objects.get(
            user=self.user
        )

        self.assertEqual(registro.token_hash, token_hash)
        self.assertNotEqual(registro.token_hash, token)
        self.assertIsNone(registro.used_at)

    def test_generar_nuevo_codigo_invalida_el_anterior(self):
        primera_respuesta = self.client.post(
            self.token_url,
            {},
            format="json",
        )

        segunda_respuesta = self.client.post(
            self.token_url,
            {},
            format="json",
        )

        self.assertEqual(primera_respuesta.status_code, 201)
        self.assertEqual(segunda_respuesta.status_code, 201)

        self.assertEqual(
            TelegramLinkToken.objects.filter(
                user=self.user
            ).count(),
            1,
        )

        registro = TelegramLinkToken.objects.get(
            user=self.user
        )

        nuevo_hash = hashlib.sha256(
            segunda_respuesta.data["token"].encode("utf-8")
        ).hexdigest()

        self.assertEqual(registro.token_hash, nuevo_hash)

    def test_consultar_estado_sin_vinculacion(self):
        response = self.client.get(self.status_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, {"linked": False})

    def test_consultar_estado_con_vinculacion(self):
        TelegramAccount.objects.create(
            user=self.user,
            telegram_user_id=123456789,
            chat_id=123456789,
            telegram_username="usuario_telegram",
        )

        response = self.client.get(self.status_url)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["linked"])
        self.assertEqual(
            response.data["telegram_username"],
            "usuario_telegram",
        )

    def test_no_generar_codigo_si_ya_esta_vinculado(self):
        TelegramAccount.objects.create(
            user=self.user,
            telegram_user_id=123456789,
            chat_id=123456789,
        )

        response = self.client.post(
            self.token_url,
            {},
            format="json",
        )

        self.assertEqual(response.status_code, 409)
        self.assertIn("error", response.data)

    def test_desvincular_telegram(self):
        TelegramAccount.objects.create(
            user=self.user,
            telegram_user_id=123456789,
            chat_id=123456789,
        )

        TelegramLinkToken.objects.create(
            user=self.user,
            token_hash="a" * 64,
            expires_at=self.user.date_joined,
        )

        response = self.client.delete(self.unlink_url)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data["linked"])

        self.assertFalse(
            TelegramAccount.objects.filter(
                user=self.user
            ).exists()
        )

        self.assertFalse(
            TelegramLinkToken.objects.filter(
                user=self.user
            ).exists()
        )

    def test_endpoints_requieren_autenticacion(self):
        self.client.force_authenticate(user=None)

        urls = [
            self.token_url,
            self.status_url,
            self.unlink_url,
        ]

        for url in urls:
            if url == self.status_url:
                response = self.client.get(url)
            elif url == self.unlink_url:
                response = self.client.delete(url)
            else:
                response = self.client.post(
                    url,
                    {},
                    format="json",
                )

            self.assertEqual(response.status_code, 401)


class TelegramWebhookLinkingTests(APITestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            username="usuario_prueba",
            email="prueba@example.com",
            password="PasswordPrueba123!",
        )

        self.client.force_authenticate(user=self.user)

        self.token_url = reverse("telegram_link_token")
        self.webhook_url = reverse("telegram_webhook")

        self.secret = "secreto-exclusivo-de-pruebas"

        self.env_patch = patch.dict(
            os.environ,
            {"TELEGRAM_WEBHOOK_SECRET": self.secret},
        )
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)

    def crear_mensaje_telegram(self, texto, telegram_user_id):
        return {
            "update_id": 987654,
            "message": {
                "message_id": 10,
                "from": {
                    "id": telegram_user_id,
                    "username": "usuario_prueba",
                },
                "chat": {
                    "id": telegram_user_id,
                    "type": "private",
                },
                "text": texto,
            },
        }

    @patch("telegram_api.views.send_message")
    def test_start_con_codigo_vincula_cuenta(self, mock_send):
        respuesta = self.client.post(
            self.token_url,
            {},
            format="json",
        )

        codigo = respuesta.data["token"]

        payload = self.crear_mensaje_telegram(
            f"/start {codigo}",
            987654321,
        )

        response = self.client.post(
            self.webhook_url,
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN=self.secret,
        )

        self.assertEqual(response.status_code, 200)

        cuenta = TelegramAccount.objects.get(user=self.user)

        self.assertEqual(cuenta.telegram_user_id, 987654321)
        self.assertEqual(cuenta.chat_id, 987654321)
        self.assertEqual(
            cuenta.telegram_username,
            "usuario_prueba",
        )

        registro = TelegramLinkToken.objects.get(user=self.user)
        self.assertIsNotNone(registro.used_at)

    @patch("telegram_api.views.send_message")
    def test_codigo_no_se_puede_reutilizar(self, mock_send):
        respuesta = self.client.post(
            self.token_url,
            {},
            format="json",
        )

        codigo = respuesta.data["token"]

        payload = self.crear_mensaje_telegram(
            f"/start {codigo}",
            987654321,
        )

        # Primer intento: debe vincular la cuenta.
        response = self.client.post(
            self.webhook_url,
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN=self.secret,
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            TelegramAccount.objects.filter(user=self.user).exists()
        )

        # Segundo intento: el código ya fue utilizado.
        response = self.client.post(
            self.webhook_url,
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN=self.secret,
        )

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            TelegramAccount.objects.filter(user=self.user).count(),
            1,
        )

        registro = TelegramLinkToken.objects.get(user=self.user)
        self.assertIsNotNone(registro.used_at)

    @patch("telegram_api.views.send_message")
    def test_codigo_vencido_no_vincula(self, mock_send):
        respuesta = self.client.post(
            self.token_url,
            {},
            format="json",
        )

        codigo = respuesta.data["token"]

        registro = TelegramLinkToken.objects.get(user=self.user)
        registro.expires_at = timezone.now() - timedelta(minutes=1)
        registro.save(update_fields=["expires_at"])

        payload = self.crear_mensaje_telegram(
            f"/start {codigo}",
            987654321,
        )

        response = self.client.post(
            self.webhook_url,
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN=self.secret,
        )

        self.assertEqual(response.status_code, 200)

        self.assertFalse(
            TelegramAccount.objects.filter(user=self.user).exists()
        )

        self.assertIsNone(
            TelegramLinkToken.objects.get(user=self.user).used_at
        )
