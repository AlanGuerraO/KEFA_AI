import hashlib
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse
from unittest.mock import patch

from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIRequestFactory, force_authenticate

from google_api.crypto import decrypt_secret, encrypt_secret
from google_api.models import GoogleAccount, GoogleOAuthState
from google_api.oauth import (
    GOOGLE_SCOPES,
    GoogleAccountAlreadyLinked,
    GoogleOAuthError,
    complete_authorization,
    create_authorization_url,
)
from google_api.views import (
    google_connect,
    google_status,
    google_unlink,
    internal_google_access_token,
)


User = get_user_model()


class GoogleOAuthTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="google-owner",
            email="google-owner@example.com",
            password="PasswordPrueba123!",
        )
        self.other_user = User.objects.create_user(
            username="google-other",
            email="google-other@example.com",
            password="PasswordPrueba123!",
        )
        self.settings_override = override_settings(
            GOOGLE_CLIENT_ID="client-id",
            GOOGLE_CLIENT_SECRET="client-secret",
            GOOGLE_REDIRECT_URI="http://localhost:8080/api/google/callback/",
            GOOGLE_TOKEN_ENCRYPTION_KEY=Fernet.generate_key().decode("ascii"),
        )
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)
        self.factory = APIRequestFactory()

    def _authorization_state(self, user=None):
        url = create_authorization_url(user or self.user)
        query = parse_qs(urlparse(url).query)
        return query["state"][0], query

    @patch("google_api.oauth._post_form")
    @patch("google_api.oauth._get_json")
    def test_oauth_links_google_identity_and_encrypts_refresh_token(self, userinfo, token_exchange):
        state, _ = self._authorization_state()
        token_exchange.return_value = {
            "access_token": "short-lived-access-token",
            "refresh_token": "long-lived-refresh-token",
            "scope": " ".join(GOOGLE_SCOPES),
        }
        userinfo.return_value = {
            "sub": "google-subject-1",
            "email": "Owner@Example.com",
            "email_verified": True,
        }

        account = complete_authorization(state, "one-time-code")

        self.assertEqual(account.user, self.user)
        self.assertEqual(account.email, "owner@example.com")
        self.assertNotEqual(account.refresh_token_encrypted, "long-lived-refresh-token")
        self.assertEqual(decrypt_secret(account.refresh_token_encrypted), "long-lived-refresh-token")
        self.assertEqual(token_exchange.call_args.args[0], "https://oauth2.googleapis.com/token")
        self.assertIn("code_verifier", token_exchange.call_args.args[1])

    def test_authorization_request_uses_state_offline_access_and_pkce(self):
        url = create_authorization_url(self.user)
        params = parse_qs(urlparse(url).query)
        state_record = GoogleOAuthState.objects.get(user=self.user)

        self.assertEqual(params["response_type"], ["code"])
        self.assertEqual(params["access_type"], ["offline"])
        self.assertEqual(params["code_challenge_method"], ["S256"])
        self.assertIn("https://www.googleapis.com/auth/gmail.readonly", params["scope"][0].split())
        self.assertIn("https://www.googleapis.com/auth/gmail.send", params["scope"][0].split())
        self.assertEqual(state_record.state_hash, hashlib.sha256(params["state"][0].encode()).hexdigest())
        self.assertNotIn(params["state"][0], state_record.state_hash)

    @patch("google_api.oauth._post_form")
    @patch("google_api.oauth._get_json")
    def test_oauth_rejects_missing_gmail_permissions(self, userinfo, token_exchange):
        state, _ = self._authorization_state()
        token_exchange.return_value = {
            "access_token": "access",
            "refresh_token": "refresh",
            "scope": "openid email profile "
                     "https://www.googleapis.com/auth/calendar.events "
                     "https://www.googleapis.com/auth/tasks",
        }
        userinfo.return_value = {
            "sub": "subject-without-gmail",
            "email": "no-gmail@example.com",
            "email_verified": True,
        }

        with self.assertRaises(GoogleOAuthError):
            complete_authorization(state, "code")

        self.assertFalse(GoogleAccount.objects.filter(user=self.user).exists())

    @patch("google_api.oauth._post_form")
    @patch("google_api.oauth._get_json")
    def test_oauth_state_is_one_time(self, userinfo, token_exchange):
        state, _ = self._authorization_state()
        token_exchange.return_value = {
            "access_token": "access",
            "refresh_token": "refresh",
            "scope": " ".join(GOOGLE_SCOPES),
        }
        userinfo.return_value = {
            "sub": "subject-once",
            "email": "once@example.com",
            "email_verified": True,
        }

        complete_authorization(state, "code-1")
        with self.assertRaises(GoogleOAuthError):
            complete_authorization(state, "code-2")
        self.assertEqual(token_exchange.call_count, 1)

    @patch("google_api.oauth._post_form")
    @patch("google_api.oauth._get_json")
    def test_google_account_cannot_be_linked_to_two_kefa_users(self, userinfo, token_exchange):
        GoogleAccount.objects.create(
            user=self.other_user,
            google_subject="already-linked",
            email="linked@example.com",
            refresh_token_encrypted="ciphertext",
            scopes=list(GOOGLE_SCOPES),
        )
        state, _ = self._authorization_state()
        token_exchange.return_value = {
            "access_token": "access",
            "refresh_token": "refresh",
            "scope": " ".join(GOOGLE_SCOPES),
        }
        userinfo.return_value = {
            "sub": "already-linked",
            "email": "linked@example.com",
            "email_verified": True,
        }

        with self.assertRaises(GoogleAccountAlreadyLinked):
            complete_authorization(state, "code")
        self.assertFalse(GoogleAccount.objects.filter(user=self.user).exists())

    @patch("google_api.views.create_authorization_url", return_value="https://accounts.google.com/auth")
    def test_authenticated_user_gets_connect_url(self, _):
        request = self.factory.post("/api/google/connect/")
        force_authenticate(request, user=self.user)
        response = google_connect(request)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["authorization_url"], "https://accounts.google.com/auth")

    def test_status_is_scoped_to_authenticated_user(self):
        GoogleAccount.objects.create(
            user=self.user,
            google_subject="subject-status",
            email="owner@example.com",
            refresh_token_encrypted="ciphertext",
            scopes=list(GOOGLE_SCOPES),
        )
        request = self.factory.get("/api/google/status/")
        force_authenticate(request, user=self.other_user)
        response = google_status(request)
        self.assertEqual(response.data, {"linked": False})

    @patch("google_api.oauth._post_form", return_value={})
    def test_unlink_revokes_and_removes_only_authenticated_account(self, revoke):
        account = GoogleAccount.objects.create(
            user=self.user,
            google_subject="subject-unlink",
            email="owner@example.com",
            refresh_token_encrypted=encrypt_secret("refresh"),
            scopes=list(GOOGLE_SCOPES),
        )
        request = self.factory.delete("/api/google/unlink/")
        force_authenticate(request, user=self.user)
        response = google_unlink(request)
        self.assertEqual(response.data, {"linked": False, "unlinked": True})
        self.assertFalse(GoogleAccount.objects.filter(pk=account.pk).exists())
        revoke.assert_called_once()

    @patch("google_api.views._valid_n8n_authorization", return_value=True)
    @patch(
        "google_api.views.issue_access_token",
        return_value=("short-token", 3600, SimpleNamespace(email="owner@example.com")),
    )
    def test_internal_access_token_endpoint_uses_server_auth_and_user_id(self, issue_token, _):
        request = self.factory.post(
            "/api/google/internal/access-token/",
            {"user_id": str(self.user.pk)},
            format="json",
        )
        response = internal_google_access_token(request)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["access_token"], "short-token")
        issue_token.assert_called_once_with(str(self.user.pk))

    @patch("google_api.views._valid_n8n_authorization", return_value=False)
    def test_internal_access_token_endpoint_rejects_missing_server_auth(self, _):
        request = self.factory.post(
            "/api/google/internal/access-token/",
            {"user_id": str(self.user.pk)},
            format="json",
        )
        response = internal_google_access_token(request)
        self.assertEqual(response.status_code, 401)
