from django.utils import timezone

from ai_api.models import ToolExecution


def start_tool_execution(user, conversation, payload):
    """Registra una ejecución antes de enviarla a n8n."""
    if not isinstance(payload, dict):
        raise ValueError("Payload de ejecución inválido.")

    tool_name = payload.get("tool")
    parameters = payload.get("parameters", {})

    if not isinstance(tool_name, str) or not tool_name.strip():
        raise ValueError("Nombre de herramienta inválido.")

    if not isinstance(parameters, dict):
        raise ValueError("Parámetros de herramienta inválidos.")

    return ToolExecution.objects.create(
        user=user,
        conversation=conversation,
        tool_name=tool_name,
        parameters=parameters,
        status="pending",
    )


def finish_tool_execution(
    execution,
    execution_status,
    result=None,
    error_message="",
    http_status=None,
):
    """Guarda el resultado final de recepción o el error."""
    execution.status = execution_status
    execution.result = result
    execution.error_message = error_message
    execution.http_status = http_status
    execution.finished_at = timezone.now()

    execution.save(update_fields=[
        "status",
        "result",
        "error_message",
        "http_status",
        "finished_at",
    ])

    return execution
