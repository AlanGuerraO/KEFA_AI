import unittest

from services.tool_calling_service import build_gemini_tools, build_claude_tools


class TaskEventDisambiguationTests(unittest.TestCase):
    def test_task_description_and_schema(self):
        for builder, schema_key in ((build_gemini_tools, "parameters"),
                                    (build_claude_tools, "input_schema")):
            with self.subTest(builder=builder.__name__):
                definitions, mapping = builder()
                task = next(t for t in definitions if mapping[t["name"]] == "tasks.create")
                self.assertIn("pendiente por completar", task["description"])
                self.assertIn("no convierte un pendiente en evento", task["description"])
                self.assertIn("alarma", task["description"])
                self.assertEqual(task[schema_key]["required"], ["title"])
                self.assertIn("due", task[schema_key]["properties"])

    def test_event_description_and_schema(self):
        for builder, schema_key in ((build_gemini_tools, "parameters"),
                                    (build_claude_tools, "input_schema")):
            with self.subTest(builder=builder.__name__):
                definitions, mapping = builder()
                event = next(t for t in definitions if mapping[t["name"]] == "calendar.create_event")
                self.assertIn("reservar tiempo", event["description"])
                self.assertIn("pregunta si quiere una tarea o un evento", event["description"])
                self.assertEqual(set(event[schema_key]["required"]), {"title", "start", "end"})
