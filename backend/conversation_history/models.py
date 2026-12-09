from django.conf import settings
from django.db import models
from django.utils import timezone


class Conversation(models.Model):
    class Channel(models.TextChoices):
        WEB = "web", "Web"
        TELEGRAM = "telegram", "Telegram"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="conversations",
    )
    channel = models.CharField(
        max_length=16,
        choices=Channel.choices,
        default=Channel.WEB,
    )
    title = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-updated_at", "-pk")
        indexes = [
            models.Index(fields=("user", "-updated_at"), name="conv_user_updated_idx"),
        ]

    def __str__(self):
        return self.title or f"Conversación {self.pk}"


class ConversationMessage(models.Model):
    class Role(models.TextChoices):
        USER = "user", "Usuario"
        ASSISTANT = "assistant", "Asistente"

    conversation = models.ForeignKey(
        Conversation,
        on_delete=models.CASCADE,
        related_name="messages",
    )
    role = models.CharField(max_length=16, choices=Role.choices)
    content = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("created_at", "pk")
        indexes = [
            models.Index(fields=("conversation", "created_at"), name="msg_conv_created_idx"),
        ]


class ToolExecution(models.Model):
    class Status(models.TextChoices):
        PREPARED = "prepared", "Preparada"
        ACCEPTED = "accepted", "Aceptada por n8n"
        VERIFIED = "verified", "Resultado verificado"
        FAILED = "failed", "Fallida"
        REJECTED = "rejected", "Rechazada"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="tool_executions",
    )
    conversation = models.ForeignKey(
        Conversation,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="tool_executions",
    )
    tool_name = models.CharField(max_length=120)
    request_id = models.CharField(max_length=64, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices)
    external_id = models.CharField(max_length=255, blank=True)
    result = models.JSONField(default=dict, blank=True)
    error_code = models.CharField(max_length=80, blank=True)
    error_message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        indexes = [
            models.Index(fields=("user", "-created_at"), name="tool_user_created_idx"),
            models.Index(fields=("conversation", "-created_at"), name="tool_conv_created_idx"),
        ]


class PendingConfirmation(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pendiente"
        CONFIRMED = "confirmed", "Confirmada"
        REJECTED = "rejected", "Rechazada"
        CANCELLED = "cancelled", "Cancelada"
        EXPIRED = "expired", "Vencida"

    request_id = models.CharField(max_length=36, primary_key=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="pending_confirmations",
    )
    tool_name = models.CharField(max_length=120)
    parameters = models.JSONField()
    risk_level = models.CharField(max_length=32)
    message = models.TextField()
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.PENDING,
    )
    created_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    decided_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        ordering = ("-created_at",)
        indexes = [
            models.Index(
                fields=("user", "status", "expires_at"),
                name="confirm_user_state_exp_idx",
            ),
        ]


class ActionIdempotencyRecord(models.Model):
    """Short-lived dedupe state for equivalent Google create actions."""

    class Status(models.TextChoices):
        PROCESSING = "processing", "En proceso"
        ACCEPTED = "accepted", "Aceptada por n8n"
        VERIFIED = "verified", "Resultado verificado"
        UNKNOWN = "unknown", "Resultado incierto"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="action_idempotency_records",
    )
    fingerprint = models.CharField(max_length=64)
    tool_name = models.CharField(max_length=120)
    status = models.CharField(max_length=16, choices=Status.choices)
    response = models.JSONField(default=dict, blank=True)
    external_id = models.CharField(max_length=255, blank=True)
    dedupe_until = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("user", "fingerprint"),
                name="unique_user_action_fingerprint",
            ),
        ]
        indexes = [
            models.Index(
                fields=("user", "dedupe_until"),
                name="action_dedupe_exp_idx",
            ),
        ]
