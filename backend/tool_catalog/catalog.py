"""Catálogo autorizado de herramientas de KEFA AI.

La IA puede proponer una tool, pero nunca ejecutarla directamente. El backend
usa este catálogo como fuente de verdad para validar nombre, parámetros,
permisos, riesgo y confirmación antes de enviar la acción a n8n.
"""

from copy import deepcopy


def _tool(name, description, category, parameters, required_permissions,
          risk_level, requires_confirmation=False):
    return {
        "name": name,
        "description": description,
        "category": category,
        "parameters": {
            "type": "object",
            "properties": parameters,
            "required": required_permissions.get("required_parameters", []),
            "additionalProperties": False,
        },
        "permissions": required_permissions.get("permissions", []),
        "risk": {
            "level": risk_level,
            "requires_confirmation": requires_confirmation,
        },
        "execution": {
            "method": "n8n",
            "status": "cataloged",
        },
    }


TOOL_CATALOG = [
    _tool(
        "calendar.create_event",
        ("Crea un evento en Google Calendar para reservar tiempo: citas, reuniones o "
         "actividades que el usuario pide agendar. Requiere inicio y fin. "
         "No usar para pendientes con fecha de vencimiento. Si el destino es ambiguo, "
         "pregunta si quiere una tarea o un evento antes de proponer una herramienta."),
        "calendar",
        {
            "title": {"type": "string", "minLength": 1, "maxLength": 200},
            "start": {"type": "date-time"},
            "end": {"type": "date-time"},
            "description": {"type": "string", "maxLength": 2000},
        },
        {"required_parameters": ["title", "start", "end"],
         "permissions": ["calendar:write"]},
        "medium",
    ),
    _tool(
        "calendar.get_events",
        "Consulta eventos de Google Calendar dentro de un rango de tiempo.",
        "calendar",
        {
            "start": {"type": "date-time"},
            "end": {"type": "date-time"},
        },
        {"required_parameters": ["start", "end"],
         "permissions": ["calendar:read"]},
        "low",
    ),
    _tool(
        "calendar.update_event",
        "Actualiza los datos de un evento existente.",
        "calendar",
        {
            "event_id": {"type": "string", "minLength": 1, "maxLength": 200},
            "title": {"type": "string", "minLength": 1, "maxLength": 200},
            "start": {"type": "date-time"},
            "end": {"type": "date-time"},
            "description": {"type": "string", "maxLength": 2000},
        },
        {"required_parameters": ["event_id"],
         "permissions": ["calendar:write"]},
        "medium",
    ),
    _tool(
        "calendar.delete_event",
        "Elimina un evento existente de Google Calendar.",
        "calendar",
        {
            "event_id": {"type": "string", "minLength": 1, "maxLength": 200},
        },
        {"required_parameters": ["event_id"],
         "permissions": ["calendar:write"]},
        "high",
        True,
    ),
    _tool(
        "tasks.create",
        ("Crea una tarea en Google Tasks para un pendiente por completar, como comprar, "
         "estudiar o entregar un proyecto. La fecha de vencimiento es opcional. "
         "Una fecha u hora no convierte un pendiente en evento. No usar para reservar "
         "tiempo en el calendario ni prometer una alarma a una hora exacta."),
        "tasks",
        {
            "title": {"type": "string", "minLength": 1, "maxLength": 500},
            "notes": {"type": "string", "maxLength": 5000},
            "due": {"type": "date-time"},
        },
        {"required_parameters": ["title"],
         "permissions": ["tasks:write"]},
        "medium",
    ),
    _tool(
        "tasks.list",
        "Consulta las tareas del usuario.",
        "tasks",
        {
            "completed": {"type": "boolean"},
        },
        {"required_parameters": [], "permissions": ["tasks:read"]},
        "low",
    ),
    _tool(
        "tasks.complete",
        "Marca una tarea de Google Tasks como completada.",
        "tasks",
        {
            "task_id": {"type": "string", "minLength": 1, "maxLength": 200},
        },
        {"required_parameters": ["task_id"],
         "permissions": ["tasks:write"]},
        "medium",
    ),
    _tool(
        "tasks.delete",
        "Elimina una tarea existente de Google Tasks.",
        "tasks",
        {
            "task_id": {"type": "string", "minLength": 1, "maxLength": 200},
        },
        {"required_parameters": ["task_id"],
         "permissions": ["tasks:write"]},
        "high",
        True,
    ),
    _tool(
        "gmail.list_emails", "Lista correos recientes del usuario.", "gmail",
        {}, {"required_parameters": [], "permissions": ["gmail:read"]}, "low",
    ),
    _tool(
        "gmail.search_emails", "Busca correos usando una consulta de Gmail.", "gmail",
        {"query": {"type": "string", "minLength": 1, "maxLength": 500}},
        {"required_parameters": ["query"], "permissions": ["gmail:read"]}, "low",
    ),
    _tool(
        "gmail.read_email", "Lee un correo por su ID real, nunca inventado.", "gmail",
        {"message_id": {"type": "string", "minLength": 1, "maxLength": 200}},
        {"required_parameters": ["message_id"], "permissions": ["gmail:read"]}, "low",
    ),
    _tool(
        "gmail.send_email", "Propone enviar un correo a un destinatario; requiere confirmación.", "gmail",
        {
            "to": {"type": "string", "minLength": 1, "maxLength": 254},
            "subject": {"type": "string", "minLength": 1, "maxLength": 200},
            "body": {"type": "string", "minLength": 1, "maxLength": 10000},
        },
        {"required_parameters": ["to", "subject", "body"], "permissions": ["gmail:send"]},
        "high", True,
    ),
    _tool(
        "notion.create_page",
        "Crea una página en Notion.",
        "notion",
        {
            "title": {"type": "string", "minLength": 1, "maxLength": 200},
            "content": {"type": "string", "minLength": 1, "maxLength": 10000},
            "parent_id": {"type": "string", "minLength": 1, "maxLength": 200},
        },
        {"required_parameters": ["title", "content", "parent_id"],
         "permissions": ["notion:write"]},
        "medium",
    ),
    _tool(
        "notion.search",
        "Busca páginas de Notion por texto.",
        "notion",
        {
            "query": {"type": "string", "minLength": 1, "maxLength": 500},
        },
        {"required_parameters": ["query"],
         "permissions": ["notion:read"]},
        "low",
    ),
    _tool(
        "notion.update_page",
        "Actualiza el contenido de una página existente de Notion.",
        "notion",
        {
            "page_id": {"type": "string", "minLength": 1, "maxLength": 200},
            "title": {"type": "string", "minLength": 1, "maxLength": 200},
            "content": {"type": "string", "minLength": 1, "maxLength": 10000},
        },
        {"required_parameters": ["page_id", "content"],
         "permissions": ["notion:write"]},
        "medium",
    ),
]


def get_tool(name):
    """Devuelve una copia de la definición de una tool para evitar mutaciones."""
    for tool in TOOL_CATALOG:
        if tool["name"] == name:
            return deepcopy(tool)
    return None


def list_tools(category=None):
    """Lista las herramientas autorizadas, opcionalmente por categoría."""
    tools = TOOL_CATALOG if category is None else [
        tool for tool in TOOL_CATALOG if tool["category"] == category
    ]
    return deepcopy(tools)
