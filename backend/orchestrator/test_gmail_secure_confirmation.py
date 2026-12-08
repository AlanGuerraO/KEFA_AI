"""Pruebas sin red para la resolución de confirmaciones Gmail."""
import unittest
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from unittest.mock import patch

from orchestrator.confirmation_store import ConfirmationStore
from orchestrator.confirmation_request import ConfirmationRequest
from orchestrator.confirmed_action import (
    InvalidConfirmationError,
    resolve_gmail_confirmation,
)
from tool_catalog.catalog import get_tool


class GmailConfirmationTests(unittest.TestCase):
    def setUp(self):
        self.store = ConfirmationStore()
        self.user = "user1"
        self.permissions = ["gmail:send"]
        self.params = {"to": "test@example.com", "subject": "Prueba", "body": "Hola"}
        self.request = self.save("gmail.send_email", self.params)
        self.store_patch = patch(
            "orchestrator.confirmed_action.confirmation_store", self.store
        )
        self.store_patch.start()
        self.addCleanup(self.store_patch.stop)

    def save(self, tool, parameters):
        request = ConfirmationRequest(request_id=str(uuid4()), tool_name=tool,
                                      parameters=parameters, risk_level="high",
                                      message="Confirmar acción")
        self.store.save(request, self.user)
        return request

    def resolve(self, response="confirmar", user=None, permissions=None, request=None):
        return resolve_gmail_confirmation(
            (request or self.request).request_id,
            self.user if user is None else user,
            response,
            granted_permissions=self.permissions if permissions is None else permissions,
        )

    @patch("orchestrator.confirmed_action.prepare_tool_call")
    def test_confirm_once(self, prepare):
        prepare.return_value = {"tool": "gmail.send_email", "parameters": self.params}
        result = self.resolve()
        self.assertEqual(result["status"], "prepared")
        self.assertEqual(result["payload"]["parameters"], self.params)
        prepare.assert_called_once_with("gmail.send_email", self.params,
                                        granted_permissions=self.permissions, confirmed=True)
        with self.assertRaises(InvalidConfirmationError):
            self.resolve()
        prepare.assert_called_once()

    @patch("orchestrator.confirmed_action.prepare_tool_call")
    def test_cancel_and_replay(self, prepare):
        self.assertEqual(self.resolve("cancelar"), {"status": "cancelled"})
        with self.assertRaises(InvalidConfirmationError):
            self.resolve()
        prepare.assert_not_called()

    @patch("orchestrator.confirmed_action.prepare_tool_call")
    def test_wrong_user_cannot_cancel_or_confirm(self, prepare):
        for decision in ("cancelar", "confirmar"):
            with self.assertRaises(InvalidConfirmationError):
                self.resolve(decision, user="user2")
        self.assertIsNotNone(self.store.get(self.request.request_id))
        self.assertEqual(self.resolve("cancelar"), {"status": "cancelled"})

    @patch("orchestrator.confirmed_action.prepare_tool_call")
    def test_ambiguous_or_missing_permission(self, prepare):
        for decision in ("sí", "", "confirmar y enviar otro", True):
            with self.assertRaises(InvalidConfirmationError):
                self.resolve(decision)
        with self.assertRaises(InvalidConfirmationError):
            self.resolve(permissions=[])
        prepare.assert_not_called()
        self.assertIsNotNone(self.store.get(self.request.request_id))

    @patch("orchestrator.confirmed_action.prepare_tool_call")
    def test_wrong_tool(self, prepare):
        other = self.save("calendar.delete_event", {"event_id": "1"})
        for decision in ("confirmar", "cancelar"):
            with self.assertRaises(InvalidConfirmationError):
                self.resolve(decision, request=other)
        prepare.assert_not_called()
        self.assertIsNotNone(self.store.get(other.request_id))

    @patch("orchestrator.confirmed_action.prepare_tool_call")
    def test_missing_request(self, prepare):
        self.store.remove(self.request.request_id)
        with self.assertRaises(InvalidConfirmationError):
            self.resolve()
        prepare.assert_not_called()

    @patch("orchestrator.confirmed_action.prepare_tool_call")
    def test_catalog_failure_does_not_consume(self, prepare):
        prepare.side_effect = ValueError("Parámetros no válidos")
        with self.assertRaises(ValueError):
            self.resolve()
        self.assertIsNotNone(self.store.get(self.request.request_id))

    @patch("orchestrator.confirmed_action.prepare_tool_call")
    def test_expired_request(self, prepare):
        with patch("orchestrator.confirmation_store.datetime") as clock:
            clock.now.return_value = datetime.now(timezone.utc) + timedelta(days=1)
            with self.assertRaises(InvalidConfirmationError):
                self.resolve()
        prepare.assert_not_called()

    def test_real_catalog_when_available(self):
        if get_tool("gmail.send_email") is None:
            self.skipTest("Pendiente integración del catálogo Gmail")
        result = self.resolve()
        self.assertEqual(result["status"], "prepared")
        self.assertEqual(result["payload"]["tool"], "gmail.send_email")
        self.assertEqual(result["payload"]["parameters"], self.params)


if __name__ == "__main__":
    unittest.main()
