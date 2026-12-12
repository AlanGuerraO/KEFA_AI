import base64
import hmac
import os
from pathlib import Path

from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from google_api.crypto import TokenEncryptionError
from google_api.models import GoogleAccount
from google_api.oauth import (
    GMAIL_SEND_SCOPE,
    GoogleAccountAlreadyLinked,
    GoogleOAuthError,
    complete_authorization,
    consume_oauth_state,
    create_authorization_url,
    issue_access_token,
    unlink_google_account,
)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def google_connect(request):
    try:
        authorization_url = create_authorization_url(request.user)
    except (GoogleOAuthError, TokenEncryptionError):
        return Response(
            {"error": "La vinculación de Google no está configurada en el servidor."},
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    return Response({"authorization_url": authorization_url, "expires_in": 600})


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def google_callback(request):
    if request.query_params.get("error"):
        try:
            consume_oauth_state(request.query_params.get("state", ""))
        except GoogleOAuthError:
            pass
        return Response(
            {"error": "No se completó la autorización de Google."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    try:
        account = complete_authorization(
            request.query_params.get("state"),
            request.query_params.get("code"),
        )
    except GoogleAccountAlreadyLinked as exc:
        return Response({"error": str(exc)}, status=status.HTTP_409_CONFLICT)
    except (GoogleOAuthError, TokenEncryptionError):
        return Response(
            {"error": "No se pudo vincular la cuenta de Google."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response({"linked": True, "email": account.email})


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def google_status(request):
    account = GoogleAccount.objects.filter(user=request.user).first()
    if account is None:
        return Response({"linked": False})
    return Response({"linked": True, "email": account.email, "linked_at": account.linked_at})


@api_view(["DELETE"])
@permission_classes([IsAuthenticated])
def google_unlink(request):
    removed = unlink_google_account(request.user)
    return Response({"linked": False, "unlinked": removed})


def _valid_n8n_authorization(request):
    expected_user = os.getenv("N8N_BASIC_AUTH_USER", "")
    password_file = os.getenv("N8N_BASIC_AUTH_PASSWORD_FILE", "")
    if not expected_user or not password_file:
        return False
    try:
        expected_password = Path(password_file).read_text(encoding="utf-8").rstrip("\r\n")
    except OSError:
        return False
    header = request.headers.get("Authorization", "")
    if not header.startswith("Basic "):
        return False
    try:
        provided = base64.b64decode(header[6:], validate=True).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return False
    if not expected_password:
        return False
    expected = f"{expected_user}:{expected_password}"
    return hmac.compare_digest(provided, expected)


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def internal_google_access_token(request):
    """Internal n8n service endpoint; returns only a short-lived access token."""
    if not _valid_n8n_authorization(request):
        return Response({"error": "No autorizado."}, status=status.HTTP_401_UNAUTHORIZED)
    user_id = request.data.get("user_id")
    if not isinstance(user_id, (str, int)) or not str(user_id).isdigit():
        return Response({"error": "Usuario inválido."}, status=status.HTTP_400_BAD_REQUEST)
    tool = request.data.get("tool")
    if tool == "gmail.send_email":
        from orchestrator.gmail_delivery import GmailAuthorizationError, claim_gmail_delivery
        try:
            request_id = request.data.get("request_id")
            parameters = request.data.get("parameters")
            subject = claim_gmail_delivery(request_id, str(user_id), parameters)
            token, expires_in, account = issue_access_token(
                str(user_id), required_scope=GMAIL_SEND_SCOPE, expected_subject=subject,
            )
        except (GmailAuthorizationError, GoogleOAuthError, TokenEncryptionError):
            return Response({"error": "Entrega Gmail no autorizada o no disponible."}, status=403)
        response = Response({"access_token": token, "expires_in": expires_in,
                             "gmail_authorized": True, "request_id": request_id,
                             "parameters": parameters})
        response["Cache-Control"] = "no-store"
        return response
    if tool is not None or "request_id" in request.data or "parameters" in request.data:
        return Response({"error": "Solicitud interna inválida."}, status=400)
    try:
        token, expires_in, account = issue_access_token(str(user_id))
    except (GoogleOAuthError, TokenEncryptionError):
        return Response(
            {"error": "No hay una cuenta Google vinculada disponible."},
            status=status.HTTP_409_CONFLICT,
        )
    return Response({
        "access_token": token,
        "expires_in": expires_in,
        "email": account.email,
        "issued_at": timezone.now(),
    })
