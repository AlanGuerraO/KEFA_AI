import base64
import hashlib
import json
import secrets
from datetime import timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from google_api.crypto import TokenEncryptionError, decrypt_secret, encrypt_secret
from google_api.models import GoogleAccount, GoogleOAuthState


AUTHORIZATION_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
USERINFO_ENDPOINT = "https://openidconnect.googleapis.com/v1/userinfo"
REVOCATION_ENDPOINT = "https://oauth2.googleapis.com/revoke"
GMAIL_SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"

GOOGLE_SCOPES = (
    "openid",
    "email",
    "profile",
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/tasks",
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
)
OAUTH_STATE_TTL = timedelta(minutes=10)


class GoogleOAuthError(Exception):
    """Safe, user-facing failure in Google OAuth or token refresh."""


class GoogleAccountAlreadyLinked(GoogleOAuthError):
    pass


def _configuration():
    values = (
        getattr(settings, "GOOGLE_CLIENT_ID", ""),
        getattr(settings, "GOOGLE_CLIENT_SECRET", ""),
        getattr(settings, "GOOGLE_REDIRECT_URI", ""),
    )
    if not all(isinstance(value, str) and value.strip() for value in values):
        raise GoogleOAuthError("Google OAuth is not configured on the server.")
    return tuple(value.strip() for value in values)


def _post_form(url, values):
    request = Request(
        url,
        data=urlencode(values).encode("utf-8"),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=15) as response:
            body = response.read().decode("utf-8")
            data = json.loads(body) if body else {}
    except (HTTPError, URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc:
        raise GoogleOAuthError("Google did not complete the authorization request.") from exc
    if not isinstance(data, dict):
        raise GoogleOAuthError("Google returned an invalid authorization response.")
    return data


def _get_json(url, access_token):
    request = Request(
        url,
        headers={"Authorization": f"Bearer {access_token}"},
        method="GET",
    )
    try:
        with urlopen(request, timeout=15) as response:
            data = json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc:
        raise GoogleOAuthError("Could not read the authorized Google account profile.") from exc
    if not isinstance(data, dict):
        raise GoogleOAuthError("Google returned an invalid account profile.")
    return data


def create_authorization_url(user):
    client_id, _, redirect_uri = _configuration()
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode("ascii")).digest()
    ).rstrip(b"=").decode("ascii")
    encrypted_verifier = encrypt_secret(verifier)
    GoogleOAuthState.objects.create(
        state_hash=hashlib.sha256(state.encode("ascii")).hexdigest(),
        user=user,
        code_verifier_encrypted=encrypted_verifier,
        expires_at=timezone.now() + OAUTH_STATE_TTL,
    )
    query = urlencode({
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(GOOGLE_SCOPES),
        "access_type": "offline",
        "include_granted_scopes": "true",
        "prompt": "consent",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    })
    return f"{AUTHORIZATION_ENDPOINT}?{query}"


def consume_oauth_state(raw_state):
    if not isinstance(raw_state, str) or len(raw_state) > 200:
        raise GoogleOAuthError("Google authorization state is invalid or expired.")
    state_hash = hashlib.sha256(raw_state.encode("utf-8")).hexdigest()
    with transaction.atomic():
        state = GoogleOAuthState.objects.select_for_update().filter(
            state_hash=state_hash,
            consumed_at__isnull=True,
        ).first()
        now = timezone.now()
        if state is None or now >= state.expires_at:
            raise GoogleOAuthError("Google authorization state is invalid or expired.")
        state.consumed_at = now
        state.save(update_fields=("consumed_at",))
        return state.user, decrypt_secret(state.code_verifier_encrypted)


