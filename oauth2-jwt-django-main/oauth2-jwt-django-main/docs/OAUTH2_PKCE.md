# OAuth2 Authorization Code con PKCE

## Qué resuelve

OAuth2 permite que un cliente obtenga acceso delegado sin recibir la contraseña del usuario. Authorization Code entrega primero un código breve. PKCE vincula ese código a un secreto efímero (`code_verifier`) creado por el cliente, reduciendo el riesgo de que un código interceptado sea reutilizado.

`state` resuelve otro problema: vincula callback e inicio para detectar respuestas ajenas a la sesión (CSRF). PKCE y `state` son controles diferentes; este proyecto usa ambos.

## Preparación

1. Ejecuta migraciones y crea un superusuario.
2. Entra a `/admin/` y agrega una OAuth2 Application.
3. Elige `Public`, grant `Authorization code` y redirect URI exacta `http://127.0.0.1:8000/api/auth/oauth/callback/`.
4. Exporta el client ID como `OAUTH_CLIENT_ID`. Usa `OAUTH_CLIENT_SECRET` solo para una Application confidencial.
5. Reinicia Django, porque settings se cargan al iniciar el proceso.

No reutilices el ejemplo del README antiguo ni valores de terceros: cada Application debe generar sus propias credenciales. Si una credencial fue publicada, rótala.

## Secuencia

```text
Navegador
  │ GET /api/auth/oauth/start/
  ▼
oauth_start
  ├─ genera verifier aleatorio
  ├─ calcula challenge = BASE64URL(SHA256(verifier))
  ├─ genera state
  ├─ guarda verifier + state en sesión
  └─ redirige a /o/authorize/
           │ login y consentimiento
           ▼
/api/auth/oauth/callback/?code=...&state=...
  ├─ compara state en tiempo constante
  ├─ recupera verifier desde sesión
  ├─ POST /o/token/ con code + verifier
  ├─ elimina datos de un solo uso si hay éxito
  └─ devuelve tokens JSON
```

## Qué observar

- El verifier nunca viaja al endpoint de autorización; solo su challenge.
- El callback no confía en `state` sin compararlo con la sesión.
- `redirect_uri` debe coincidir carácter por carácter en registro, autorización e intercambio.
- La llamada HTTP tiene timeout y convierte fallos de red en `502`, sin mostrar secretos ni detalles internos.
- Un callback exitoso borra verifier/state para impedir reutilización accidental.

`credential.py` genera un par aislado para inspección manual, pero el flujo web usa `secrets` y gestiona el par automáticamente. Un verifier es secreto temporal: no lo guardes en Git, capturas ni logs.

## Cómo comprobarlo

Los tests de `PkceFlowTests` verifican configuración ausente, parámetros de autorización, persistencia en sesión, rechazo de state incorrecto e intercambio exitoso simulado. El test simula la red para ser rápido y determinista; una prueba manual completa requiere una Application y consentimiento reales.
