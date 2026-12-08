import unittest
from unittest.mock import Mock

from orchestrator.missing_parameters import clarification_for
from orchestrator.tool_calling_bridge import ToolCallingBridge
from orchestrator.decision_flow import DecisionType


class MissingParametersTests(unittest.TestCase):
    def test_missing_title(self):
        self.assertIn('título', clarification_for('tasks.create', {}, ['tasks:write']))

    def test_blank_title(self):
        self.assertIn('título', clarification_for('tasks.create', {'title': '  '}, ['tasks:write']))

    def test_optional_due(self):
        self.assertIsNone(clarification_for('tasks.create', {'title': 'Leche'}, ['tasks:write']))

    def test_event_only_missing_end(self):
        question = clarification_for('calendar.create_event', {'title': 'Reunión', 'start': '2026-12-02T10:00:00-06:00'}, ['calendar:write'])
        self.assertIn('finalización', question)
        self.assertNotIn('título', question)
        self.assertNotIn('inicio', question)

    def test_permission_and_unknown(self):
        self.assertIsNone(clarification_for('tasks.create', {}, []))
        self.assertIsNone(clarification_for('unknown', {}, ['tasks:write']))

    def test_invalid_nonmissing_value(self):
        self.assertIsNone(clarification_for('tasks.create', {'title': 3}, ['tasks:write']))

    def test_bridge_clarifies_and_blocks_other_actions(self):
        service = Mock()
        service.procesar.return_value = [
            {'type': 'tool_call', 'payload': {'tool': 'tasks.create', 'parameters': {'title': 'Leche'}}},
            {'type': 'error', 'code': 'ValidationError', 'tool': 'tasks.create', 'parameters': {}},
        ]
        results = ToolCallingBridge(service).procesar('Crea tareas', granted_permissions=['tasks:write'])
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]['decision'].decision, DecisionType.RESPOND)
        self.assertEqual(results[0]['status'], 'response')
        self.assertIn('título', results[0]['message'])
        self.assertNotIn('payload', results[0])

    def test_bridge_preserves_other_errors(self):
        service = Mock()
        service.procesar.return_value = [{'type': 'error', 'code': 'ValidationError', 'tool': 'tasks.create', 'parameters': {'title': 3}}]
        results = ToolCallingBridge(service).procesar('Crea tarea', granted_permissions=['tasks:write'])
        self.assertEqual(results[0]['decision'].decision, DecisionType.REJECT)
