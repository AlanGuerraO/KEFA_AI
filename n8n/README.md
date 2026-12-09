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

## Google Calendar y Tasks por usuario KEFA

El workflow `workflows/kefa_calendar_tasks.json` obtiene un access token corto
del endpoint interno `POST /api/google/internal/access-token/` usando el ID KEFA
incluido por el backend. El refresh token queda cifrado en la base de datos de
KEFA; no se guarda en n8n ni en el archivo exportado.

Al importar el workflow en n8n:

1. Asigna al nodo **Webhook** su credencial HTTP Basic Auth existente.
2. Asigna al nodo **Get linked Google access token** la misma credencial HTTP
   Basic Auth. El backend valida esas credenciales con
   `N8N_BASIC_AUTH_USER` y `N8N_BASIC_AUTH_PASSWORD_FILE`.
3. Configura `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI`
   y `GOOGLE_TOKEN_ENCRYPTION_KEY` en el entorno del backend. La URI debe
   coincidir exactamente con la URI autorizada en Google Cloud.
4. Verifica que el endpoint del backend sea accesible para n8n en la red Docker
   como `http://backend:8000`.

El workflow no guarda ejecuciones exitosas, fallidas ni manuales para evitar
retener access tokens en el historial de ejecuciones de n8n.

El backend genera una huella por usuario, herramienta y parámetros para las
creaciones de eventos/tareas. Una acción equivalente ya aceptada en los últimos
5 minutos devuelve el resultado anterior; si sigue en proceso o el envío tuvo
resultado incierto, responde HTTP 409 sin repetir la llamada. Los resultados
inciertos se bloquean durante 15 minutos para permitir verificar Google antes
de reintentar. Después de la ventana, la misma acción explícita vuelve a estar
disponible.
