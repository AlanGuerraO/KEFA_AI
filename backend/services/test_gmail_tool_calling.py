import unittest
from unittest.mock import Mock

from services.tool_calling_service import ToolCallingService, build_gemini_tools, GMAIL_TOOLS
from tool_catalog.catalog import get_tool
from tool_catalog.registry import prepare_tool_call
from tool_catalog.errors import ConfirmationRequiredError, ValidationError


class GmailToolCallingTests(unittest.TestCase):
    def propose(self, name, args, permissions=(), preview=True):
        client = Mock()
        client.generate_content.return_value = {"candidates": [{"content": {"parts": [
            {"functionCall": {"name": name, "args": args}}
        ]}}]}
        service = ToolCallingService(client=client, provider="gemini", gmail_preview=preview)
        result = service.procesar("Solicitud de prueba", granted_permissions=permissions)[0]
        return result, client

    def test_default_unchanged(self):
        self.assertEqual(set(build_gemini_tools()[1].values()), {"tasks.create", "calendar.create_event"})
        result, _ = self.propose("gmail__list_emails", {}, ["gmail:read"], False)
        self.assertEqual(result["code"], "unknown_tool")

    def test_preview_read_operations(self):
        for name, args in [("list_emails", {}), ("search_emails", {"query": "is:unread"}),
                           ("read_email", {"message_id": "real-id"})]:
            with self.subTest(name=name):
                result, client = self.propose("gmail__" + name, args, ["gmail:read"])
                self.assertEqual(result["status"], "prepared")
                self.assertEqual(result["payload"]["tool"], "gmail." + name)
                self.assertIn("gmail__send_email", client.generate_content.call_args.kwargs["system_instruction"])
        self.assertEqual(len(GMAIL_TOOLS), 4)

    def test_permission_denied(self):
        result, _ = self.propose("gmail__read_email", {"message_id": "id"})
        self.assertEqual(result["code"], "PermissionDeniedError")

    def test_missing_query_or_id(self):
        for name in ("search_emails", "read_email"):
            result, _ = self.propose("gmail__" + name, {}, ["gmail:read"])
            self.assertEqual(result["code"], "ValidationError")

    def test_send_requires_confirmation(self):
        args = {"to": "test@example.invalid", "subject": "Prueba", "body": "Hola"}
        result, _ = self.propose("gmail__send_email", args, ["gmail:send"])
        self.assertEqual(result["code"], "ConfirmationRequiredError")
        self.assertTrue(get_tool("gmail.send_email")["risk"]["requires_confirmation"])
        with self.assertRaises(ConfirmationRequiredError):
            prepare_tool_call("gmail.send_email", args, ["gmail:send"])
        result, _ = self.propose("gmail__send_email", args, ["gmail:read"])
        self.assertEqual(result["code"], "PermissionDeniedError")

    def test_send_invalid_arguments(self):
        valid = {"to": "test@example.invalid", "subject": "Prueba", "body": "Hola"}
        for args in ({**valid, "to": "invalid"}, {**valid, "subject": "A\nB"},
                     {**valid, "body": " "}, {**valid, "confirmed": True}):
            with self.assertRaises(ValidationError):
                prepare_tool_call("gmail.send_email", args, ["gmail:send"])
