# Integrar una aplicación

¿No sabes por dónde empezar? [Pídeselo a tu agente de código](agente.md). Lo que tu aplicación recibe, cuánto dura y qué errores tratar está en el [contrato](contrato.md).

Cinco ejemplos que funcionan, en [examples/](../../examples), cada uno con una biblioteca establecida o con lo que trae el navegador. Los prueba [test_examples.py](../../tests/test_examples.py) contra la imagen, en Chrome.

| Ejemplo | Qué es | Biblioteca |
|---|---|---|
| [Django](../../examples/django/app.py) | Aplicación web con servidor | Authlib 1.10 |
| [FastAPI](../../examples/fastapi/api.py) | API que acepta tokens de KronIAM | httpx, introspección |
| [Frontend](../../examples/frontend/app.js) | Página sin servidor propio | WebCrypto del navegador |
| [Node](../../examples/node/server.mjs) | Aplicación web con Express | openid-client 6 |
| [Front propio](../../examples/propio/compose.yaml) | Tus pantallas para entrar y administrar, con KronIAM en una red privada | Ninguna: la API. Tiene [su guía](front.md) |

Necesitas KronIAM en marcha ([instalar](instalar.md)) y Python 3.14 o Node 22. Los ejemplos usan `http://localhost`: KronIAM solo admite HTTP en la propia máquina. En producción todo va por HTTPS. Cada ejemplo fija sus dependencias y no importa nada del producto; guardan la sesión en memoria o en una cookie y usan servidores de desarrollo, así que no los despliegues tal cual.

## 1. Registrar la aplicación

En la consola, **Aplicaciones → Registrar aplicación**, con un nombre y un código. Después, **Añadir cliente**:

| Tipo | Para | Retorno tras entrar |
|---|---|---|
| Web | Django, Node: guardan un secreto en su servidor | `http://localhost:8001/callback` |
| Frontend | Una página: no guarda secreto, usa PKCE | `http://localhost:8003/` |
| API | La API: solo pregunta por tokens | Ninguno |

El secreto se ve una sola vez: cópialo entonces. La página de la aplicación muestra el issuer y el descubrimiento.

Desde la terminal, el mismo registro con un manifiesto repetible:

```text
# tareas.toml
code = "tareas"
name = "Tareas"
resource = "http://localhost:8002"

[[clients]]
name = "web"
kind = "web"
redirect_uris = ["http://localhost:8001/callback"]
post_logout_redirect_uris = ["http://localhost:8001/"]
secret_file = "web.secret"
```

```bash
docker cp tareas.toml kroniam:/data/tareas.toml
docker exec kroniam kroniam register-application /data/tareas.toml
```

