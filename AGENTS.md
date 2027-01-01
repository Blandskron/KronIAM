# Reglas para agentes y colaboradores

> Esto es para **cambiar** KronIAM. Si te han pedido **añadirlo a otro proyecto**, sigue [docs/guias/agente.md](docs/guias/agente.md).

En KronIAM **los fallos van primero y lo publicado no se rompe** ([ADR-30](docs/06-decisiones.md#adr-30)); lo nuevo sigue el orden del [roadmap](docs/13-roadmap.md), que dice qué desbloquea cada paso ([ADR-31](docs/06-decisiones.md#adr-31)). La versión estable es la 1.1.0. Empieza por [docs/ESTADO.md](docs/ESTADO.md); el índice es [docs/README.md](docs/README.md).

## Qué es producto y qué no

- **Producto:** los módulos de la raíz (`core/`, `audit/`, `capabilities/`, `accounts/`, `email_access/`, `social_access/`, `passkeys/`, `importing/`, `invitations/`, `account_portal/`, `api/`, `organizations/`, `authorization/`, `applications/`, `oidc/`, `installation/`, `console/`), `config/`, `deploy/`, `Dockerfile`, `tests/` y `docs/`.
- **Ejemplos:** `examples/` son aplicaciones ajenas que se integran con KronIAM. No importan el producto ni entran en la imagen; cada una fija sus dependencias.
- **Referencias:** se retiraron del árbol el 2026-12-20; su código está en el commit `9443bb1`. No se reincorporan ni se importan. Lo que sigue vigente de ellas está en [decisiones](docs/06-decisiones.md#adr-22) (licencia) y [seguridad](docs/08-seguridad.md#clave-comprometida-de-las-referencias) (clave comprometida).

## Trabajo

**Ramas:** las reglas están en [CONTRIBUTING.md](CONTRIBUTING.md). Cada tarea sale de `develop` en su rama `tipo/id-descripcion` y vuelve por PR; `develop` pasa a `main` por otro PR. No se sube directamente a ninguna de las dos, ni se cambian sus protecciones, ni se publica desde una rama de trabajo.

1. El [roadmap](docs/13-roadmap.md) es la única lista de tareas: ningún otro documento lleva pendientes. Una tarea nueva solo entra si cumple [su regla](docs/13-roadmap.md#qué-puede-entrar). Tras cada cambio, las pruebas afectadas; las suites completas, al cerrar una tarea y antes de una versión de la imagen.
2. Las decisiones están en [docs/06-decisiones.md](docs/06-decisiones.md). Para apartarte de una, cámbiala allí con el motivo.
3. Al terminar, retira la ficha del roadmap y refleja lo nuevo, con su prueba, en `docs/ESTADO.md`. El detalle queda en el commit.
4. No llames implementado o validado a algo sin código o prueba enlazados.
5. No publiques imágenes, versiones ni cambios en otros repositorios sin autorización del propietario. La tiene la etiqueta `latest`, que el flujo `publish.yml` mueve a lo último de `main` tras cada subida con la CI en verde; no se crean más `.devN`. Una versión estable la pide cada vez, y una publicada no se sobrescribe. No lances ese flujo a mano sin que lo pida. La ficha de Docker Hub es `docs/dockerhub.md`: al llegar un cambio a `main`, se publica.
6. Desde la 1.0 el [contrato](docs/guias/contrato.md) solo se amplía dentro de la misma versión mayor. Todo cambio visible se anota en `CHANGELOG.md`.
7. `deploy/local` es lo que un agente copia a otros proyectos: si cambias un archivo, revisa [su guía](docs/guias/agente.md) y pasa `tests/test_local_kit.py`. La versión de la imagen se actualiza allí después de publicarla.
8. Si cambia una pantalla de las que salen en el README o en `index.html`, la página de GitHub Pages, rehaz sus capturas con `uv run python tests/shots.py`.

## Comandos

Requieren [uv](https://docs.astral.sh/uv/), que instala Python 3.14 si falta.

```bash
uv sync                        # entorno con las versiones bloqueadas
uv run kroniam check
uv run pytest                  # SQLite; test_browser.py necesita Google Chrome
KRONIAM_TEST_DB=postgresql uv run pytest   # usa PGHOST, PGPORT, PGUSER y PGPASSWORD
uv run ruff format && uv run ruff check && uv run mypy

# Imagen, con Docker en marcha. Publicarla exige autorización.
uv run python deploy/build_image.py
KRONIAM_TEST_IMAGE=kroniam:<versión> uv run pytest tests/test_image.py tests/test_guides.py \
  tests/test_production.py tests/test_upgrade.py tests/test_examples.py tests/test_local_kit.py \
  tests/test_source.py   # Chrome y Node

# Otros navegadores y capturas de referencia, con Docker en marcha.
KRONIAM_TEST_ENGINE=firefox uv run pytest tests/test_browser.py   # o webkit
KRONIAM_TEST_SCREENS=1 uv run pytest tests/test_screens.py        # accept guarda las nuevas

# Publicar amd64 y arm64 bajo una etiqueta: lo probado en la CI, tras escribir la etiqueta o darla.
uv run python deploy/publish_image.py --repository blandskron/kroniam --latest --confirm blandskron/kroniam:latest
uv run python deploy/publish_image.py --repository blandskron/kroniam   # la versión estable
```

- La dirección de las dependencias entre módulos está en `tests/architecture.py`. `config/` compone la aplicación y ningún módulo lo importa. Un módulo nuevo se añade allí, en `pyproject.toml`, en `.dockerignore` y en `tests/check_dist.py`; un paquete externo, allí y en `docs/05-arquitectura-y-dominio.md`.
- El servidor exige claves: `uv run kroniam migrate` las crea junto con la base, en `data/` o en la carpeta existente que diga `KRONIAM_DATA_DIR`. Las pruebas usan un directorio temporal.
- Django Admin es de solo lectura: cada modelo y campo visible se decide en `console/admin.py`. No existe `create_superuser`: el propietario solo nace en `installation.services`, con `kroniam create-owner` o un código de instalación: el de `kroniam setup-code`, uno montado o, solo en una prueba local, el del enlace del arranque.

- Toda vista lleva `public`, `session_required` o `permission_required(...)`, y una ruta pública nueva se añade a `tests/test_contract.py`. Se decide con `authorization.services.is_allowed`, nunca con `has_perm` ni `is_superuser`. Una operación sensible añade `recent_password_required`.
- Lo que se guarde de una persona sale en `account_portal.personal_data.export` y se retira en `authorization.people._anonymize`, o al recibir la baja.
- Todo modelo con `organization` usa `OrganizationManager` y se consulta con `in_organization(...)`.
- Para verlo: `uv run kroniam local`, que guarda sus datos en `data/`. Con recarga al cambiar el código, `kroniam migrate` y `kroniam runserver`. Ninguno sirve para producción.
- API: hace lo mismo que las páginas, con los mismos servicios. Una vista hereda de `api.base.ApiView` y cada método lleva `@operation(...)`, que dice quién puede, qué confirma, qué efecto y riesgo tiene y qué responde. Una página nueva necesita su operación, y al revés, en `tests/test_parity.py`. Si cambia el esquema, `uv run python tests/openapi.py` actualiza su copia.
- Auditoría: una acción nueva se nombra en `audit/catalog.py`. Lo que un servicio rechaza por falta de permiso se anota con `authorization.denials.note`, ya fuera de su transacción.
- Permisos de una aplicación (`DefinedPermission`): KronIAM los guarda y los comunica; nunca decide con ellos.
- OAuth: `oidc/server.py` lista los flujos que existen; no se montan las rutas de DOT. Las claves de firma salen de `core.signing`, nunca de un ajuste. Una vista que pueda acabar en otro sitio tras un formulario declara `leaves_site`.
- Interfaz: colores y componentes de `core/static/kds`, que no se edita y se rehace con `deploy/update_kds.py`. Las pantallas usan las piezas `{% ui "…" %}` de `core/templates/ui`, nunca clases `k-*`. Las plantillas no llevan estilos, guiones ni URL externas: la CSP los bloquea. Si cambia una pantalla, se aceptan sus capturas de `tests/screens` y se revisan; una pantalla nueva se añade a `tests/test_screens.py`. La marca está en `core/static/brand` y `core/templates/brand`.
- Capacidades: una opcional se declara en `capabilities/catalog.py` o la registra su módulo, nace desactivada y se prueba antes de activarse. Un formulario con secretos usa `recent_password_to_open`. Sus vistas responden 404 si `capabilities.services.in_use(...)` es falso.
- Correo: `capabilities.mail.send`, siempre desde `core.background` y sin mirar antes de responder si la cuenta existe.
- Acceso: toda forma de entrar termina en `accounts.services.enter`, que pide el segundo factor. De allauth se usan modelos y piezas, nunca sus rutas ni sus páginas. Un proveedor externo solo identifica por su emisor y `sub`. Una petición a una dirección que no esté fija en el código sale por `core.outbound`.
- Organizaciones: una vista dentro de una organización declara `permission_required(permiso, within=...)`, que comprueba el permiso en ella. Un grupo solo da roles de organización o de aplicación, nunca de plataforma.

## Seguridad

- Ningún usuario, contraseña, secreto ni clave por defecto.
- Las claves `jwt_private.pem` de las referencias están comprometidas: no se usan, no se muestran y no entran en ninguna imagen.
- Ningún registro público, invitación o proveedor social concede roles de plataforma.
- Criptografía y protocolos, solo con bibliotecas establecidas.
- Ni un modelo ni un prompt conceden permisos.
- Issuer y enlaces salen de la URL pública configurada, nunca de la petición.
- No copies código de una referencia sin licencia: la de KronIAM no las cubre ([ADR-22](docs/06-decisiones.md#adr-22)).
- Ningún proveedor externo (Google, GitHub, SMTP…) viene activado ni con credenciales: cada instalación pone las suyas.

## Agnara

Se incorpora por etapas, en el orden del [roadmap](docs/13-roadmap.md#agnara) y cuando se cumple lo que desbloquea cada una ([ADR-13](docs/06-decisiones.md#adr-13)). Hoy KronIAM solo usa sus nombres en `x-kroniam` y no la importa. Entrar, las sesiones, los tokens y la auditoría nunca dependen de ella, y quien autoriza es `is_allowed`.
