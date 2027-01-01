# KronIAM by BLANDSKRON

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="core/static/brand/kroniam-on-dark.webp">
  <img src="core/static/brand/kroniam-on-light.webp" alt="KronIAM" width="320">
</picture>

**Un producto de BLANDSKRON.**

[Página del proyecto](https://blandskron.github.io/KronIAM/) · [Registro de cambios](CHANGELOG.md) · [Imagen en Docker Hub](https://hub.docker.com/r/blandskron/kroniam)

KronIAM es una plataforma open source de identidad y gestión de acceso, desarrollada en Django y autohospedable mediante contenedores. Centraliza usuarios, organizaciones, autenticación y acceso a aplicaciones mediante estándares abiertos, con consola administrativa, APIs documentadas y herramientas de integración.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/organizacion-oscuro.webp">
  <img src="docs/images/organizacion.webp" alt="Consola de KronIAM con una organización: miembros, invitaciones, roles y grupos">
</picture>

> **Versión estable: 1.1.0.** Ninguna persona ajena al proyecto ha revisado su seguridad, ni se ha probado con un lector de pantalla. Lee los [límites](SECURITY.md) antes de usarla con personas reales.

## Tres formas de usarlo

| | Con sus páginas | Con tu front | Sin nadie delante |
|---|---|---|---|
| Para qué | Un inicio de sesión para todas tus aplicaciones | Tus pantallas para entrar, crear la cuenta y administrar grupos, permisos y roles | Servicios y agentes de IA que llaman a tus APIs |
| Cómo | OpenID Connect y OAuth 2.0 | Una API que hace todo lo que hacen sus páginas. KronIAM puede quedar en una red privada, sin que tus usuarios lleguen a él | Una identidad propia, con roles, permisos y caducidad |
| Guía | [Integrar](docs/guias/integrar.md) | [Tu propio front](docs/guias/front.md) | [Servicios y agentes](docs/guias/servicios.md) |

Es la misma instancia, y se combinan. Cada operación de la API está en Swagger (`/api/docs/`) y ReDoc (`/api/redoc/`): qué hace, qué permiso pide y qué responde. La segunda forma es nueva: está en la imagen `latest` y llegará a la siguiente versión estable.

## Añádelo a tu proyecto con un agente de código

¿Quieres usarlo y no sabes cómo? Con [Docker](https://docs.docker.com/get-started/get-docker/) en marcha, abre tu proyecto en Claude Code, Codex, Cursor o el agente que uses y pégale esto, con tu correo:

```text
Añade a este proyecto el inicio de sesión con KronIAM. Lee entera esta guía y síguela:
https://raw.githubusercontent.com/Blandskron/KronIAM/main/docs/guias/agente.md
Mi correo de administrador es: tu@correo.org
Déjalo funcionando en mi equipo y dime qué tengo que abrir.
```

El agente añade una carpeta `kroniam/` con [todo lo necesario](deploy/local), la arranca, registra tu aplicación y conecta el botón de entrar. Tú abres un enlace y eliges tu contraseña. La [guía](docs/guias/agente.md) sirve también para hacerlo a mano; los agentes tienen además un [llms.txt](llms.txt).

## Probarlo sin proyecto

Guarda esto como `compose.yaml`, o añádelo al que ya tengas:

```yaml
services:
  kroniam:
    image: blandskron/kroniam:latest
    environment:
      KRONIAM_PUBLIC_URL: http://localhost:8080
    ports:
      - "127.0.0.1:8080:8000"
    volumes:
      - kroniam-data:/data

volumes:
  kroniam-data:
```

```bash
docker compose up -d
docker compose logs kroniam
```

Abre el enlace que aparece y crea tu cuenta de administrador. ¿Mejor por terminal? `docker compose exec kroniam kroniam create-owner --email tu@correo.com`. En `http://localhost:8080` tienes la portada, con la consola, Swagger, ReDoc y las guías.

Tú gestionas personas, empresas y permisos en la consola. Tus usuarios entran en tu aplicación y [no ven KronIAM](docs/guias/integrar.md#que-tus-usuarios-no-vean-kroniam).

`latest` es para probar. Para personas reales, fija una versión estable y sigue la guía de [producción](docs/guias/produccion.md).

## Desde el código, sin la imagen

Si haces un *fork* o prefieres descargar el código, clónalo y levántalo con Docker, que construye la imagen en tu equipo:

```bash
docker compose up -d --build
docker compose logs kroniam
```

O sin Docker, solo con [uv](https://docs.astral.sh/uv/getting-started/installation/), en Windows, macOS o Linux:

```bash
uv run --no-dev kroniam local
```

La [guía](docs/guias/instalar.md#desde-el-código) cuenta también cómo llevarlo a producción y qué cambiar en un *fork*.

## Pantallas

Con personas inventadas. [Todas, en claro y en oscuro](https://blandskron.github.io/KronIAM/#pantallas).

| Acceso | Permiso a una aplicación |
|---|---|
| ![Página de acceso con correo, contraseña y passkey](docs/images/acceso.webp) | ![Página que pide permiso para que una aplicación vea unos datos](docs/images/permiso.webp) |
| **Personas** | **Aplicación registrada** |
| ![Lista de personas con búsqueda y estado](docs/images/personas.webp) | ![Datos para conectar una aplicación, sus clientes y sus roles](docs/images/aplicacion.webp) |
| **Capacidades opcionales** | **Cuenta personal** |
| ![Lista de capacidades que se añaden, se prueban y se activan](docs/images/capacidades.webp) | ![Cuenta con sus datos, contraseña y segundo factor](docs/images/cuenta.webp) |

## Documentación

| Quiero… | Guía |
|---|---|
| Añadirlo a mi aplicación | [Con un agente](docs/guias/agente.md) · [a mano, con ejemplos](docs/guias/integrar.md) · [con mis pantallas](docs/guias/front.md) · [contrato](docs/guias/contrato.md) |
| Dar identidad a un programa o a un agente | [Servicios y agentes](docs/guias/servicios.md) |
| Instalarlo | [En mi equipo](docs/guias/instalar.md) · [desde el código](docs/guias/instalar.md#desde-el-código) · [en producción con TLS](docs/guias/produccion.md) |
| Mantenerlo | [Copiar y actualizar](docs/guias/copia.md) · [recuperar el acceso](docs/guias/recuperar.md) · [variables y órdenes](docs/guias/referencia.md) |
| Gestionarlo | [Personas y roles](docs/guias/personas.md) · [organizaciones](docs/guias/organizaciones.md) · [formas de entrar](docs/guias/acceso.md) |
| Avisar de un fallo de seguridad | [SECURITY.md](SECURITY.md) |
| Cambiar KronIAM | [Reglas](AGENTS.md) · [estado](docs/ESTADO.md) · [roadmap](docs/13-roadmap.md) |

[Índice completo](docs/README.md).

## Licencia

[Apache-2.0](LICENSE). KronIAM se ofrece tal cual, sin garantías: quien lo instala responde de su uso. Las formas de entrar con Google, GitHub u otros proveedores, y el correo, se activan en cada instalación con las credenciales que su operador obtiene del proveedor; KronIAM no trae ninguna. Los nombres y los logotipos de BLANDSKRON y de KronIAM quedan fuera de la licencia ([NOTICE](NOTICE)).
