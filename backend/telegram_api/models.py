from django.conf import settings
from django.db import models
from django.utils import timezone


class TelegramAccount(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="telegram_account",
    )

    # ID numérico estable de la cuenta de Telegram.
    telegram_user_id = models.BigIntegerField(unique=True)

    # ID del chat privado al que KEFA enviará las respuestas.
    chat_id = models.BigIntegerField()

    telegram_username = models.CharField(
        max_length=255,
        blank=True,
        null=True,
    )

    linked_at = models.DateTimeField(default=timezone.now)

    def __str__(self):
        return f"Telegram de {self.user}"


class TelegramLinkToken(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="telegram_link_token",
    )

    # Guardaremos únicamente el hash, nunca el código original.
    token_hash = models.CharField(
        max_length=64,
        unique=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(
        blank=True,
        null=True,
    )

    def is_valid(self):
        return (
            self.used_at is None
            and timezone.now() < self.expires_at
        )

    def __str__(self):
        return f"Token de vinculación de {self.user}"
