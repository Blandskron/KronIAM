# Producción con Compose y TLS

[deploy/production](../../deploy/production) levanta PostgreSQL, KronIAM y [Caddy](https://caddyserver.com), que obtiene el certificado y termina TLS. Lo prueba [test_production.py](../../tests/test_production.py) con la imagen real y la CA local de Caddy en vez de Let's Encrypt.

Necesitas un servidor con Docker y Compose, un dominio que apunte a él y los puertos 80 y 443 abiertos.

## 1. Archivos

Copia `compose.yaml` y `Caddyfile` a una carpeta del servidor y crea allí los secretos. Cada instalación tiene los suyos: no copies los de otra.

```bash
mkdir -m 700 secrets
openssl rand -base64 32 | tr -d '/+=\n' > secrets/db_password
printf 'postgresql://kroniam:%s@db:5432/kroniam' "$(cat secrets/db_password)" > secrets/database_url
openssl rand -base64 32 > secrets/master_key
openssl rand -base64 48 > secrets/secret_key
chmod 644 secrets/*
```

Los archivos se leen dentro de los contenedores con otros usuarios; por eso la carpeta es `700` y ellos `644`. **Guarda `master_key` fuera del servidor**: sin ella no se descifran los secretos de la base ni las copias.

## 2. Levantar

```bash
export KRONIAM_DOMAIN=id.example.org KRONIAM_TLS=tu@correo.org KRONIAM_VERSION=<versión>
docker compose up -d --wait
docker compose exec kroniam kroniam setup-code
```

Abre `https://id.example.org` y sigue el asistente con el código. `KRONIAM_TLS` es el correo de la cuenta de Let's Encrypt; `internal` usa una CA local, solo para probar.

| Pieza | Red | Publicada |
|---|---|---|
| Caddy | `edge` | 80 y 443. El 80 redirige a HTTPS |
| KronIAM | `edge` y `data` | No. Solo confía en `X-Forwarded-*` desde `edge` |
| PostgreSQL | `data`, sin salida a Internet | No |

KronIAM corre con el perfil de producción: no arranca con HTTP ni con SQLite. Su sistema de archivos es de solo lectura, sin capacidades. Si `172.31.250.0/24` ya se usa en el servidor, elige otra red con `KRONIAM_EDGE_SUBNET`.

## 3. Antes de integrar aplicaciones

1. Programa la copia y **prueba una restauración** ([copia](copia.md)).
2. Crea las organizaciones y quien las administra ([organizaciones](organizaciones.md)).
3. Registra la primera aplicación ([integrar](integrar.md)).

Otras aplicaciones del mismo servidor alcanzan KronIAM por una red solo de servidores con `KRONIAM_INTERNAL_URL` ([dirección interna](../06-decisiones.md#adr-16)). Añádela a `compose.yaml` junto a esa red.

## Quién llega a la consola

Las personas necesitan las páginas de entrar y las de su cuenta, no la consola. Para administrar solo desde tu red:

```bash
export KRONIAM_ADMIN_FROM="10.0.0.0/8 192.168.0.0/16"
docker compose up -d --wait
```

Desde cualquier otro sitio, la consola, Django Admin y la API responden 404. Sin definirla se administra desde todas partes, siempre con contraseña y permiso. Si delante de Caddy hay otro proxy o una CDN, no sirve: Caddy ve la dirección de ese.

Para que tus usuarios no vean ninguna página de KronIAM, ponlo detrás de [tu propio front](front.md#en-producción).

## Actualizar

```bash
export KRONIAM_VERSION=<nueva>
docker compose pull kroniam && docker compose up -d --wait
```

Haz una copia antes. KronIAM migra la base al arrancar, con un solo ejecutor.
