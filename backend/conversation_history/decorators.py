import json
from functools import wraps

from django.contrib.auth import get_user_model
from django.db import transaction
from rest_framework import status
from rest_framework.response import Response

from .models import Conversation, ConversationMessage, ToolExecution


def _external_id(value):
    if isinstance(value, dict):
        for key in ("task_id", "event_id", "id"):
            candidate = value.get(key)
            if isinstance(candidate, (str, int)) and str(candidate).strip():
                return str(candidate)
        for key in ("data", "result", "response", "body"):
            candidate = _external_id(value.get(key))
            if candidate:
                return candidate
    elif isinstance(value, list):
        for item in value:
            candidate = _external_id(item)
            if candidate:
                return candidate
    return ""


def _store_executions(user, conversation, body, http_status):
    results = body.get("resultados", []) if isinstance(body, dict) else []
    if not isinstance(results, list):
        results = []

    stored = 0

    for item in results:
        if not isinstance(item, dict) or not isinstance(item.get("tool"), str):
            continue
        raw_status = str(item.get("status", "prepared")).lower()
        if http_status >= 500 or raw_status in {"error", "failed", "failure"}:
            saved_status = ToolExecution.Status.FAILED
        elif raw_status in {"rejected", "denied"}:
            saved_status = ToolExecution.Status.REJECTED
        elif raw_status == "verified":
            saved_status = ToolExecution.Status.VERIFIED
        elif raw_status == "accepted":
            saved_status = ToolExecution.Status.ACCEPTED
        else:
            saved_status = ToolExecution.Status.PREPARED

        result = item.get("response")
        if not isinstance(result, (dict, list)):
            result = {}
        external_id = _external_id(result)
        if raw_status == "accepted" and external_id:
            saved_status = ToolExecution.Status.VERIFIED
        ToolExecution.objects.create(
            user=user,
            conversation=conversation,
            tool_name=item["tool"],
            request_id=str(item.get("request_id") or "")[:64],
            status=saved_status,
            external_id=external_id,
            result=result,
            error_code=("http_error" if saved_status == ToolExecution.Status.FAILED else ""),
            error_message=(str(item.get("message") or body.get("error") or "")[:2000]
                           if saved_status in {ToolExecution.Status.FAILED, ToolExecution.Status.REJECTED}
                           else ""),
        )
        stored += 1

    if stored == 0 and http_status >= 400:
        ToolExecution.objects.create(
            user=user,
            conversation=conversation,
            tool_name="tool_calling",
            status=ToolExecution.Status.FAILED,
            error_code=f"http_{http_status}",
            error_message=str(body.get("error") or "No se pudo procesar la instrucción.")[:2000],
        )


def persist_tool_call(view):
    """Persist authenticated web turns and their tool outcomes per owner."""
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        user = getattr(request, "user", None)
        message = request.data.get("mensaje") if hasattr(request, "data") else None
        if (
            not isinstance(user, get_user_model())
            or not user.is_authenticated
            or not isinstance(message, str)
            or not message.strip()
        ):
            return view(request, *args, **kwargs)

        supplied_id = request.data.get("conversation_id")
        if supplied_id is not None:
            if isinstance(supplied_id, bool):
                return Response({"error": "conversation_id inválido."}, status=status.HTTP_400_BAD_REQUEST)
            try:
                conversation_id = int(supplied_id)
            except (TypeError, ValueError):
                return Response({"error": "conversation_id inválido."}, status=status.HTTP_400_BAD_REQUEST)
            conversation = Conversation.objects.filter(pk=conversation_id, user=user, channel=Conversation.Channel.WEB).first()
            if conversation is None:
                return Response({"error": "Conversación no encontrada."}, status=status.HTTP_404_NOT_FOUND)
        else:
            conversation = Conversation.objects.create(
                user=user,
                channel=Conversation.Channel.WEB,
                title=message.strip()[:200],
            )

        ConversationMessage.objects.create(
            conversation=conversation,
            role=ConversationMessage.Role.USER,
            content=message.strip(),
        )
        response = view(request, *args, **kwargs)
        with transaction.atomic():
            body = response.data if isinstance(response.data, dict) else {"resultados": response.data}
            body = dict(body)
            body["conversation_id"] = conversation.pk
            response.data = body
            ConversationMessage.objects.create(
                conversation=conversation,
                role=ConversationMessage.Role.ASSISTANT,
                content=json.dumps(body, ensure_ascii=False, default=str),
            )
            _store_executions(user, conversation, body, response.status_code)
            conversation.save(update_fields=("updated_at",))
        return response

    return wrapped
