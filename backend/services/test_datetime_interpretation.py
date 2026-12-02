"""Pruebas del contrato temporal; no realizan llamadas externas."""
import unittest
from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

from orchestrator.parameter_validation import ParameterValidator
from services.tool_calling_service import _instructions


class DatetimeInterpretationTests(unittest.TestCase):
    def test_reference_clock_and_rules(self):
        fixed = datetime(2026, 12, 1, 21, 30, tzinfo=ZoneInfo('America/Mexico_City'))
        with patch.dict('os.environ', {'KEFA_TIMEZONE': 'America/Mexico_City'}):
            with patch('services.tool_calling_service.datetime') as clock:
                clock.now.return_value = fixed
                prompt = _instructions()
                clock.now.assert_called_once_with(ZoneInfo('America/Mexico_City'))
        for fragment in ('2026-12-01T21:30-06:00', 'pasado mañana suma dos',
                         'en dos horas', 'siguiente viernes', '17:00', '00:00',
                         'AM o PM', '30 de febrero', 'no inventes una hora'):
            with self.subTest(fragment=fragment):
                self.assertIn(fragment, prompt)

    def test_valid_dates(self):
        for value in ('2028-02-29T17:00:00-06:00', '2026-12-02T00:00Z',
                      '2026-12-02T10:30:05.123+05:30'):
            with self.subTest(value=value):
                self.assertIsNotNone(ParameterValidator._parse_datetime(value))

    def test_invalid_dates(self):
        for value in ('2026-02-30T10:00-06:00', '2026-12-01T24:00-06:00',
                      '2026-12-01T10:00', '2026-12-01', '2026-12-01T10:00+06:99',
                      '2026-12-01T10:00+24:00', '2026-12-01X10:00-06:00'):
            with self.subTest(value=value):
                self.assertIsNone(ParameterValidator._parse_datetime(value))

    def test_event_end_after_start_across_offsets(self):
        schema = {'properties': {'start': {'type': 'date-time'}, 'end': {'type': 'date-time'}}}
        result = ParameterValidator.validate({'start': '2026-12-01T10:00-06:00',
                                              'end': '2026-12-01T16:00Z'}, schema)
        self.assertFalse(result.valid)


if __name__ == '__main__':
    unittest.main()
