# Registro de cambios

Versiones `MAYOR.MENOR.PARCHE`. Qué se mantiene entre ellas está en el [contrato](docs/guias/contrato.md#qué-no-cambiará-sin-aviso).

## Sin publicar

- Los enlaces con aspecto de botón, como «Añadir persona» o «Crear organización», se leen al pasar el cursor. Antes su texto casi se confundía con el fondo.
- Cada estado tiene su propio color de fondo en las listas y las fichas; antes todos compartían el de la marca. Los campos de varias líneas son algo más altos.
- La interfaz usa KronDesignSystem 0.2.0.

## 1.1.0 (2026-12-24)

La base se migra sola al arrancar y no hay vuelta atrás salvo restaurarla: haz antes una [copia](docs/guias/copia.md). Lo que ya funcionaba con la 1.0 sigue igual.

- **[Alta directa](docs/guias/contrato.md#enviar-a-crear-una-cuenta):** una aplicación envía a «Crear una cuenta» con `prompt=create`, y la persona vuelve a ella al terminar. Solo con el registro abierto, y se anuncia en `prompt_values_supported`.
- **[`kroniam config apply`](docs/guias/referencia.md#archivo-de-capacidades):** el correo, el registro abierto y las demás capacidades se configuran con un archivo sin secretos y una orden repetible. Prueba el correo antes de guardar y, si algo falla, no cambia nada. Los proveedores externos los sigue probando una persona.
- **[Servicios y agentes](docs/guias/servicios.md):** un programa o un agente de IA llama a la API de una aplicación con su propia identidad, sus roles y su caducidad. Un agente lleva un responsable y se desactiva sin él. En la consola y en el manifiesto.
- **Servidores MCP:** una aplicación puede exigir `resource` (`requires_resource`), y la API de KronIAM publica sus metadatos RFC 9728 y los anuncia en el 401.
- **[Cambiar el correo](docs/guias/personas.md#cambiar-el-correo) de la propia cuenta:** se demuestra el nuevo, se avisa al anterior y las aplicaciones siguen viendo a la misma persona.
- **[Cambiar el secreto de una aplicación sin pararla](docs/guias/integrar.md#cambiar-el-secreto-sin-parar):** el anterior puede valer hasta 24 horas más. En la consola y con `--keep-previous`. Sin pedirlo, deja de valer en el acto, como antes.
- La introspección devuelve `subject_type`: `person`, `service` o `agent`.
- El identificador de recurso se guarda con el servidor en minúsculas y sin el puerto por defecto. Los ya registrados no cambian.
- **Seguridad:** los registros ocultan los correos, los JWT y `client_assertion`. Un correo podía aparecer dentro de un error de PostgreSQL.
- **Auditoría:** si vuelve un código o una renovación ya usados, queda anotado como `token.replayed`, *Denegado*. Lo emitido ya se revocaba.
- Los registros llevan el `trace_id` de quien llama si envía `traceparent`.
- La introspección devuelve `iat`.
- El [contrato](docs/guias/contrato.md#no-reenvíes-el-token) explica por qué no se reenvía el token de una persona y cómo filtrar documentos y herramientas.
- El ejemplo de FastAPI compara la audiencia y pide `RESOURCE`.

La imagen `blandskron/kroniam:latest` sigue a `main`; en producción, fija el número de una versión estable.

## 1.0.1 (2026-12-23)

**Corrige un fallo de seguridad: actualiza si usas la 1.0.0.** Haz antes una [copia](docs/guias/copia.md). La base se migra sola al arrancar y no hay vuelta atrás salvo restaurarla.

- **Seguridad:** quien demuestra por primera vez que un correo es suyo, con un código o al recuperar la contraseña, se queda la cuenta para él solo. El primer código pide fijar una contraseña nueva si la cuenta ya tenía otra forma de entrar; al guardarla se cierran las sesiones y se retiran las passkeys y los proveedores anteriores. A quien no haya verificado su correo se le pide una vez.
- **[Desde el código](docs/guias/codigo.md), sin la imagen publicada:** `docker compose up -d --build` en el repositorio, o `kroniam local` sin Docker, también en Windows. Un `docker build .` corriente ya funciona.
- Los enlaces ya no van subrayados: el subrayado aparece al pasar el cursor, como en la navegación y los botones de KronDesignSystem.
- django-allauth 65.23.3 y Pillow 13.0.0, con correcciones de seguridad.
- **Portada** en `/` con enlaces a la consola, Swagger, ReDoc y las guías. La documentación de la API y su esquema ya no piden sesión; los datos, sí.
- **Crear al administrador es abrir un enlace:** en una prueba local, el arranque lo escribe en los registros. Siguen `setup-code` y `create-owner`. Con `KRONIAM_PUBLIC_URL`, el asistente no pregunta la dirección.
- **[Aplicaciones propias](docs/guias/integrar.md#que-tus-usuarios-no-vean-kroniam):** tus usuarios ven el nombre de tu aplicación, sin KronIAM ni página de permiso. Se marca en la consola o con `first_party` en el manifiesto; las que ya existen no cambian.
- Tras recuperar la contraseña o crear la cuenta se vuelve a la aplicación desde la que se vino.
- El remitente del correo admite un nombre: `KronFlow <hola@example.org>`.
- El logotipo de KronIAM en la cabecera y en la firma de todas las pantallas.
- [Guía para agentes de código](docs/guias/agente.md): un texto que se pega y [los archivos](deploy/local) que instalan KronIAM y registran una aplicación con una orden. Hay también un [llms.txt](llms.txt).
- [Referencia](docs/guias/referencia.md) única de variables, órdenes y manifiesto; la introspección está ahora en el [contrato](docs/guias/contrato.md#introspección).
- El [contrato](docs/guias/contrato.md) aclara hasta dónde vale un rol, qué comprobar sin biblioteca y para qué sirve `client_credentials`; la guía de [importación](docs/guias/importar.md), cómo traer a quien ya estaba activo.

## 1.0.0 (2026-12-22)

Primera versión estable.

**Qué ofrece**

- Inicio de sesión para otras aplicaciones con OpenID Connect y OAuth 2.0: código con PKCE, renovación con rotación, introspección, revocación y salida.
- Consola para personas, roles, aplicaciones, organizaciones, grupos y auditoría, y una cuenta donde cada persona gestiona lo suyo.
- Acceso con contraseña, passkeys, código por correo, Google, Microsoft, GitHub u otro proveedor OpenID Connect, y segundo factor. Todo lo que no es la contraseña o el segundo factor propio viene desactivado.
- SQLite o PostgreSQL, copias cifradas, imagen para `amd64` y `arm64`.

**Nuevo desde `0.6.0.dev1`**

- [Invitaciones](docs/guias/organizaciones.md#invitar) a una organización, por correo o con un enlace copiado.
- [Políticas por organización](docs/guias/organizaciones.md#exigir-más-para-entrar): segundo factor y antigüedad del acceso.
- La salida (`/oauth/logout`) se puede pedir también por `POST`.
- El descubrimiento anuncia `client_credentials`, que ya se admitía para el directorio de miembros.
- [Contrato para aplicaciones](docs/guias/contrato.md).

**Límites conocidos**

- Sin revisión de seguridad externa, sin pruebas con personas y sin recorrido con lector de pantalla ([SECURITY.md](SECURITY.md)).
- Google, Microsoft, GitHub y el correo se han probado con simulaciones, no con los servicios reales.
- PKCE es obligatorio para todos los clientes. Por eso no pasa el plan básico de la suite de OpenID Connect ([resultado](docs/ESTADO.md#conformidad-openid-connect)).
- Una sola réplica. Sin SAML ni SCIM.

**Al actualizar** desde una versión anterior, haz antes una [copia](docs/guias/copia.md). La base se migra sola al arrancar y no hay vuelta atrás salvo restaurarla.
