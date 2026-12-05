# n8n — Workflows de KEFA AI

Esta carpeta contiene los workflows de n8n exportados como JSON, según la estructura definida en la Biblia del Proyecto (sección 15).

## Regla operativa: sanitización antes de comitear

Los exports de n8n (`n8n/workflows/*.json`) **sí se versionan en Git**, a diferencia de `.env` o credenciales sueltas. Sin embargo, un export de n8n puede incluir credenciales embebidas en el JSON (tokens de OAuth, API keys de servicios conectados, etc.) si no se sanitizan antes de exportar.

**Antes de comitear cualquier workflow nuevo o modificado:**

1. Exportar el workflow desde n8n.
2. Abrir el JSON y verificar manualmente que no existan valores de credenciales embebidos (buscar campos como `apiKey`, `token`, `accessToken`, `password`, `clientSecret`, etc. con valores reales en lugar de referencias).
3. Si n8n embebió una credencial real, reemplazarla por una referencia a la credencial gestionada dentro de n8n (credential reference), no por el valor en texto plano.
4. Solo después de confirmar que el JSON está limpio, agregarlo al commit.

Este paso es parte del checklist obligatorio en `.github/PULL_REQUEST_TEMPLATE.md` para cualquier PR que modifique `n8n/workflows/`.

## Responsable

Según la Biblia del Proyecto (sección 9), la automatización e integraciones (n8n, webhooks) es responsabilidad principal del Integrante 3 (Eric), pero la verificación de sanitización aplica a cualquier persona que exporte o modifique un workflow.

## Integración de Gmail


## Integración de Gmail

### Implementación

- Workflow: n8n/workflows/kefa_gmail.json (18 nodos).
- Autenticación mediante Basic Auth y OAuth 2.0.
- Conexión desde Django mediante N8N_GMAIL_WEBHOOK_URL.
- Calendar y Tasks conservan su webhook original.

### Herramientas

- gmail.list_emails: listar correos.
- gmail.search_emails: buscar correos.
- gmail.read_email: recuperar correos.
- gmail.send_email: envío actualmente bloqueado.

### Configuración

- Importar el workflow y asignar las credenciales correspondientes en n8n.
- Webhook de producción: http://n8n:5678/webhook/kefa-gmail
- Webhook de pruebas: http://n8n:5678/webhook-test/kefa-gmail

### Resultados del 05/12/2026

- Listado real: HTTP 200, 10 correos.
- Búsqueda real: HTTP 200, 1 coincidencia.
- Lectura real: HTTP 200.
- Búsqueda sin coincidencias: HTTP 200.
- Correo inexistente: HTTP 404.
- Autenticación incorrecta o ausente: HTTP 401.
- Herramienta no permitida: HTTP 400.
- Envío no autorizado: HTTP 403.
- Pruebas unitarias del cliente: 9/9 aprobadas.
- Pruebas del catálogo y orquestador: 128/128 aprobadas en 0.085 segundos.
- Exportación sanitizada sin referencias a credenciales ni datos fijados.

### Pendientes

- Integración completa con el orquestador y la API.
- Vinculación y aislamiento de cuentas por usuario.
- Envío confirmado y prueba real de envío.
- Rotación coordinada de la credencial Basic Auth expuesta.
- Revisión del almacenamiento de datos sensibles en n8n.
- Pruebas reales de regresión de Calendar y Tasks.
- Publicación del workflow.

El workflow permanece sin publicar.

Responsable: Eric Alan Ramírez Ávila - Integrante 3.

### Protección de datos de ejecución - 05/12/2026

- Se deshabilitó el almacenamiento de ejecuciones exitosas, fallidas y manuales del workflow de Gmail.
- Se deshabilitó explícitamente el almacenamiento del progreso de ejecución.
- Se verificó la persistencia de la configuración desde la interfaz de n8n.
- Se incorporó la configuración de seguridad al JSON versionado.
- Calendar y Tasks conservan su configuración original.
- Pendiente: verificar el almacenamiento efectivo, revisar las ejecuciones anteriores y rotar la credencial Basic Auth.

## Pruebas de regresion - 05/12/2026

- Google Tasks: HTTP 200 y tarea real verificada.
- Google Calendar: error HTTP 500 por credencial OAuth que requeria reconexion. Autorizacion renovada y evento real confirmado por el integrante 3.
- Gmail: listado, busqueda y lectura verificados mediante webhook de prueba.
- Envio no autorizado de Gmail: bloqueado correctamente con HTTP 403.
- Pendientes: envio autorizado, vinculacion de usuarios de Telegram, pruebas desde Telegram y rotacion coordinada de Basic Auth.
