# Integrar una aplicación

Lo que tu aplicación recibe, cuánto dura y qué errores tratar está en el [contrato](contrato.md).

Cuatro ejemplos que funcionan, en [examples/](../../examples), cada uno con una biblioteca establecida o con lo que trae el navegador. Los prueba [test_examples.py](../../tests/test_examples.py) contra la imagen, en Chrome.

| Ejemplo | Qué es | Biblioteca |
|---|---|---|
| [Django](../../examples/django/app.py) | Aplicación web con servidor | Authlib 1.10 |
| [FastAPI](../../examples/fastapi/api.py) | API que acepta tokens de KronIAM | httpx, introspección |
| [Frontend](../../examples/frontend/app.js) | Página sin servidor propio | WebCrypto del navegador |
| [Node](../../examples/node/server.mjs) | Aplicación web con Express | openid-client 6 |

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

`resource` solo hace falta si la aplicación tiene una API: es la audiencia de sus tokens.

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
  ALLOWED_ORIGINS=http://localhost:8003 .venv/bin/uvicorn api:app --port 8002
```

`GET /me` responde 401 sin token, o con un token pedido para otra aplicación: KronIAM lo da por inactivo. Con uno de la suya, responde el `sub`, la organización y los roles. Nunca recibe el correo.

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

**Tiempo (M5).** De la consola a ver el nombre en el ejemplo de Django, el recorrido automático tarda unos 11 s en un portátil ([test_examples.py](../../tests/test_examples.py)). Falta medirlo con una persona que siga esta guía: el objetivo es 15 minutos.
