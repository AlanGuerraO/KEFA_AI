from django.contrib.auth import get_user_model
from django.test import TestCase

from conversation_history.models import Conversation, ConversationMessage
from conversation_history.telegram import record_linked_telegram_turn
from telegram_api.models import TelegramAccount


User = get_user_model()


class TelegramHistoryTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="telegram-history-user",
            email="telegram-history@example.com",
            password="PasswordPrueba123!",
        )
        TelegramAccount.objects.create(
            user=self.user,
            telegram_user_id=7654321,
            chat_id=7654321,
        )

    def test_linked_telegram_turn_is_saved_to_users_conversation(self):
        saved = record_linked_telegram_turn(
            7654321,
            "Hola desde Telegram",
            "Tu mensaje fue recibido.",
        )

        self.assertTrue(saved)
        conversation = Conversation.objects.get(user=self.user)
        self.assertEqual(conversation.channel, Conversation.Channel.TELEGRAM)
        self.assertEqual(conversation.messages.count(), 2)

    def test_unlinked_telegram_sender_is_not_saved(self):
        self.assertFalse(
            record_linked_telegram_turn(9999999, "Hola", "Respuesta")
        )
        self.assertFalse(Conversation.objects.exists())

    def test_linking_command_is_not_saved(self):
        self.assertFalse(
            record_linked_telegram_turn(
                7654321,
                "/start one-time-linking-secret",
                "Vinculada",
            )
        )
        self.assertFalse(ConversationMessage.objects.exists())