Las claves del archivo están en la [referencia](referencia.md#manifiesto-de-una-aplicación). `resource` solo hace falta si la aplicación tiene una API: es la audiencia de sus tokens.

## Un botón para crear la cuenta

Con el [registro abierto](acceso.md#qué-puedes-activar-después) activo, añade `prompt=create` a la petición de «Entrar» y la persona llega directamente a «Crear una cuenta». Los casos están en el [contrato](contrato.md#enviar-a-crear-una-cuenta).

## Que tus usuarios no vean KronIAM

Marca la aplicación como **propia**: en la consola, al registrarla o en su página; o en el manifiesto, con `first_party = true`. Lo decide solo quien gestiona las aplicaciones de toda la plataforma. Desde la 1.0.1.

| Momento | Qué ve la persona |
|---|---|
| Entrar, segundo factor, recuperar la contraseña, crear la cuenta | «Entrar en KronFlow», sin logotipo ni nombre de KronIAM |
| Permiso | Nada: vuelve directamente a tu aplicación. Solo elige empresa si está en varias |
| Salir, enviando `id_token_hint` | Nada: se cierra la sesión y vuelve a tu aplicación |

Para que no quede rastro:

- En tu aplicación, el botón dice **Entrar**, sin nombrar KronIAM.
- El correo: pon de remitente `KronFlow <hola@tudominio.com>` en la capacidad de correo o en `KRONIAM_SMTP_SENDER`.
- La dirección del navegador sí se ve mientras escriben la contraseña. En producción usa un nombre tuyo, como `cuenta.tudominio.com`.

**No marques como propia una aplicación de otros:** la contraseña se pediría en su nombre y entraría sin permiso de la persona. Quedan con la marca de KronIAM la cuenta personal, las invitaciones y los enlaces de correo abiertos en otro navegador. Una página sin servidor que vuelve a `http://localhost` sigue pidiendo confirmar, porque cualquier programa del equipo podría recibir la respuesta.

## Cambiar el secreto sin parar

Desde la 1.1.0, el secreto anterior puede seguir valiendo mientras pones el nuevo:

1. En la consola, en la página del cliente, **Crear otro secreto → Crear otro y mantener el actual 24 horas**. Con un manifiesto, `--renew-secret web --keep-previous 24`.
2. Pon el nuevo en tu aplicación y reiníciala. Mientras tanto valen los dos.
3. Cuando funcione, **Anular el secreto anterior**, o deja que venza.

Nunca valen más de dos: si creas un tercero, el más antiguo deja de valer. Si el secreto **se ha filtrado**, no lo mantengas: elige **Crear otro y anular el actual**, y la aplicación no funcionará hasta que pongas el nuevo.

## 2. Django

```bash
cd examples/django
python -m venv .venv && .venv/bin/pip install -r requirements.txt
KRONIAM_ISSUER=http://localhost:8080 CLIENT_ID=<client_id> CLIENT_SECRET=<secreto> \
  APP_URL=http://localhost:8001 SECRET_KEY=$(openssl rand -hex 32) .venv/bin/python app.py
```

Abre `http://localhost:8001`, pulsa **Entrar con KronIAM**, permite el acceso y verás tu nombre. **Salir** cierra también la sesión de KronIAM si añadiste `http://localhost:8001/` como retorno tras salir.

### En un contenedor

Para la aplicación, `localhost` es ella misma. Usa la [dirección interna](../06-decisiones.md#adr-16): KronIAM con `KRONIAM_INTERNAL_URL=http://kroniam:8000` y ese alias en una red de Docker que compartan solo los servidores.

```bash
docker build -t ejemplo-django examples/django
docker run --network servidores -p 8001:8001 \
  -e KRONIAM_ISSUER=http://localhost:8080 -e KRONIAM_SERVER_URL=http://kroniam:8000 \
  -e CLIENT_ID=<client_id> -e CLIENT_SECRET=<secreto> \
  -e APP_URL=http://localhost:8001 -e SECRET_KEY=<clave> ejemplo-django
```

El navegador va a la URL pública; la aplicación lee el descubrimiento, las claves y los tokens por la interna. **Authlib compara el issuer con la URL de la que lee el descubrimiento**: el ejemplo le pasa `issuer` con el público, y así lo sigue comprobando. Sin eso, falla con `mismatching_issuer`.

## 3. API con FastAPI

Registra un cliente **API** en la misma aplicación. La API pregunta a KronIAM por cada token (introspección) y guarda la respuesta 60 s como mucho:

```bash
cd examples/fastapi
python -m venv .venv && .venv/bin/pip install -r requirements.txt
KRONIAM_SERVER_URL=http://localhost:8080 CLIENT_ID=<client_id de la API> CLIENT_SECRET=<secreto> \
  RESOURCE=http://localhost:8002 ALLOWED_ORIGINS=http://localhost:8003 .venv/bin/uvicorn api:app --port 8002
```

`GET /me` responde 401 sin token, o con un token pedido para otra aplicación: KronIAM lo da por inactivo, y la API compara además `aud` con su `RESOURCE`. Con uno de la suya, responde el `sub`, la organización y los roles. Nunca recibe el correo.

## 4. Frontend

Registra un cliente **Frontend** con el retorno `http://localhost:8003/`. Copia `config.example.json` como `config.json`, rellénalo y sírvelo:

```bash
cd examples/frontend
python -m http.server 8003
```

La página pide el código con PKCE y `resource` de la API, y lo canjea en `/oauth/token` desde su origen. KronIAM le permite leer la respuesta (CORS) porque ese origen es el de su retorno ([ADR-20](../06-decisiones.md#adr-20)); a otro origen, no. El token queda en memoria y la página llama a la API con él.

## 5. Node

```bash
cd examples/node
npm ci
KRONIAM_ISSUER=http://localhost:8080 CLIENT_ID=<client_id> CLIENT_SECRET=<secreto> \
  APP_URL=http://localhost:8004 npm start
```

openid-client comprueba estado, emisor, PKCE, nonce y firma. **No acepta un descubrimiento leído de otra dirección**: en un contenedor, lee el de la URL pública o configura los extremos a mano.

## Comprobar que funciona

| Qué | Dónde se ve |
|---|---|
| La persona entra y ve su nombre | Página de la aplicación |
| La API rechaza un token de otra aplicación | `401` en `/me` |
| Suspender a la persona, su membresía o la organización la deja fuera | Próxima petición a la API; un token ya emitido pasa a inactivo |
| Retirar el permiso dado a la aplicación | **Mi cuenta → Aplicaciones** |
