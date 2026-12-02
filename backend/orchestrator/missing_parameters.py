"""Build clarification questions from the authoritative tool schema."""
from tool_catalog.catalog import get_tool
from tool_catalog.permissions import is_allowed

_LABELS = {
    'title': 'el título', 'start': 'la fecha y hora de inicio',
    'end': 'la fecha y hora de finalización o la duración',
    'to': 'el destinatario', 'subject': 'el asunto', 'body': 'el mensaje',
    'query': 'qué correo deseas buscar', 'message_id': 'el identificador del correo',
}


def clarification_for(tool_name, parameters, permissions):
    """Return a question only for missing required fields of a permitted tool."""
    tool = get_tool(tool_name)
    if tool is None or not isinstance(parameters, dict) or not is_allowed(tool, permissions):
        return None
    missing = []
    for name in tool['parameters'].get('required', []):
        value = parameters.get(name)
        if value is None or (isinstance(value, str) and not value.strip()):
            missing.append(_LABELS.get(name, f'el parámetro {name}'))
    if not missing:
        return None
    return 'Para continuar, indícame: ' + '; '.join(missing) + '.'
