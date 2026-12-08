import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

from orchestrator.confirmation_request import create_confirmation_request
from orchestrator.confirmation_store import ConfirmationStore
from orchestrator.confirmation_validator import ConfirmationValidator
from orchestrator.tool_calling_bridge import ToolCallingBridge


class SmartConfirmationTests(unittest.TestCase):
    def setUp(self):
        self.store = ConfirmationStore()
        self.params = {"event_id": "evento_123"}
        self.request = create_confirmation_request("calendar.delete_event", self.params)
        self.store.save(self.request, "user1")
        self.validator = ConfirmationValidator(self.store)

    def validate(self, response="confirmar", tool="calendar.delete_event", params=None, user="user1"):
        return self.validator.validate(self.request.request_id, tool,
                                       self.params if params is None else params, response, user)

    def test_snapshot(self):
        self.request.parameters["event_id"] = "otro"
        self.store.get(self.request.request_id).parameters["event_id"] = "tercero"
        self.assertEqual(self.store.get(self.request.request_id).parameters, self.params)
        self.assertFalse(self.validate(params={"event_id": "otro"}))
        self.assertTrue(self.validate())

    def test_ambiguous(self):
        for response in ("sí", "confirmar y borrar otro", "", "no sé"):
            self.assertFalse(self.validate(response=response))
        self.assertTrue(self.validate())

    def test_wrong_tool_and_user(self):
        self.assertFalse(self.validate(tool="herramienta_ñ"))
        self.assertFalse(self.validate(user="user2"))
        self.assertTrue(self.validate())
        self.assertFalse(self.validate())

    def test_cancel(self):
        self.assertFalse(self.validate(response="cancelar"))
        self.assertFalse(self.validate())

    def test_expired(self):
        with patch("orchestrator.confirmation_store.datetime") as clock:
            clock.now.return_value = datetime.now(timezone.utc) + timedelta(minutes=6)
            self.assertFalse(self.validate())
        self.assertIsNone(self.store.get(self.request.request_id))

    def test_preview(self):
        service = Mock()
        service.procesar.return_value = [{"type": "error", "tool": "calendar.delete_event",
                                          "parameters": self.params, "code": "ConfirmationRequiredError"}]
        with patch("orchestrator.tool_calling_bridge.confirmation_store", self.store):
            result = ToolCallingBridge(service).procesar("Elimina evento", user_id="user1")[0]
        self.assertEqual(result["status"], "not_prepared")
        self.assertIn("evento_123", result["decision"].reason)
        self.assertIn("calendar.delete_event", result["decision"].reason)
        self.assertNotIn("payload", result)
