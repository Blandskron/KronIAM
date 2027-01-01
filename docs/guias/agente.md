# Añadir KronIAM a un proyecto con un agente de código

## Si eres una persona

No necesitas saber de Docker ni de OpenID Connect. Con [Docker](https://docs.docker.com/get-started/get-docker/) instalado y en marcha, abre tu proyecto en tu agente de código (Claude Code, Codex, Cursor, Copilot…) y pégale esto, con tu correo:

```text
Añade a este proyecto el inicio de sesión con KronIAM. Lee entera esta guía y síguela:
https://raw.githubusercontent.com/Blandskron/KronIAM/main/docs/guias/agente.md
Mi correo de administrador es: tu@correo.org
Déjalo funcionando en mi equipo y dime qué tengo que abrir.
```

El agente añade una carpeta `kroniam/`, la arranca y conecta tu aplicación. A ti te queda abrir un enlace, elegir tu contraseña y entrar. Lo que sigue es para el agente.

## Si eres el agente

**Resultado esperado:** KronIAM en marcha con Docker, esta aplicación registrada en él y su botón de entrar funcionando.

**Reglas**

- No escribas criptografía ni valides tokens a mano: usa una biblioteca de OpenID Connect.
- No quites el inicio de sesión que ya tenga el proyecto ni cambies sus usuarios sin preguntar.
- No pidas, inventes ni escribas la contraseña de la persona: la elige ella en el paso 3.
- No muestres el contenido de `app.env` ni lo subas a Git.
- Esto es para desarrollar en un equipo. Para personas reales, [producción](https://github.com/Blandskron/KronIAM/blob/main/docs/guias/produccion.md).

### 1. Mira el proyecto

Averigua, sin preguntar lo que puedas leer: lenguaje y framework, puerto y URL local, si ya tiene inicio de sesión, y si se ejecuta en Docker. Comprueba que `docker compose version` funciona y que el puerto 8080 está libre.

| La aplicación | Cliente en `app.toml` |
|---|---|
| Tiene servidor propio (Django, Express, Next.js, Laravel, Rails, Spring…) | `web` |
| Es solo una página, sin servidor | `frontend` |
| Es una API que recibe tokens | `api`, además del `web` o `frontend` que los pide |

### 2. Copia la carpeta

Crea `kroniam/` en la raíz del proyecto con estos archivos, tal cual, desde
`https://raw.githubusercontent.com/Blandskron/KronIAM/main/deploy/local/`:

| Archivo | Qué es |
|---|---|
| `compose.yaml` | El contenedor, su volumen y su red |
| `app.toml` | Tu aplicación, sus roles y sus clientes |
| `kroniam.sh`, `kroniam.ps1` | El arranque en Linux, macOS y Git Bash, y en Windows |
| `preparar.sh` | Lo que hacen dentro del contenedor |
| `.gitignore` | Deja fuera `app.env` |

```bash
mkdir -p kroniam && cd kroniam
for f in compose.yaml app.toml kroniam.sh kroniam.ps1 preparar.sh .gitignore; do
  curl -fsSLO "https://raw.githubusercontent.com/Blandskron/KronIAM/main/deploy/local/$f"
done
```

Lee los guiones antes de ejecutarlos. Después, cambia:

1. En `compose.yaml` y `app.toml`, `miapp` por un nombre corto del proyecto, en minúsculas y con guiones.
2. En `app.toml`, el nombre visible, los roles y los clientes. Pon en `redirect_uris` la dirección exacta a la que vuelve tu biblioteca y, en `post_logout_redirect_uris`, la de salida. `http` solo vale con `localhost`.
3. Si el 8080 está ocupado, crea `kroniam/.env` con `KRONIAM_PORT=8090`. No lo cambies después: es parte del issuer.

**Si la persona quiere que sus usuarios no vean KronIAM**, sigue [este apartado](https://github.com/Blandskron/KronIAM/blob/main/docs/guias/integrar.md#que-tus-usuarios-no-vean-kroniam). Si quiere hacer ella todas las pantallas, también las de administrar, deja esta guía y sigue la de [tu propio front](https://raw.githubusercontent.com/Blandskron/KronIAM/main/docs/guias/front.md).

Un cliente `frontend` no lleva `secret_file`; uno `api` no lleva retornos. Cada `secret_file` es `/data/<nombre del cliente>.secret`.

### 3. Arranca

```bash
sh kroniam/kroniam.sh tu@correo.org
```

En PowerShell:

```text
powershell -ExecutionPolicy Bypass -File kroniam/kroniam.ps1 tu@correo.org
```

Descarga la imagen, espera a que responda, crea la cuenta de administración, registra la aplicación y escribe `kroniam/app.env`. La primera vez termina con un **enlace para que la persona elija su contraseña**: dáselo. Sirve una vez y caduca en 15 minutos. Para otro:

```text
docker compose -f kroniam/compose.yaml exec kroniam kroniam recover owner --email tu@correo.org
```

Repetir el guion, ya sin correo, aplica los cambios de `app.toml` y no duplica nada.

### 4. Conecta la aplicación

`kroniam/app.env` contiene:

| Variable | Qué es |
|---|---|
| `KRONIAM_ISSUER` | El issuer: la dirección que abre el navegador |
| `KRONIAM_SERVER_URL` | La misma instancia vista desde otro contenedor |
| `KRONIAM_WEB_CLIENT_ID`, `KRONIAM_WEB_CLIENT_SECRET` | Las del cliente `web`. Con otro nombre de cliente cambia `WEB` |

Cárgalas como el proyecto cargue ya su configuración. Usa la biblioteca del framework:

| Tecnología | Biblioteca | Ejemplo completo |
|---|---|---|
| Django, Flask, FastAPI | Authlib | [examples/django/app.py](https://raw.githubusercontent.com/Blandskron/KronIAM/main/examples/django/app.py) |
| Node: Express y otros | openid-client 6 | [examples/node/server.mjs](https://raw.githubusercontent.com/Blandskron/KronIAM/main/examples/node/server.mjs) |
| Página sin servidor | WebCrypto, o una biblioteca de OIDC | [examples/frontend/app.js](https://raw.githubusercontent.com/Blandskron/KronIAM/main/examples/frontend/app.js) |
| API que comprueba tokens | Introspección | [examples/fastapi/api.py](https://raw.githubusercontent.com/Blandskron/KronIAM/main/examples/fastapi/api.py) |
| Pantallas propias sobre la API de KronIAM | Ninguna | [examples/propio](https://github.com/Blandskron/KronIAM/tree/main/examples/propio) |
| Cualquier otra | Su biblioteca de OpenID Connect habitual, sin probar con KronIAM | El [contrato](https://raw.githubusercontent.com/Blandskron/KronIAM/main/docs/guias/contrato.md) |

Configura siempre: flujo de **código**, **PKCE `S256`** (obligatorio también con secreto; muchas bibliotecas no lo activan solas), `state`, `nonce` y los alcances `openid profile email`, más `roles` si la aplicación los usa. Lo demás sale de `<issuer>/.well-known/openid-configuration`.

En la aplicación:

- Guarda a la persona por `iss` y `sub`. **Nunca la busques ni la unas por correo**: puede cambiar, y daría la cuenta a otro.
- Un rol vale solo en la `organization` que llega con él. Que nunca dé permisos sobre toda la aplicación.
- Al salir, cierra tu sesión y lleva a `end_session_endpoint` con `client_id`.
- Añade a `.env.example` los nombres de las variables, sin valores, y al README del proyecto cómo arrancar.

### Si la aplicación se ejecuta en Docker

Para ella, `localhost` es ella misma. Únela a la red de KronIAM en su propio Compose:

```yaml
services:
  app:
    env_file: [kroniam/app.env]
    networks: [default, kroniam]
networks:
  kroniam:
    external: true
    name: miapp-kroniam
```

El servidor lee el descubrimiento en `KRONIAM_SERVER_URL` y sigue exigiendo que el issuer sea `KRONIAM_ISSUER`; el navegador va siempre al issuer. El ejemplo de Django lo hace así. openid-client no acepta un descubrimiento leído de otra dirección: allí, escribe los extremos a mano.

### 5. Comprueba

1. `curl -fsS http://localhost:8080/health/ready` responde.
2. La ruta de entrar de tu aplicación redirige a `<issuer>/oauth/authorize` con `client_id`, `redirect_uri`, `state`, `nonce` y `code_challenge_method=S256`.
3. Abrir esa dirección lleva a la página de acceso de KronIAM. Si sale una página de error con un código, el retorno o el cliente no coinciden con `app.toml`.
4. Una ruta protegida, sin sesión, no se ve.
5. Las pruebas del proyecto siguen pasando.

El último paso, entrar, lo hace la persona. No digas que funciona de principio a fin hasta que lo confirme.

### 6. Entrega

Di a la persona, en pocas líneas: el enlace para elegir su contraseña, la dirección de su aplicación, la consola (`http://localhost:8080`), cómo arrancar y parar, y qué has cambiado:

```text
sh kroniam/kroniam.sh                              arrancar
docker compose -f kroniam/compose.yaml stop        parar, sin perder nada
docker compose -f kroniam/compose.yaml down -v     borrarlo todo para siempre
```

Avisa también de lo que falta para publicarla: [producción con TLS](https://github.com/Blandskron/KronIAM/blob/main/docs/guias/produccion.md) y sus [límites](https://github.com/Blandskron/KronIAM/blob/main/SECURITY.md).

### Si algo falla

| Qué ves | Qué hacer |
|---|---|
| `port is already allocated` | Otro puerto en `kroniam/.env`. Si ya habías arrancado, cambia el issuer: repite el guion y reinicia la aplicación |
| `Permission denied` en `/kit` | El contenedor no puede leer la carpeta: `chmod -R a+rX kroniam`, y `chmod 600 kroniam/app.env` |
| `Falta el archivo del secreto` | Se borró del volumen: `docker compose -f kroniam/compose.yaml exec kroniam kroniam register-application /kit/app.toml --renew-secret web`, y repite el guion |
| `invalid_request` o `Code challenge required` | La biblioteca no envía PKCE: actívalo con `S256` |
| `mismatching_issuer` o issuer distinto | Se leyó el descubrimiento por la dirección interna sin decir cuál es el issuer |
| La persona entra y no tiene roles | Es lo normal: se conceden en la consola, en **Aplicaciones** |
| Otra cosa | `docker compose -f kroniam/compose.yaml logs kroniam`, y el [contrato](https://raw.githubusercontent.com/Blandskron/KronIAM/main/docs/guias/contrato.md) |