def complete_authorization(raw_state, code):
    if not isinstance(code, str) or not code or len(code) > 4096:
        raise GoogleOAuthError("Google authorization code is missing or invalid.")
    user, verifier = consume_oauth_state(raw_state)
    client_id, client_secret, redirect_uri = _configuration()
    tokens = _post_form(TOKEN_ENDPOINT, {
        "code": code,
        "client_id": client_id,
        "client_secret": client_secret,
        "redirect_uri": redirect_uri,
        "grant_type": "authorization_code",
        "code_verifier": verifier,
    })
    access_token = tokens.get("access_token")
    if not isinstance(access_token, str) or not access_token:
        raise GoogleOAuthError("Google did not return an access token.")

    profile = _get_json(USERINFO_ENDPOINT, access_token)
    subject = profile.get("sub")
    email = profile.get("email")
    if (
        not isinstance(subject, str)
        or not subject
        or not isinstance(email, str)
        or not email
        or profile.get("email_verified") is not True
    ):
        raise GoogleOAuthError("Google account identity could not be verified.")

    scope_value = tokens.get("scope", "")
    scopes = sorted(set(scope_value.split())) if isinstance(scope_value, str) else []
    required_google_scopes = {
        "https://www.googleapis.com/auth/calendar.events",
        "https://www.googleapis.com/auth/tasks",
        "https://www.googleapis.com/auth/gmail.readonly",
        "https://www.googleapis.com/auth/gmail.send",
    }
    if not required_google_scopes.issubset(scopes):
        raise GoogleOAuthError(
            "Required Google Calendar, Tasks, and Gmail permissions were not granted."
        )

    refresh_token = tokens.get("refresh_token")
    if not isinstance(refresh_token, str) or not refresh_token:
        try:
            existing = GoogleAccount.objects.get(user=user, google_subject=subject)
            if GMAIL_SEND_SCOPE in scopes and GMAIL_SEND_SCOPE not in existing.scopes:
                raise GoogleOAuthError("Restart account linking to grant offline Gmail access.")
            refresh_token = decrypt_secret(existing.refresh_token_encrypted)
        except GoogleAccount.DoesNotExist as exc:
            raise GoogleOAuthError("Google did not grant offline access. Restart account linking.") from exc

    encrypted_refresh_token = encrypt_secret(refresh_token)
    try:
        with transaction.atomic():
            existing_user_account = GoogleAccount.objects.select_for_update().filter(user=user).first()
            if existing_user_account and existing_user_account.google_subject != subject:
                raise GoogleAccountAlreadyLinked("Unlink the current Google account before replacing it.")
            linked_account = GoogleAccount.objects.filter(google_subject=subject).first()
            if linked_account is not None and linked_account.user_id != user.pk:
                raise GoogleAccountAlreadyLinked("This Google account is already linked to another KEFA user.")
            account, _ = GoogleAccount.objects.update_or_create(
                user=user,
                defaults={
                    "google_subject": subject,
                    "email": email.strip().lower(),
                    "refresh_token_encrypted": encrypted_refresh_token,
                    "scopes": scopes,
                },
            )
    except IntegrityError as exc:
        raise GoogleAccountAlreadyLinked("This Google account is already linked to another KEFA user.") from exc
    return account


def issue_access_token(user_id, *, required_scope=None, expected_subject=None):
    try:
        account = GoogleAccount.objects.get(user_id=user_id)
    except GoogleAccount.DoesNotExist as exc:
        raise GoogleOAuthError("No Google account is linked to this KEFA user.") from exc
    if required_scope and (not isinstance(account.scopes, list) or required_scope not in account.scopes):
        raise GoogleOAuthError("Required Google permission was not granted.")
    if expected_subject is not None and account.google_subject != expected_subject:
        raise GoogleOAuthError("The linked Google account changed.")
    client_id, client_secret, _ = _configuration()
    refresh_token = decrypt_secret(account.refresh_token_encrypted)
    tokens = _post_form(TOKEN_ENDPOINT, {
        "client_id": client_id,
        "client_secret": client_secret,
        "refresh_token": refresh_token,
        "grant_type": "refresh_token",
    })
    access_token = tokens.get("access_token")
    if not isinstance(access_token, str) or not access_token:
        raise GoogleOAuthError("Google could not refresh the linked account.")
    if required_scope and "scope" in tokens:
        granted = tokens["scope"]
        if not isinstance(granted, str) or required_scope not in granted.split():
            raise GoogleOAuthError("Required Google permission was not granted on refresh.")
    return access_token, tokens.get("expires_in", 3600), account


def unlink_google_account(user):
    account = GoogleAccount.objects.filter(user=user).first()
    if account is None:
        return False
    try:
        refresh_token = decrypt_secret(account.refresh_token_encrypted)
        _post_form(REVOCATION_ENDPOINT, {"token": refresh_token})
    except (GoogleOAuthError, TokenEncryptionError):
        pass
    account.delete()
    return True
