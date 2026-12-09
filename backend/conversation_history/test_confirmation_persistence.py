from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from conversation_history.models import PendingConfirmation
from orchestrator.confirmation_request import create_confirmation_request
from orchestrator.confirmation_store import PersistentConfirmationStore


User = get_user_model()


class PersistentConfirmationStoreTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="confirmation-owner",
            email="confirmation-owner@example.com",
            password="PasswordPrueba123!",
        )
        self.other_user = User.objects.create_user(
            username="confirmation-other",
            email="confirmation-other@example.com",
            password="PasswordPrueba123!",
        )
        self.request = create_confirmation_request(
            "calendar.delete_event",
            {"event_id": "event-123"},
        )
        self.store = PersistentConfirmationStore()
        self.store.save(self.request, user_id=str(self.user.pk))

    def test_request_survives_a_new_store_instance(self):
        request = PersistentConfirmationStore().get(self.request.request_id)

        self.assertEqual(request.request_id, self.request.request_id)
        self.assertEqual(request.parameters, {"event_id": "event-123"})

    def test_request_is_scoped_to_the_linked_kefa_user(self):
        self.assertIsNone(
            self.store.get_for_user(
                self.request.request_id,
                str(self.other_user.pk),
            )
        )
        self.assertIsNone(
            self.store.consume(
                self.request.request_id,
                str(self.other_user.pk),
                tool_name=self.request.tool_name,
                parameters=self.request.parameters,
            )
        )
        self.assertEqual(
            PendingConfirmation.objects.get(pk=self.request.request_id).status,
            PendingConfirmation.Status.PENDING,
        )

    def test_decision_is_persisted_and_request_cannot_be_reused(self):
        consumed = PersistentConfirmationStore().consume(
            self.request.request_id,
            str(self.user.pk),
            tool_name=self.request.tool_name,
            parameters=self.request.parameters,
            decision=PendingConfirmation.Status.REJECTED,
        )

        self.assertIsNotNone(consumed)
        record = PendingConfirmation.objects.get(pk=self.request.request_id)
        self.assertEqual(record.status, PendingConfirmation.Status.REJECTED)
        self.assertIsNotNone(record.decided_at)
        self.assertIsNone(
            self.store.consume(
                self.request.request_id,
                str(self.user.pk),
                tool_name=self.request.tool_name,
                parameters=self.request.parameters,
            )
        )

    def test_expired_request_is_marked_in_database(self):
        PendingConfirmation.objects.filter(pk=self.request.request_id).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )

        self.assertIsNone(self.store.get(self.request.request_id))
        self.assertEqual(
            PendingConfirmation.objects.get(pk=self.request.request_id).status,
            PendingConfirmation.Status.EXPIRED,
        )
