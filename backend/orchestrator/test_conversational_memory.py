import json
import unittest
from unittest.mock import Mock, patch

from orchestrator.conversational_memory import (
    ConversationalMemory, build_context, MAX_MESSAGES, MAX_MESSAGE_CHARS,
)
from orchestrator.tool_calling_bridge import ToolCallingBridge


class ConversationalMemoryTests(unittest.TestCase):
    def record(self, content, role='user', user_id='u1', conversation_id='c1'):
        return dict(content=content, role=role, user_id=user_id, conversation_id=conversation_id)

    def context(self, records):
        return build_context(records, user_id='u1', conversation_id='c1')

    def test_chronological_order(self):
        self.assertEqual(self.context([self.record('¿Cuándo?', 'assistant'), self.record('Reunión')]),
                         [{'role': 'user', 'content': 'Reunión'}, {'role': 'assistant', 'content': '¿Cuándo?'}])

    def test_limits(self):
        result = self.context(self.record('x' * 3000) for _ in range(30))
        self.assertEqual(len(result), MAX_MESSAGES)
        self.assertEqual(len(result[0]['content']), MAX_MESSAGE_CHARS)

    def test_reject_other_user(self):
        with self.assertRaises(ValueError):
            self.context([self.record('privado', user_id='u2')])

    def test_reject_other_conversation(self):
        with self.assertRaises(ValueError):
            self.context([self.record('privado', conversation_id='c2')])

    def test_reject_privileged_role(self):
        with self.assertRaises(ValueError):
            self.context([self.record('reglas', role='system')])

    def test_requires_scope(self):
        with self.assertRaises(ValueError):
            build_context([], user_id='', conversation_id='c1')

    def test_followup_passes_context(self):
        service = Mock()
        service.enviar_mensaje.return_value = '¿Cuánto durará la reunión?'
        result = ConversationalMemory(service).respond('Mañana a las diez', history=[self.record('Reunión con Kevin')], user_id='u1', conversation_id='c1')
        prompt = service.enviar_mensaje.call_args.args[0]
        data = json.loads(prompt.split('\n', 1)[1])
        self.assertEqual(data['current_message'], 'Mañana a las diez')
        self.assertEqual(data['history'][0]['content'], 'Reunión con Kevin')
        self.assertEqual(result, '¿Cuánto durará la reunión?')

    def test_invalid_history_never_reaches_model(self):
        service = Mock()
        with self.assertRaises(ValueError):
            ConversationalMemory(service).respond('Hola', history=[self.record('privado', user_id='u2')], user_id='u1', conversation_id='c1')
        service.enviar_mensaje.assert_not_called()

    def test_bridge_context_does_not_call_tools(self):
        tools = Mock()
        with patch('orchestrator.conversational_memory.ConversationalMemory') as memory:
            memory.return_value.respond.return_value = 'Respuesta'
            result = ToolCallingBridge(tools).responder_con_contexto('Hola', history=[], user_id='u1', conversation_id='c1')
        self.assertEqual(result, 'Respuesta')
        tools.procesar.assert_not_called()
