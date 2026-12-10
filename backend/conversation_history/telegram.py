from django.db import transaction

from .models import Conversation, ConversationMessage


def record_linked_telegram_turn(telegram_user_id, user_text, assistant_text):
    """Store a Telegram turn only after the sender is linked to a KEFA user.

    One-time /start linking codes are intentionally never stored.
    """
    if not isinstance(telegram_user_id, int) or isinstance(telegram_user_id, bool):
        return False
    if not isinstance(user_text, str) or not user_text.strip():
        return False
    if user_text.strip().startswith("/start"):
        return False

    from telegram_api.models import TelegramAccount

    account = TelegramAccount.objects.select_related("user").filter(
        telegram_user_id=telegram_user_id
    ).first()
    if account is None:
        return False

    with transaction.atomic():
        conversation = Conversation.objects.filter(
            user=account.user,
            channel=Conversation.Channel.TELEGRAM,
        ).order_by("-updated_at", "-pk").first()
        if conversation is None:
            conversation = Conversation.objects.create(
                user=account.user,
                channel=Conversation.Channel.TELEGRAM,
                title=user_text.strip()[:200],
            )
        ConversationMessage.objects.bulk_create([
            ConversationMessage(
                conversation=conversation,
                role=ConversationMessage.Role.USER,
                content=user_text.strip(),
            ),
            ConversationMessage(
                conversation=conversation,
                role=ConversationMessage.Role.ASSISTANT,
                content=assistant_text,
            ),
        ])
        conversation.save(update_fields=("updated_at",))
    return True
