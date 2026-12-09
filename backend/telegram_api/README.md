# Integración de Telegram - KEFA AI

## 1. Información general

Responsable: Integrante 3 - Automatización e Integraciones.
Fecha: 3 de diciembre de 2026.
Rama: feature/telegram-integration.

Esta implementación establece la comunicación inicial entre
el bot de Telegram y el backend de KEFA AI mediante un
webhook protegido y un túnel HTTPS de ngrok.

## 2. Objetivo

Permitir que el backend reciba mensajes provenientes de
Telegram, valide su autenticidad y envíe respuestas al
usuario mediante la API oficial de Telegram.

Esta implementación constituye la primera etapa de la
integración de Telegram con el orquestador de KEFA AI.

## 3. Tecnologías utilizadas

- Python.
- Django.
- Docker y Docker Compose.
- Telegram Bot API.
- ngrok 3.39.13.
- urllib.
- unittest.mock.
- Git y GitHub.

No se instalaron dependencias adicionales de Python.

## 4. Arquitectura implementada

Usuario de Telegram
        |
Telegram Bot API
        |
Túnel HTTPS de ngrok
        |
Webhook de Django
        |
Validación del secreto
        |
Procesamiento del mensaje
        |
Cliente de Telegram
        |
Telegram Bot API
        |
Respuesta al usuario

El webhook público termina en Django y no directamente
en n8n, respetando la arquitectura del proyecto.

La futura conexión con el orquestador permitirá utilizar
las herramientas autorizadas de n8n.

## 5. Estructura de archivos

backend/telegram_api/
    __init__.py
    admin.py
    apps.py
    models.py
    migrations/
    views.py
    urls.py
    telegram_client.py
    tests.py
    test_telegram_client.py
    README.md

Archivos adicionales modificados o creados:

- backend/config/urls.py
- backend/config/settings.py
- .env.example
- ngrok-telegram-policy.yml

### Responsabilidad de los archivos

telegram_client.py:
Envía mensajes mediante la API oficial de Telegram y
controla errores de comunicación.

views.py:
Recibe solicitudes, valida el secreto, procesa mensajes
privados y genera respuestas.

urls.py:
Define la ruta del webhook.

tests.py:
Contiene las pruebas automatizadas del webhook.

test_telegram_client.py:
Contiene las pruebas automatizadas del cliente.

ngrok-telegram-policy.yml:
Restringe el acceso público al endpoint autorizado.

## 6. Configuración de variables de entorno

Configurar en el archivo local .env:

TELEGRAM_BOT_TOKEN=<TOKEN_REAL>
TELEGRAM_WEBHOOK_SECRET=<SECRETO_ALEATORIO>

El token debe obtenerse del bot autorizado por el equipo.

Para generar un secreto seguro:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Guardar el secreto generado en .env y evitar compartirlo.

El archivo .env.example contiene únicamente valores
ficticios.

El archivo .env está excluido de Git mediante .gitignore.

Nunca subir tokens o secretos reales al repositorio.

## 7. Preparación del backend

Verificar que Docker esté funcionando:

```bash
docker compose ps
```

Después de configurar las variables de entorno,
recrear únicamente el contenedor del backend:

```bash
docker compose up -d --no-deps --force-recreate backend
```

Comprobar la configuración de Django:

```bash
docker exec kefa-backend python manage.py check
```

Comprobar el estado del backend:

```bash
curl -i http://localhost:8080/api/health/
```

Resultado esperado: HTTP 200.

Antes de habilitar el túnel público, configurar DEBUG=False
en el archivo .env y recrear el backend.

## 8. Configuración de ngrok

Verificar la instalación:

```bash
ngrok version
ngrok config check
```

Desde la raíz del repositorio, ejecutar:

```bash
ngrok http 8080 --traffic-policy-file=ngrok-telegram-policy.yml --inspect=false
```

Mantener esta terminal abierta durante las pruebas.

La política de ngrok está diseñada para:

- Permitir únicamente solicitudes HTTPS.
- Permitir únicamente el método POST.
- Restringir el acceso a /api/telegram/webhook/.
- Rechazar otras rutas públicas.
- Establecer localhost como encabezado Host.

La inspección de solicitudes de ngrok se deshabilita
para reducir la exposición de información.

Utilizar una segunda terminal para ejecutar los
comandos de configuración y pruebas.

