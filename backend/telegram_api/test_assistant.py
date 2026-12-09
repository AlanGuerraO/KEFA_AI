from django.contrib.auth import get_user_model
from django.test import TestCase
from unittest.mock import patch

from conversation_history.models import PendingConfirmation
from orchestrator.confirmation_request import create_confirmation_request
from orchestrator.confirmation_store import confirmation_store
from orchestrator.decision_flow import DecisionType, OrchestratorDecision
from telegram_api.assistant import process_linked_telegram_message
from telegram_api.models import TelegramAccount


User = get_user_model()


class LinkedTelegramAssistantTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="linked-assistant-user",
            email="linked-assistant@example.com",
            password="PasswordPrueba123!",
        )
        self.account = TelegramAccount.objects.create(
            user=self.user,
            telegram_user_id=1234567,
            chat_id=1234567,
        )

    @patch("telegram_api.assistant.get_kefa_permissions", return_value=["calendar:delete"])
    @patch("telegram_api.assistant.ToolCallingBridge")
    def test_bridge_receives_the_linked_kefa_identity(self, bridge_class, permissions):
        bridge_class.return_value.procesar.return_value = [{
            "decision": OrchestratorDecision(DecisionType.RESPOND, reason="Hola"),
            "status": "response",
            "message": "Hola",
        }]

        result = process_linked_telegram_message(self.account, "Hola")

        self.assertEqual(result, "Hola")
        bridge_class.return_value.procesar.assert_called_once_with(
            "Hola",
            granted_permissions=["calendar:delete"],
            confirmed=False,
            user_id=str(self.user.pk),
        )

    def test_unlinked_user_cannot_cancel_another_users_confirmation(self):
        other = User.objects.create_user(
            username="other-linked-user",
            email="other-linked@example.com",
            password="PasswordPrueba123!",
        )
        request = create_confirmation_request(
            "calendar.delete_event",
            {"event_id": "event-789"},
        )
        confirmation_store.save(request, user_id=str(self.user.pk))
        other_account = TelegramAccount.objects.create(
            user=other,
            telegram_user_id=7654321,
            chat_id=7654321,
        )

        reply = process_linked_telegram_message(
            other_account,
            f"/cancelar {request.request_id}",
        )

        self.assertIn("no pertenece", reply)
        self.assertEqual(
            PendingConfirmation.objects.get(pk=request.request_id).status,
            PendingConfirmation.Status.PENDING,
        )

    def test_linked_user_can_persist_cancellation(self):
        request = create_confirmation_request(
            "calendar.delete_event",
            {"event_id": "event-456"},
        )
        confirmation_store.save(request, user_id=str(self.user.pk))

        reply = process_linked_telegram_message(
            self.account,
            f"/cancelar {request.request_id}",
        )

        self.assertEqual(reply, "Acción cancelada.")
        self.assertEqual(
            PendingConfirmation.objects.get(pk=request.request_id).status,
            PendingConfirmation.Status.CANCELLED,
        )
