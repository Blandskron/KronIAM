# KronIAM by BLANDSKRON

**Inicio de sesión, usuarios y permisos para tus aplicaciones, en tu propio servidor.** KronIAM es un proveedor OpenID Connect y OAuth 2.0 de código abierto, con consola de administración, organizaciones, auditoría y API documentada.

[Página del proyecto](https://blandskron.github.io/KronIAM/) · [Código](https://github.com/Blandskron/KronIAM) · [Registro de cambios](https://github.com/Blandskron/KronIAM/blob/main/CHANGELOG.md) · [Avisar de un fallo de seguridad](https://github.com/Blandskron/KronIAM/security/advisories/new)

![Consola de KronIAM con una organización: miembros, invitaciones, roles y grupos](https://blandskron.github.io/KronIAM/docs/images/organizacion.webp)

## Probarlo

Guarda esto como `compose.yaml`:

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

Abre el enlace que aparece y crea tu cuenta de administrador. No hay usuario ni contraseña por defecto.

## Qué etiqueta usar

| Etiqueta | Para qué |
|---|---|
| Un número, como `1.1.0` | Personas reales. Es estable y no se sobrescribe. Usa siempre la [última](https://github.com/Blandskron/KronIAM/releases): es la única que recibe correcciones de seguridad |
| `latest` | Probar e integrar. Sigue a la rama `main` y cambia sin aviso |
| `.devN` | Nada: son anteriores a la 1.0 |

Todas sirven para `linux/amd64` y `linux/arm64`: Docker elige la tuya.

## Qué incluye

- **Para tus aplicaciones:** OpenID Connect con PKCE, renovación con rotación, introspección, revocación y salida.
- **Para entrar:** contraseña, passkeys, código por correo, Google, Microsoft, GitHub u otro proveedor OpenID Connect, y segundo factor. Lo opcional viene desactivado y usa tus credenciales.
- **Para administrar:** personas, roles, permisos, organizaciones, grupos, invitaciones y auditoría.
- **Con sus páginas o con las tuyas:** una [API](https://github.com/Blandskron/KronIAM/blob/main/docs/guias/front.md) hace lo mismo que ellas, y KronIAM puede quedar en una red privada. De momento, en `latest`.
- **Para servicios y agentes de IA:** [identidad propia](https://github.com/Blandskron/KronIAM/blob/main/docs/guias/servicios.md), con roles, caducidad y un responsable.
- **Para operar:** SQLite o PostgreSQL, y copias cifradas con SQLite.

## Seguridad

**Cómo está hecha la imagen**

- Corre sin privilegios, con el usuario `10001`, y no lleva `pip`.
- Cada instalación genera sus propias claves. En la imagen no hay ninguna, ni contraseñas.
- Cada arquitectura lleva adjunta la lista de lo que contiene (SBOM). La CI la analiza con Trivy y no deja pasar una vulnerabilidad crítica sin una excepción escrita y con fecha.
- Se publica exactamente la imagen que pasó las pruebas, sin construirla otra vez.

**Cómo endurecerla**

Funciona con el sistema de archivos de solo lectura y sin capacidades. Añade esto a su servicio:

```yaml
    read_only: true
    tmpfs: [/tmp]
    cap_drop: [ALL]
    security_opt: ["no-new-privileges:true"]
```

**Antes de usarla con personas reales**

- Sigue la guía de [producción](https://github.com/Blandskron/KronIAM/blob/main/docs/guias/produccion.md), con PostgreSQL y TLS. El ejemplo de arriba usa HTTP y es solo para tu equipo.
- Guarda la clave maestra fuera del servidor y [prueba una copia](https://github.com/Blandskron/KronIAM/blob/main/docs/guias/copia.md).
- **Ninguna persona ajena al proyecto ha revisado su seguridad.** Lee los [límites conocidos](https://github.com/Blandskron/KronIAM/blob/main/SECURITY.md).

¿Has encontrado un fallo? No abras una incidencia pública: usa el [formulario privado](https://github.com/Blandskron/KronIAM/security/advisories/new).

## Configuración

| Variable | Por defecto | Para qué |
|---|---|---|
| `KRONIAM_PUBLIC_URL` | Sin definir | La dirección que abre el navegador |
| `KRONIAM_PROFILE` | `local` | `production` exige HTTPS y PostgreSQL |
| `KRONIAM_DATABASE_URL` | SQLite en `/data` | `postgresql://usuario:clave@host:puerto/base` |
| `KRONIAM_TRUSTED_PROXIES` | Ninguno | Las direcciones de tu proxy |

Todas admiten la forma `*_FILE` para leerlas de un archivo. Están en la [referencia](https://github.com/Blandskron/KronIAM/blob/main/docs/guias/referencia.md).

El volumen `/data` guarda la base SQLite y las claves. **Si lo pierdes sin una copia, no se recupera.** La imagen escucha en el puerto `8000`.

## Guías

[Instalar](https://github.com/Blandskron/KronIAM/blob/main/docs/guias/instalar.md) · [integrar una aplicación](https://github.com/Blandskron/KronIAM/blob/main/docs/guias/integrar.md) · [con tus pantallas](https://github.com/Blandskron/KronIAM/blob/main/docs/guias/front.md) · [con un agente de código](https://github.com/Blandskron/KronIAM/blob/main/docs/guias/agente.md) · [copiar y actualizar](https://github.com/Blandskron/KronIAM/blob/main/docs/guias/copia.md)

## Licencia

[Apache-2.0](https://github.com/Blandskron/KronIAM/blob/main/LICENSE), sin garantías. Los nombres y los logotipos de BLANDSKRON y de KronIAM quedan fuera de ella.