## 9. Endpoint del webhook

Método: POST.

Ruta:

/api/telegram/webhook/

URL pública:

https://<DOMINIO_NGROK>/api/telegram/webhook/

Encabezado de autenticación:

X-Telegram-Bot-Api-Secret-Token

El valor debe coincidir con TELEGRAM_WEBHOOK_SECRET.

## 10. Registro del webhook

IMPORTANTE:

El bot es compartido por el equipo. Antes de registrar
o eliminar un webhook, coordinar su utilización con
los demás integrantes.

Consultar el estado actual:

```bash
docker exec kefa-backend python -c "import os,json,urllib.request; d=json.load(urllib.request.urlopen('https://api.telegram.org/bot'+os.environ['TELEGRAM_BOT_TOKEN']+'/getWebhookInfo',timeout=15)); print('WEBHOOK:',d['result']['url']); print('MENSAJES PENDIENTES:',d['result']['pending_update_count'])"
```

No reemplazar un webhook utilizado por otro integrante.

Si el bot está disponible y su uso fue coordinado,
registrar el webhook sustituyendo DOMINIO_NGROK
por el dominio HTTPS proporcionado por ngrok:

```bash
docker exec kefa-backend python -c "import os,json,urllib.request; p={'url':'https://DOMINIO_NGROK/api/telegram/webhook/','secret_token':os.environ['TELEGRAM_WEBHOOK_SECRET'],'allowed_updates':['message'],'drop_pending_updates':False}; r=urllib.request.Request('https://api.telegram.org/bot'+os.environ['TELEGRAM_BOT_TOKEN']+'/setWebhook',data=json.dumps(p).encode(),headers={'Content-Type':'application/json'},method='POST'); print(json.load(urllib.request.urlopen(r,timeout=15)))"
```

Resultado esperado:

Webhook was set.

## 11. Funcionamiento actual

Cuando el usuario envía /start, el bot responde:

¡Hola! Soy KEFA AI. Tu asistente virtual.

Cuando el usuario envía otro mensaje de texto privado,
el bot responde:

Tu mensaje fue recibido correctamente por el backend
de KEFA AI.

Actualmente estas respuestas son predefinidas.
Todavía no son generadas por Gemini.

Los mensajes de grupos y los mensajes sin texto
son ignorados.

## 12. Seguridad implementada

- Validación del secreto del webhook.
- Comparación mediante secrets.compare_digest.
- Rechazo de secretos vacíos o ficticios.
- Rechazo de tokens vacíos o ficticios.
- Restricción al método POST.
- Validación del formato JSON.
- Procesamiento exclusivo de mensajes privados.
- Validación del identificador del chat.
- Manejo controlado de errores de comunicación.
- Tiempo máximo de espera de 15 segundos en el cliente.
- Restricción de rutas públicas mediante ngrok.
- Exclusión de credenciales del repositorio.
- Ausencia de reintentos automáticos en el cliente.

El webhook utiliza csrf_exempt porque recibe solicitudes
externas de Telegram y no formularios del navegador.

La autenticación de este endpoint se realiza mediante
el secreto del webhook.

El secreto autentica la solicitud, pero no sustituye
la vinculación del usuario con una cuenta de KEFA AI.

## 13. Códigos de respuesta HTTP

200:
Solicitud procesada o mensaje no compatible ignorado.

400:
JSON inválido o formato incorrecto.

403:
Solicitud no autorizada.

405:
Método HTTP no permitido.

502:
No se pudo confirmar el envío de la respuesta a Telegram.

## 14. Pruebas automatizadas

Ejecutar:

```bash
docker exec kefa-backend python manage.py test telegram_api --verbosity 2
```

### Pruebas del webhook

1. Comando /start.
2. Error de comunicación.
3. Formato inválido.
4. Ignorar grupos.
5. Ignorar mensajes sin texto.
6. Ignorar texto vacío.
7. JSON inválido.
8. Mensaje privado.
9. Método GET.
10. Secreto correcto.
11. Secreto ficticio.
12. Secreto incorrecto.
13. Solicitud sin secreto.

### Pruebas del cliente

1. Envío correcto.
2. Error de conexión.
3. JSON inválido.
4. Respuesta rechazada.
5. Resultado ausente.
6. Resultado inválido.
7. Token ficticio.
8. Token vacío.

### Resultados comprobados

Fecha: 3 de diciembre de 2026.

