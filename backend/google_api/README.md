# Vinculación backend de Google

El backend vincula una cuenta Google a cada usuario KEFA. El refresh token se
cifra con Fernet antes de guardarse en PostgreSQL. Los access tokens se piden
bajo demanda para n8n y no se guardan en KEFA.

## Preparación

1. En Google Cloud habilita Google Calendar API, Google Tasks API y Gmail API. La app solicita permisos Gmail de lectura y envío (gmail.readonly, gmail.send).
2. Configura un cliente OAuth de tipo aplicación web y agrega como URI de
   redirección exacta el valor de `GOOGLE_REDIRECT_URI`.
3. Configura `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI`
   y `GOOGLE_TOKEN_ENCRYPTION_KEY` en el entorno privado del backend.
4. Genera una clave Fernet con:

   ```bash
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```

   Conserva esta clave estable: cambiarla invalida los refresh tokens cifrados.

## Endpoints

- `POST /api/google/connect/` (JWT): devuelve `authorization_url`.
- `GET /api/google/callback/`: callback público, valida estado de un solo uso y
  completa el intercambio OAuth.
- `GET /api/google/status/` (JWT): devuelve solo el estado y correo vinculado.
- `DELETE /api/google/unlink/` (JWT): revoca y elimina el vínculo del usuario.
- `POST /api/google/internal/access-token/`: ruta interna autenticada con HTTP
  Basic Auth de n8n; recibe `user_id` y entrega un access token corto.

La solicitud OAuth usa `state`, PKCE y acceso offline, con scopes para identidad,
Calendar events, Google Tasks y Gmail (lectura y envío). El flujo de n8n asociado está en
`n8n/workflows/kefa_calendar_tasks.json`; configura en su nodo de token la misma
credencial Basic Auth del webhook, como se indica en `n8n/README.md`.
