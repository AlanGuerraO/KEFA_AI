from django.conf import settings
from django.db import models


class GoogleAccount(models.Model):
    """A Google identity and encrypted refresh token linked to one KEFA user."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="google_account",
    )
    google_subject = models.CharField(max_length=255, unique=True)
    email = models.EmailField()
    refresh_token_encrypted = models.TextField()
    scopes = models.JSONField(default=list)
    linked_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-linked_at",)

    def __str__(self):
        return f"Google account for KEFA user {self.user_id}"


class GoogleOAuthState(models.Model):
    """Short-lived, one-use OAuth state bound to the initiating KEFA user."""

    state_hash = models.CharField(max_length=64, unique=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="google_oauth_states",
    )
    code_verifier_encrypted = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        indexes = [
            models.Index(fields=("state_hash", "expires_at"), name="google_state_exp_idx"),
        ]
