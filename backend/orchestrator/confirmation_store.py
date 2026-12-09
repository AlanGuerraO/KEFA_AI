
"""KEFA-017: almacenamiento temporal de confirmaciones."""

from copy import deepcopy
from datetime import datetime, timedelta, timezone

from threading import Lock

from orchestrator.confirmation_request import ConfirmationRequest


class ConfirmationStore:
    """Mantiene solicitudes pendientes durante su vigencia."""

 
    def __init__(self):
        self._pending = {}
        self._lock = Lock()


    def save(self, request: ConfirmationRequest, user_id: str = None):
        if not isinstance(request, ConfirmationRequest):
            raise ValueError("Solicitud de confirmación inválida.")

        if not isinstance(user_id, str) or not user_id.strip():
            raise ValueError("El identificador del usuario es obligatorio.")

        with self._lock:
            if request.request_id in self._pending:
                raise ValueError("La solicitud ya está registrada.")

            self._pending[request.request_id] = {
                "request": deepcopy(request),
                "user_id": user_id,
                "expires_at": (
                    datetime.now(timezone.utc)
                    + timedelta(minutes=5)
                ),
            }


    def get(self, request_id: str):
        with self._lock:
            entry = self._pending.get(request_id)
            if entry is None:
                return None
            if datetime.now(timezone.utc) >= entry["expires_at"]:
                del self._pending[request_id]
                return None
            return deepcopy(entry["request"])

    def get_for_user(self, request_id: str, user_id: str):
        with self._lock:
            entry = self._pending.get(request_id)
            if entry is None or entry["user_id"] != user_id:
                return None
            if datetime.now(timezone.utc) >= entry["expires_at"]:
                del self._pending[request_id]
                return None
            return deepcopy(entry["request"])

    def remove(self, request_id: str):
        with self._lock:
            return self._pending.pop(request_id, None) is not None

    def consume(
        self,
        request_id: str,
        user_id: str,
        tool_name: str = None,
        parameters: dict = None,
        decision: str = "confirmed",
    ):
        """Valida y consume una solicitud de forma atómica."""

        with self._lock:
            entry = self._pending.get(request_id)

            if entry is None:
                return None

            if entry["user_id"] != user_id:
                return None

            if datetime.now(timezone.utc) >= entry["expires_at"]:
                del self._pending[request_id]
                return None

            request = entry["request"]

            if tool_name is None or parameters is None:
                return None

            if request.tool_name != tool_name:
                return None

            if not isinstance(parameters, dict):
                return None

            if request.parameters != parameters:
                return None

            if decision not in ("confirmed", "rejected", "cancelled"):
                return None

            del self._pending[request_id]
            return request


class PersistentConfirmationStore:
    """Persists pending confirmations and decisions in the application DB."""

    VALID_DECISIONS = {"confirmed", "rejected", "cancelled"}

    @staticmethod
    def _request_from_record(record):
        from copy import deepcopy

        return ConfirmationRequest(
            request_id=record.request_id,
            tool_name=record.tool_name,
            parameters=deepcopy(record.parameters),
            risk_level=record.risk_level,
            message=record.message,
            status=record.status,
        )

    def save(self, request: ConfirmationRequest, user_id: str = None):
        if not isinstance(request, ConfirmationRequest):
            raise ValueError("Solicitud de confirmación inválida.")
        if not isinstance(user_id, str) or not user_id.strip():
            raise ValueError("El identificador del usuario es obligatorio.")

        from django.contrib.auth import get_user_model
        from django.utils import timezone
        from conversation_history.models import PendingConfirmation

        User = get_user_model()
        try:
            user = User.objects.get(pk=user_id)
        except User.DoesNotExist as exc:
            raise ValueError("El usuario de la confirmación no existe.") from exc

        PendingConfirmation.objects.create(
            request_id=request.request_id,
            user=user,
            tool_name=request.tool_name,
            parameters=request.parameters,
            risk_level=request.risk_level,
            message=request.message,
            status=PendingConfirmation.Status.PENDING,
            expires_at=timezone.now() + timedelta(minutes=5),
        )

    def _load(self, request_id, user_id=None):
        from django.db import transaction
        from django.utils import timezone
        from conversation_history.models import PendingConfirmation

        queryset = PendingConfirmation.objects.filter(pk=request_id)
        if user_id is not None:
            queryset = queryset.filter(user_id=user_id)
        with transaction.atomic():
            record = queryset.select_for_update().first()
            if record is None or record.status != PendingConfirmation.Status.PENDING:
                return None
            if timezone.now() >= record.expires_at:
                record.status = PendingConfirmation.Status.EXPIRED
                record.decided_at = timezone.now()
                record.save(update_fields=("status", "decided_at"))
                return None
            return self._request_from_record(record)

    def get(self, request_id: str):
        return self._load(request_id)

    def get_for_user(self, request_id: str, user_id: str):
        if not isinstance(user_id, str) or not user_id.strip():
            return None
        return self._load(request_id, user_id=user_id)

    def remove(self, request_id: str):
        from django.db import transaction
        from django.utils import timezone
        from conversation_history.models import PendingConfirmation

        with transaction.atomic():
            record = PendingConfirmation.objects.select_for_update().filter(
                pk=request_id,
                status=PendingConfirmation.Status.PENDING,
            ).first()
            if record is None:
                return False
            record.status = PendingConfirmation.Status.CANCELLED
            record.decided_at = timezone.now()
            record.save(update_fields=("status", "decided_at"))
            return True

    def consume(
        self,
        request_id: str,
        user_id: str,
        tool_name: str = None,
        parameters: dict = None,
        decision: str = "confirmed",
    ):
        from django.db import transaction
        from django.utils import timezone
        from conversation_history.models import PendingConfirmation

        if (
            not isinstance(user_id, str)
            or not user_id.strip()
            or decision not in self.VALID_DECISIONS
            or tool_name is None
            or not isinstance(parameters, dict)
        ):
            return None

        with transaction.atomic():
            record = PendingConfirmation.objects.select_for_update().filter(
                pk=request_id,
                user_id=user_id,
                status=PendingConfirmation.Status.PENDING,
            ).first()
            if record is None:
                return None

            now = timezone.now()
            if now >= record.expires_at:
                record.status = PendingConfirmation.Status.EXPIRED
                record.decided_at = now
                record.save(update_fields=("status", "decided_at"))
                return None
            if record.tool_name != tool_name or record.parameters != parameters:
                return None

            request = self._request_from_record(record)
            record.status = decision
            record.decided_at = now
            record.save(update_fields=("status", "decided_at"))
            return request


confirmation_store = PersistentConfirmationStore()

