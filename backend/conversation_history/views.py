from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import Conversation, ConversationMessage


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def conversation_list(request):
    conversations = Conversation.objects.filter(
        user=request.user,
    ).order_by("-updated_at", "-pk")[:100]
    return Response({
        "conversations": [
            {
                "id": conversation.pk,
                "title": conversation.title,
                "channel": conversation.channel,
                "created_at": conversation.created_at.isoformat(),
                "updated_at": conversation.updated_at.isoformat(),
            }
            for conversation in conversations
        ]
    })


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def conversation_messages(request, conversation_id):
    conversation = Conversation.objects.filter(
        pk=conversation_id,
        user=request.user,
    ).first()
    if conversation is None:
        return Response(
            {"error": "Conversación no encontrada."},
            status=status.HTTP_404_NOT_FOUND,
        )

    messages = list(
        conversation.messages.order_by("-created_at", "-pk")[:200]
    )
    messages.reverse()
    return Response({
        "conversation_id": conversation.pk,
        "messages": [
            {
                "id": message.pk,
                "role": message.role,
                "content": message.content,
                "created_at": message.created_at.isoformat(),
            }
            for message in messages
        ],
    })
