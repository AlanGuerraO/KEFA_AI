"""Segunda barrera para la creación automática de registros externos.

Gemini decide si conversar o proponer una herramienta. Esta comprobación
conservadora exige una orden de creación reconocible antes de invocar n8n.
No sustituye los permisos, validaciones y restricciones del catálogo.
"""
import re
import unicodedata

_CREATE = (
    r"(?:crea(?:me|r)?|crees|agrega(?:me|r)?|agregues|anota(?:me|r)?|anotes|apunta(?:me|r)?|apuntes|"
    r"registra(?:me|r)?|registres|agenda(?:me|r)?|agendes|programa(?:me|r)?|programes|"
    r"pon(?:me|er)?|recuerda(?:me|r)?|haz|anade(?:me|r)?|"
    r"crear|agendar|programar|registrar|recordar)"
)
_REQUEST = re.compile(
    r"^(?:(?:hola|oye|hey|kefa|por favor|favor de|buenas|asistente)[,\s]+)*"
    r"(?:(?:me\s+)?(?:puedes|podrias|podrias por favor|quiero|necesito|quisiera)\s+"
    r"(?:que\s+)?(?:me\s+)?)?"
    + _CREATE + r"\b",
    flags=re.IGNORECASE,
)
_QUESTION_ABOUT = re.compile(
    r"^(?:como|cuando|donde|por que|que|cuales?|explica|dime|ensename|ayudame a entender)\b",
    re.IGNORECASE,
)
_TASK = re.compile(r"\b(?:tarea(?:s)?|pendiente(?:s)?|recordatorio(?:s)?|google tasks)\b")
_CALENDAR = re.compile(r"\b(?:evento(?:s)?|cita(?:s)?|reunion(?:es)?|calendario|google calendar)\b")


def normalize_text(message):
    text = unicodedata.normalize("NFKD", message.casefold())
    return "".join(char for char in text if not unicodedata.combining(char)).strip(" \t\r\n¿?¡!")


# Los verbos de correo se reconocen sin autorizar su ejecución.
_MAIL = re.compile(r"\b(?:correo(?:s)?|email(?:s)?|e-mail(?:s)?|gmail)\b")
_MAIL_REQUEST = re.compile(
    r"^(?:(?:hola|oye|hey|kefa|por favor|favor de|buenas|asistente)[,\s]+)*"
    r"(?:(?:me\s+)?(?:puedes|podrias|quiero|necesito|quisiera)\s+(?:que\s+)?(?:me\s+)?)?"
    r"(?:busca(?:r)?|lee|leer|lista(?:r)?|muestra|revisa(?:r)?|envia(?:r)?|manda(?:r)?)\b"
)
_TASK_VERB = re.compile(r"^recuerda(?:me|r)?\b")
_EVENT_VERB = re.compile(r"^(?:agenda(?:me|r)?|agendes|programa(?:me|r)?|programes)\b")
_NEGATION = re.compile(r"\b(?:no|nunca|jamas)\s+(?:me\s+)?(?:crea\w*|crees|agenda\w*|programa\w*|recuerda\w*|envia\w*|anota\w*)\b")
_EXPLANATION = re.compile(r"\b(?:como|por que)\s+(?:puedo|podria|debo|se puede|crear|hacer|funciona)\b")


def classify_intent(message):
    """Clasificación conservadora para verificar la propuesta del modelo.

    No es una autorización ni sustituye la validación de parámetros.
    """
    if not isinstance(message, str) or not message.strip():
        return "ambiguous"
    text = normalize_text(message)
    if _QUESTION_ABOUT.match(text) or _EXPLANATION.search(text):
        return "conversation"
    if _NEGATION.search(text):
        return "ambiguous"
    if _MAIL_REQUEST.match(text) and _MAIL.search(text):
        return "email"
    request = _REQUEST.match(text)
    if not request:
        return "conversation"
    task_hint = bool(_TASK.search(text))
    calendar_hint = bool(_CALENDAR.search(text))
    if task_hint and calendar_hint:
        return "ambiguous"
    # Un correo en una tarea puede ser su contenido, no otra acción.
    verb = re.search(_CREATE + r"\b$", request.group())
    verb = verb.group() if verb else ""
    if _TASK_VERB.match(verb):
        return "task"
    if task_hint:
        return "task" if not _EVENT_VERB.match(verb) else "ambiguous"
    if calendar_hint or _EVENT_VERB.match(verb):
        return "event"
    return "ambiguous"


def allows_automatic_creation(message, tool_name):
    """Solo permite una creación cuya categoría coincide con la orden."""
    expected = {"tasks.create": "task", "calendar.create_event": "event"}
    return tool_name in expected and classify_intent(message) == expected[tool_name]
