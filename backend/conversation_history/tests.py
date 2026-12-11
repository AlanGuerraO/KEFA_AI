from django.contrib.auth import get_user_model
from django.urls import reverse
from unittest.mock import patch
from rest_framework.test import APITestCase

from .decorators import _store_executions
from .models import Conversation, ConversationMessage, ToolExecution


User = get_user_model()


class ConversationHistoryTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="history-user",
            email="history@example.com",
            password="PasswordPrueba123!",
        )
        self.other_user = User.objects.create_user(
            username="other-history-user",
            email="other-history@example.com",
            password="PasswordPrueba123!",
        )
        self.client.force_authenticate(user=self.user)

    def test_conversation_list_is_scoped_to_authenticated_user(self):
        own = Conversation.objects.create(user=self.user, title="Mi conversación")
        Conversation.objects.create(user=self.other_user, title="Privada")

        response = self.client.get(reverse("conversation-list"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual([item["id"] for item in response.data["conversations"]], [own.pk])

    def test_messages_are_hidden_from_other_users(self):
        conversation = Conversation.objects.create(user=self.other_user)

        response = self.client.get(
            reverse("conversation-messages", args=(conversation.pk,))
        )

        self.assertEqual(response.status_code, 404)

    def test_messages_are_returned_in_chronological_order(self):
        conversation = Conversation.objects.create(user=self.user)
        first = ConversationMessage.objects.create(
            conversation=conversation,
            role=ConversationMessage.Role.USER,
            content="Hola",
        )
        second = ConversationMessage.objects.create(
            conversation=conversation,
            role=ConversationMessage.Role.ASSISTANT,
            content="Hola, ¿en qué te ayudo?",
        )

        response = self.client.get(
            reverse("conversation-messages", args=(conversation.pk,))
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [message["id"] for message in response.data["messages"]],
            [first.pk, second.pk],
        )

    def test_execution_result_and_external_id_are_persisted(self):
        conversation = Conversation.objects.create(user=self.user)

        _store_executions(
            self.user,
            conversation,
            {
                "resultados": [{
                    "tool": "tasks.create",
                    "request_id": "request-123",
                    "status": "accepted",
                    "response": {"id": "google-task-456", "title": "Comprar leche"},
                }]
            },
            200,
        )

        execution = ToolExecution.objects.get(user=self.user)
        self.assertEqual(execution.conversation, conversation)
        self.assertEqual(execution.external_id, "google-task-456")
        self.assertEqual(execution.status, ToolExecution.Status.VERIFIED)
        self.assertEqual(execution.result["title"], "Comprar leche")

    def test_failed_execution_stores_error_without_foreign_user_data(self):
        _store_executions(
            self.user,
            None,
            {"resultados": [{
                "tool": "calendar.create_event",
                "status": "failed",
                "message": "No se pudo ejecutar",
            }]},
            502,
        )

        execution = ToolExecution.objects.get(user=self.user)
        self.assertEqual(execution.status, ToolExecution.Status.FAILED)
        self.assertEqual(execution.error_message, "No se pudo ejecutar")

    @patch("ai_api.views.ToolCallingBridge")
    def test_tool_calling_persists_user_and_assistant_messages(self, bridge_class):
        bridge_class.return_value.procesar.return_value = []

        response = self.client.post(
            reverse("tool-calling"),
            {"mensaje": "Hola"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        conversation = Conversation.objects.get(user=self.user)
        self.assertEqual(response.data["conversation_id"], conversation.pk)
        self.assertEqual(conversation.messages.count(), 2)
        self.assertEqual(
            list(conversation.messages.values_list("role", flat=True)),
            [ConversationMessage.Role.USER, ConversationMessage.Role.ASSISTANT],
        )

    def test_tool_calling_rejects_a_conversation_owned_by_another_user(self):
        conversation = Conversation.objects.create(user=self.other_user)

        response = self.client.post(
            reverse("tool-calling"),
            {"mensaje": "Hola", "conversation_id": conversation.pk},
            format="json",
        )

        self.assertEqual(response.status_code, 404)