- Pruebas del webhook: 13 aprobadas.
- Pruebas del cliente: 8 aprobadas.
- Total: 21 pruebas automatizadas aprobadas.
- Pruebas fallidas: 0.
- Tiempo de ejecución: 0.069 segundos.
- Errores de configuración de Django: 0.

Las pruebas utilizan respuestas simuladas y no realizan
solicitudes reales a Telegram.

## 15. Pruebas reales realizadas

Se verificó:

- Conexión con la API oficial de Telegram mediante getMe.
- Identificación del bot KEFA_AI_bot.
- Funcionamiento del túnel HTTPS de ngrok.
- Bloqueo del acceso público a /api/health/.
- Rechazo de solicitudes sin secreto.
- Aceptación de solicitudes con el secreto correcto.
- Registro exitoso del webhook.
- Dos respuestas reales al comando /start.
- Una respuesta real a un mensaje de texto.
- Recepción de solicitudes HTTP 200 en los registros
  del backend.

Las pruebas reales del bot se realizaron antes de las
últimas mejoras del cliente y del webhook. Las mejoras
posteriores fueron verificadas mediante pruebas
automatizadas.

Se registraron 78 ejecuciones exitosas acumuladas,
incluyendo pruebas repetidas, manuales y automatizadas.

Esta cifra no representa 78 casos de prueba diferentes.

## 16. Cierre seguro de la conexión

Antes de detener ngrok, consultar el webhook actual.

Eliminarlo únicamente si sigue apuntando al túnel propio
y ningún otro integrante está utilizando el bot.

Sustituir DOMINIO_NGROK por el dominio propio:

```bash
docker exec kefa-backend python -c "import os,json,urllib.request; base='https://api.telegram.org/bot'+os.environ['TELEGRAM_BOT_TOKEN']; d=json.load(urllib.request.urlopen(base+'/getWebhookInfo',timeout=15)); assert d['result']['url']=='https://DOMINIO_NGROK/api/telegram/webhook/', 'El webhook cambio. No eliminar.'; r=urllib.request.Request(base+'/deleteWebhook',data=json.dumps({'drop_pending_updates':False}).encode(),headers={'Content-Type':'application/json'},method='POST'); print(json.load(urllib.request.urlopen(r,timeout=15)))"
```

La comprobación y eliminación son solicitudes separadas.
Coordinar el uso del bot para evitar cambios simultáneos.

No eliminar mensajes pendientes.

Consultar nuevamente el estado del webhook y verificar
que la URL esté vacía.

Finalmente, detener ngrok mediante Ctrl+C.

Durante las pruebas del 3 de diciembre de 2026 se
confirmó la eliminación del webhook y la existencia
de cero mensajes pendientes.

El token original del bot fue conservado.

## 17. Funcionalidades pendientes

- Vinculación de usuarios de Telegram con cuentas KEFA AI.
- Validación de permisos individuales.
- Integración de Telegram con el orquestador.
- Respuestas generadas mediante Gemini.
- Creación de tareas desde Telegram.
- Creación de eventos desde Telegram.
- Integración de Gmail mediante n8n.
- Historial de conversaciones.
- Prevención de operaciones y mensajes duplicados.
- Confirmación de acciones sensibles.
- Verificación de resultados reales de herramientas.

No se deben habilitar operaciones sobre servicios de
Google desde Telegram sin resolver la identificación
y autorización de los usuarios.

Telegram puede reenviar solicitudes cuando no recibe
una respuesta exitosa. La prevención de duplicados
todavía no está implementada.

Esta implementación corresponde a una primera etapa
funcional y no debe considerarse lista para producción.

## 18. Control de versiones

Rama de trabajo:

feature/telegram-integration

Destino de integración:

develop

Los cambios deben enviarse mediante un Pull Request
para su revisión por el equipo.

No incluir archivos .env, tokens, secretos ni
credenciales reales.

## 19. Conclusión

Se estableció correctamente la comunicación inicial
entre Telegram y el backend de KEFA AI.

La implementación permite recibir mensajes privados,
validar solicitudes y responder mediante la API oficial
de Telegram.

Se incorporaron medidas de seguridad y 21 pruebas
automatizadas aprobadas.

La siguiente etapa consiste en integrar el orquestador
cuando esté disponible la vinculación segura de usuarios
y continuar con las integraciones de n8n.
