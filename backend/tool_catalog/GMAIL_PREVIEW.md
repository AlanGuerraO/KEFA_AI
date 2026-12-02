# Contrato provisional Gmail — IA y orquestador

La API web conserva las dos herramientas actuales. `gmail_preview=True` es exclusivamente una opción de construcción del servicio para pruebas aisladas, no un parámetro HTTP ni un permiso. No activar en producción hasta completar integración y seguridad.

| Tool | Parámetros obligatorios | Permiso |
| --- | --- | --- |
| gmail.list_emails | ninguno | gmail:read |
| gmail.search_emails | query | gmail:read |
| gmail.read_email | message_id | gmail:read |
| gmail.send_email | to, subject, body | gmail:send |

El envío requiere confirmación explícita y el destinatario es una sola dirección. Los nombres de Gemini usan `__` en lugar de `.`. El payload preparado sigue el contrato existente (`tool`, `parameters`, `execution`). No contiene credenciales.

Pendiente de coordinación: Eric debe acordar nombres, parámetros y resultados reales del workflow; Kevin debe implementar permisos Django, selección de cuenta por usuario, aislamiento de datos y ejecución confirmada. La API actual bloquea acciones automáticas distintas de creación de tareas/eventos. Antes de habilitar Gmail, implementar una política de despacho específica y confirmación con revisión de destinatario, asunto y cuerpo; no aceptar confirmación desde el modelo. No tratar una recepción de n8n como resultado real. No registrar cuerpos de correo ni credenciales en logs.

Pruebas aisladas desde backend: `python -m unittest services.test_gmail_tool_calling services.test_tool_calling_service -v`.
