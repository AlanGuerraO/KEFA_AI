"""Persistencia segura del historial de conversaciones de KEFA."""

from django.db import transaction

from ai_api.models import Conversation, Message


class ConversationAccessError(Exception):
    """La conversación no existe o no pertenece al usuario."""


def get_or_create_conversation(user, conversation_id=None):
    """Obtiene una conversación propia o crea una nueva."""

    if conversation_id is None:
        return Conversation.objects.create(user=user)

    if isinstance(conversation_id, bool):
        raise ConversationAccessError("Identificador de conversación inválido.")

    try:
        conversation_id = int(conversation_id)
    except (TypeError, ValueError):
        raise ConversationAccessError("Identificador de conversación inválido.")

    if conversation_id <= 0:
        raise ConversationAccessError("Identificador de conversación inválido.")

    try:
        return Conversation.objects.get(
            pk=conversation_id,
            user=user,
        )
    except Conversation.DoesNotExist:
        raise ConversationAccessError(
            "La conversación no existe o no pertenece al usuario."
        )


@transaction.atomic
def save_message(conversation, role, content):
    """Guarda un mensaje y actualiza la fecha de actividad."""

    if role not in ("user", "assistant"):
        raise ValueError("Rol de mensaje inválido.")

    if not isinstance(content, str) or not content.strip():
        raise ValueError("El contenido del mensaje no puede estar vacío.")

    message = Message.objects.create(
        conversation=conversation,
        role=role,
        content=content,
    )

    conversation.save(update_fields=["updated_at"])

    return message


def get_recent_history(conversation, limit=12):
    """Devuelve los mensajes más recientes, del más nuevo al más antiguo."""

    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise ValueError("Límite de historial inválido.")

    messages = (
        Message.objects
        .filter(conversation=conversation)
        .order_by("-created_at", "-pk")[:limit]
    )

    return [
        {
            "user_id": str(conversation.user_id),
            "conversation_id": str(conversation.pk),
            "role": message.role,
            "content": message.content,
        }
        for message in messages
    ]
