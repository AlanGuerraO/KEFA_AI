import hashlib
import json
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from conversation_history.models import ActionIdempotencyRecord


DEDUPLICATION_WINDOW = timedelta(minutes=5)
UNCERTAIN_WINDOW = timedelta(minutes=15)
CREATE_TOOLS = frozenset({"calendar.create_event", "tasks.create"})


class DuplicateActionInProgress(Exception):
    """An identical create is running or has an uncertain external outcome."""


def action_fingerprint(user_id, tool_name, parameters):
    canonical = json.dumps(
        {"tool": tool_name, "parameters": parameters},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(f"{user_id}:{canonical}".encode("utf-8")).hexdigest()


def _claim_existing(record, now):
    if now < record.dedupe_until:
        return record, False
    record.status = ActionIdempotencyRecord.Status.PROCESSING
    record.response = {}
    record.external_id = ""
    record.dedupe_until = now + UNCERTAIN_WINDOW
    record.save(update_fields=(
        "status", "response", "external_id", "dedupe_until", "updated_at"
    ))
    return record, True


def reserve_action(user_id, tool_name, parameters):
    """Atomically reserve or recognize an equivalent recent create request."""
    fingerprint = action_fingerprint(user_id, tool_name, parameters)
    now = timezone.now()
    ActionIdempotencyRecord.objects.filter(
        dedupe_until__lt=now - UNCERTAIN_WINDOW,
    ).delete()
    with transaction.atomic():
        record = ActionIdempotencyRecord.objects.select_for_update().filter(
            user_id=user_id,
            fingerprint=fingerprint,
        ).first()
        if record is not None:
            return _claim_existing(record, now)

    try:
        with transaction.atomic():
            record = ActionIdempotencyRecord.objects.create(
                user_id=user_id,
                fingerprint=fingerprint,
                tool_name=tool_name,
                status=ActionIdempotencyRecord.Status.PROCESSING,
                dedupe_until=now + UNCERTAIN_WINDOW,
            )
        return record, True
    except IntegrityError:
        # Another worker won the unique insert between our read and create.
        with transaction.atomic():
            record = ActionIdempotencyRecord.objects.select_for_update().get(
                user_id=user_id,
                fingerprint=fingerprint,
            )
            return _claim_existing(record, timezone.now())


def complete_action(record, *, status, response=None, external_id=None):
    if status not in (
        ActionIdempotencyRecord.Status.ACCEPTED,
        ActionIdempotencyRecord.Status.VERIFIED,
    ):
        raise ValueError("Invalid successful idempotency status.")
    record.status = status
    record.response = response if isinstance(response, (dict, list)) else {}
    record.external_id = str(external_id)[:255] if external_id else ""
    record.dedupe_until = timezone.now() + DEDUPLICATION_WINDOW
    record.save(update_fields=(
        "status", "response", "external_id", "dedupe_until", "updated_at"
    ))


def mark_action_unknown(record):
    """Block retries when n8n may have performed the action before a timeout."""
    record.status = ActionIdempotencyRecord.Status.UNKNOWN
    record.dedupe_until = timezone.now() + UNCERTAIN_WINDOW
    record.save(update_fields=("status", "dedupe_until", "updated_at"))


def duplicate_result(record):
    if record.status in (
        ActionIdempotencyRecord.Status.PROCESSING,
        ActionIdempotencyRecord.Status.UNKNOWN,
    ):
        raise DuplicateActionInProgress()
    return {
        "status": record.status,
        "http_status": 200,
        "response": record.response,
        "external_id": record.external_id or None,
        "duplicate": True,
    }
