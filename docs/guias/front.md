# Tu propio front

Para que todas las pantallas sean tuyas, también las de administrar, y KronIAM quede detrás, en una red privada. Desde la 1.2.0; hasta que se publique, con la etiqueta `latest`.

## Elige cómo usarlo

| | Con sus páginas | Con tu front | Servicios y agentes |
|---|---|---|---|
| Quién pinta las pantallas | KronIAM, con su marca o [sin ella](integrar.md#que-tus-usuarios-no-vean-kroniam) | Tú | Nadie |
| Cómo se habla con él | OpenID Connect | La API, con la sesión en una cookie | `client_credentials` |
| El navegador llega a KronIAM | Sí | No: solo tu servidor web | No |
| Va bien para | Varias aplicaciones, también de otros, y entrar una vez en todas | Un producto tuyo, en un solo dominio | Programas y agentes de IA |
| Guía | [Integrar](integrar.md) | Esta | [Servicios y agentes](servicios.md) |

Es la misma instancia en los tres casos, y se combinan. Si solo quieres que tu aplicación tenga un botón de entrar, la primera da menos trabajo.

## Pruébalo

El ejemplo de [examples/propio](../../examples/propio/compose.yaml) entra, crea cuentas, recupera la contraseña, activa el segundo factor y administra grupos, permisos y roles. Con Docker:

```bash
git clone https://github.com/Blandskron/KronIAM.git
cd KronIAM/examples/propio
docker compose up -d --wait
docker compose exec kroniam kroniam create-owner --email tu@correo.com
```

Abre `http://localhost:8080` y entra. KronIAM no publica ningún puerto: la página la sirve [Caddy](https://caddyserver.com), que le pasa la API. Lo prueban [test_own_front.py](../../tests/test_own_front.py) y [test_examples.py](../../tests/test_examples.py) en Chrome.

Para tu proyecto, copia [kroniam.js](../../examples/propio/web/kroniam.js): se ocupa del token CSRF, de los errores, de las listas por páginas y de pedir la contraseña cuando hace falta. Todas las operaciones están en `/api/docs/` y `/api/redoc/` de tu instancia, y en el [esquema](../api/openapi-v1.json), del que se puede generar un cliente.

## Cómo encaja

```mermaid
flowchart LR
  N[Navegador] -->|HTTPS| W[Tu servidor web]
  W -->|la página| W
  subgraph R[Red privada]
    W -->|/api/v1/| K[KronIAM]
    W -->|lo tuyo| A[Tu servidor]
    A -->|¿quién es y qué puede?| K
  end
```

1. **Un solo origen.** Tu servidor web sirve la página y pasa la API a KronIAM. La sesión va en una cookie que tu código no puede leer, así que no hay ningún token que guardar ni que perder. No se admiten llamadas desde otro origen.
2. **`KRONIAM_PUBLIC_URL` es la dirección de tu front.** De ella salen los enlaces de los correos y el dominio de las passkeys.
3. **`Host` llega tal cual.** Con otro nombre, KronIAM responde 400.
4. **`KRONIAM_TRUSTED_PROXIES` es la dirección o la red de tu servidor web.** Sin ella, para KronIAM todo el mundo entra desde el mismo sitio, y los intentos fallidos de uno bloquean a los demás.

| Ruta que pasas | Cuándo |
|---|---|
| `/api/v1/` | Siempre |
| `/login/with/` | Si se entra con Google u otro proveedor: es donde responden |
| `/oauth/`, `/.well-known/` | Si además [entran otras aplicaciones](#que-además-entren-otras-aplicaciones) |

Lo demás no hace falta. El primer propietario se crea en el servidor, con la orden de arriba, y desde tu front se puede hacer todo lo que hace la consola.

### nginx

```nginx
server {
    listen 8080;
    root /srv;

    location ~ ^/(api/v1|login/with)/ {
        proxy_pass http://kroniam:8000;
        proxy_set_header Host $http_host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
    location / {
        try_files $uri /index.html;
    }
}
```

[test_examples.py](../../tests/test_examples.py) hace el mismo recorrido con este bloque en lugar de Caddy.

### Mientras desarrollas

Con KronIAM en el puerto 8000 y `KRONIAM_PUBLIC_URL=http://localhost:5173`, en `vite.config.js`:

```js
const kroniam = { target: "http://localhost:8000", changeOrigin: false };
export default { server: { proxy: { "/api/v1": kroniam, "/login/with": kroniam } } };
```

La forma corta de Vite, solo con la dirección, cambia `Host`. Los `rewrites` de Next.js también: ahí, pon delante Caddy o nginx.

### En producción

Parte de la guía de [producción](produccion.md), que pone PostgreSQL y TLS. Deja tu página en una carpeta `web/`, junto a `compose.yaml`, y crea al lado `compose.override.yaml`:

```yaml
services:
  proxy:
    volumes:
      - ./web:/srv:ro
```

Usa como `Caddyfile` el del [ejemplo](../../examples/propio/Caddyfile), con estas dos líneas en lugar de `:8080 {`:

```caddyfile
{$KRONIAM_DOMAIN} {
	tls {$KRONIAM_TLS}
```

La consola deja de verse: se administra desde tu front. Lo prueba [test_production.py](../../tests/test_production.py), que copia estos dos bloques.

## Las pantallas

| Pantalla | Operaciones |
|---|---|
| Entrar | `getAccess`, `logIn` y, si `status` lo pide, `giveSecondFactor` |
| Entrar con un código, una passkey u otro proveedor | `requestLoginCode` y `logInWithCode`; `beginPasskeyLogin` y `logInWithPasskey`; `beginProviderLogin` |
| Crear la cuenta | `requestSignup` y, desde el enlace, `finishSignup` |
| He olvidado la contraseña | `requestRecovery` y, desde el enlace, `setPasswordWithLink` |
| Mi cuenta | Las de «Mi cuenta», que empiezan por `getMe` |
| Administrar | Organizaciones, miembros, grupos, aplicaciones, permisos, roles, clientes, capacidades y auditoría |
| Salir | `logOut` |

`getAccess` dice qué formas de entrar están activas: enseña solo esas. Se encienden en [capacidades](acceso.md), también desde tu front.

**Los enlaces de los correos** llevan a tu front, así que tiene que atender estas rutas:

| Ruta | Qué hace tu página |
|---|---|
| `/recover/<token>/` | Pide la contraseña nueva: `setPasswordWithLink`. También la del enlace que da quien administra |
| `/signup/<token>/` | Pide nombre y contraseña: `finishSignup` |
| `/invitation/<token>/` | `getInvitation` dice de qué organización es y si ya hay cuenta. Después, `acceptInvitation` o `signUpWithInvitation` |
| `/account/email/<token>/` | Con la sesión abierta, `verifyEmail` |
| `/account/email/change/<token>/` | Con la sesión abierta, `changeEmail` |
| `/login/`, `/recover/` y `/account/` | Tus páginas de entrar, de recuperar la contraseña y de la cuenta |

El `<token>` es un secreto: quítalo de la barra en cuanto lo leas y sirve la página con `Referrer-Policy: no-referrer`, como el ejemplo.

## Tu servidor

Recibe la misma cookie que KronIAM. Para saber quién llama y qué puede, pregúntaselo por la red privada:

```python
import httpx

COOKIE = "__Host-kroniam_session"  # sin HTTPS, kroniam_session


def who(request):
    answer = httpx.get(
        "http://kroniam:8000/api/v1/me/access/",
        params={"application": "tienda"},
        headers={"Host": "app.example.org", "Cookie": f"{COOKIE}={request.cookies.get(COOKIE, '')}"},
    )
    return answer.json() if answer.status_code == 200 else None
```

Responde `sub`, que no cambia nunca y es la clave de la persona; la organización, sus roles y sus permisos en esa aplicación, como `facturas:leer`. Con 401 no ha entrado, con 404 no puede usarla, y un 403 dice en `code` qué falta. Lo prueba [test_api_account.py](../../tests/test_api_account.py).

- **Decide siempre en el servidor.** Lo que ocultas en la página no protege nada.
- Puedes guardar la respuesta 60 segundos. Es lo que tardarás en notar que se retiró un permiso.
- La cookie es la sesión entera: no la envíes a otro servicio ni la escribas en un registro.
- El navegador la manda también a tus rutas. Las que cambian algo necesitan su propia protección CSRF: por ejemplo, exigir una cabecera tuya, que otra página no puede poner.

## Que además entren otras aplicaciones

Con `/oauth/` y `/.well-known/` pasados a KronIAM, otra aplicación tuya puede entrar por OpenID Connect usando **tus** páginas. KronIAM lleva a la persona a la que toca y espera que después la envíes a `next`:

| Ruta | Cuándo | Qué hace tu página |
|---|---|---|
| `/login/?next=…` | No ha entrado | La hace entrar |
| `/signup/?next=…` | La aplicación pide crear la cuenta | La crea |
| `/account/second-factor/?next=…` | Su organización exige un segundo factor y no lo tiene | Lo activa |

**Acepta solo un `next` que empiece por `/oauth/`.** Con cualquier otro, alguien podría usar tu página para llevar a la gente a la suya.

Registra esas aplicaciones como [propias](integrar.md#que-tus-usuarios-no-vean-kroniam). Hay dos páginas que siguen siendo de KronIAM: la que pide permiso para una aplicación de otros y la que repite la contraseña cuando una aplicación exige un acceso reciente. Si alguna hace falta, pasa también `/static/`, `/leave/` y `/theme/`.

## Seguridad

- **Este modo es solo para lo tuyo.** Tu página ve la contraseña mientras se escribe y actúa como la persona. A una aplicación de otros, dale OpenID Connect.
- **Un código ajeno en tu página puede hacer lo que haga quien la usa**, también si administra. Sírvela con la política de seguridad de contenido del [ejemplo](../../examples/propio/Caddyfile) y no cargues guiones de terceros.
- **La red privada no sustituye a los permisos.** La API sigue a la vista a través de tu servidor web, y KronIAM comprueba cada llamada.
- **HTTPS**, salvo en tu propio equipo.
- **Una aplicación móvil** no comparte origen con KronIAM: que entre por OpenID Connect, en el navegador del sistema.
