# 09. Imagen, persistencia y operación

Estado: `PROPUESTA`, salvo la configuración, los registros, la salud y las claves, que tienen código. No se ha construido ninguna imagen. En este equipo hay cliente Docker 29.9.3; no se comprobó el motor.

## Seis conceptos distintos

| Concepto | Ejemplo | Se cambia con | Efecto |
|---|---|---|---|
| Puerto interno | 8000 | `KRONIAM_PORT` | Casi nunca hace falta |
| Puerto publicado | 8080 | `-p 8080:8000` | KronIAM no se entera; si la URL pública incluye el puerto, hay que cambiarla también |
| Dominio público | `id.example.org` | DNS y proxy | Invalida las passkeys del dominio anterior |
| URL pública | `https://id.example.org` | `KRONIAM_PUBLIC_URL` o asistente | Cambia enlaces y retornos |
| Issuer | Igual a la URL pública, sin barra final | Derivado | **Rompe cada cliente integrado** |
| Proxy inverso | Caddy, Nginx, Traefik | Su configuración | Termina TLS |

### Cambios en una instalación en uso

| Cambio | Sin clientes | Con clientes |
|---|---|---|
| Puerto publicado, con dominio y proxy delante | Libre | Libre |
| Puerto publicado en `localhost` | Actualizar la URL pública | Actualizar también el issuer en cada cliente |
| URL pública o issuer | Asistente y reinicio | Migración planificada: inventario de clientes, ventana, actualización de cada uno y nuevo inicio de sesión. **Sin doble issuer en v1** |

**Trampa habitual:** si la aplicación cliente vive en otro contenedor, `localhost:8080` es ella misma. Navegador y servidor deben ver el mismo issuer. T3-08 debe resolverlo y probarlo en la guía local.

## Variables

Cada una admite también la forma `*_FILE`, con la ruta de un archivo montado. Definir ambas impide arrancar. Una variable vacía cuenta como no definida.

| Variable | Por defecto | Contenido |
|---|---|---|
| `KRONIAM_PROFILE` | `local` | `local` o `production` |
| `KRONIAM_PUBLIC_URL` | Sin definir | Esquema, host y puerto, sin ruta. Obligatoria en producción |
| `KRONIAM_DATABASE_URL` | SQLite en el directorio de datos | `postgresql://usuario:clave@host:puerto/base`. Admite `sslmode`, `sslrootcert`, `sslcert`, `sslkey` y `connect_timeout` |
| `KRONIAM_DATA_DIR` | `/data` | Directorio persistente |
| `KRONIAM_TRUSTED_PROXIES` | Ninguno | IP o redes CIDR separadas por comas |
| `KRONIAM_MASTER_KEY` | Archivo del volumen | Clave maestra: 32 bytes en base64 (`openssl rand -base64 32`). Mejor montada con `_FILE` |
| `KRONIAM_SECRET_KEY` | Archivo del volumen | Clave de Django: 50 caracteres o más (`openssl rand -base64 48`). Mejor montada con `_FILE` |
| `KRONIAM_SETUP_CODE` | Sin definir | Código de instalación aportado por el operador, para plataformas sin `exec`. Mejor montado con `_FILE` |
| `KRONIAM_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` o `ERROR` |

El arranque informa de todos los problemas juntos y no repite los valores.

## Hosts, orígenes y proxies

- Hosts admitidos: el de la URL pública. Mientras esta sea local, también `localhost`, `127.0.0.1` y `[::1]`.
- Antes de inicializar, acceder por otro nombre o IP exige `KRONIAM_PUBLIC_URL`. Un host no permitido recibe 400. Las sondas `/health/*` responden con cualquier host, porque los orquestadores llaman por IP.
- Nunca `*` en hosts, CORS ni orígenes de confianza.
- `X-Forwarded-*` se descarta salvo que la conexión venga de `KRONIAM_TRUSTED_PROXIES`. `X-Forwarded-Host` se descarta siempre. De `X-Forwarded-For` vale la primera dirección no fiable desde la derecha. Tres referencias confían siempre en `X-Forwarded-Proto`.
- HTTP solo se admite con URL pública local. Cualquier otra exige `https://`, o el arranque falla con explicación.

## La imagen

| Requisito | Decisión | Se demuestra en |
|---|---|---|
| Sin compilar ni Node en el equipo de la persona | Estáticos, plantillas y documentación dentro | T1-12 |
| Construcción | Multietapa; base Python 3.14 *slim* fijada por digest | T1-12 |
| Usuario | UID fijo sin privilegios; solo lectura salvo `/data` y `/tmp` | T1-12 |
| Parada | SIGTERM, terminar peticiones, salir en 30 s | T1-12 |
| Registros | JSON por salida estándar, sin secretos ni cuerpos. Una línea por petición, con el patrón de la ruta y no la ruta real | Hecho |
| Etiquetas | `0.1.0` inmutable; `0.1` y `latest` móviles. La guía usa la completa | T1-15 |
| Arquitecturas | `linux/amd64`. `linux/arm64` se anuncia solo si pasa su prueba de arranque | T1-15 |

### Contexto de construcción

`.dockerignore` empieza por `*` y solo readmite los módulos del producto, `manage.py`, `pyproject.toml`, el archivo de bloqueo, `LICENSE` y los activos necesarios. Así **no entran** claves, bases locales ni `.env`. T1-13 inspecciona la imagen final y falla si encuentra alguno.

### Cadena de suministro

SBOM en formato SPDX o CycloneDX y análisis de dependencias en cada cambio. Procedencia y firma al publicar. Publicar exige autorización del propietario.

## Persistencia

```text
/data
├── kroniam.sqlite3      solo en el perfil local
├── keys/                0700; archivos 0600
│   ├── master.key       cifra los secretos guardados en la base
│   └── secret.key       SECRET_KEY de Django
└── instance.json        identidad de instancia y marcador, sin secretos
```

- Los secretos se generan una vez, justo antes de crear las tablas, y son únicos por instalación. Cada archivo aparece completo o no aparece, así que dos procesos simultáneos terminan con la misma clave.
- Si hay tablas o `instance.json` y falta una clave, se ha perdido: KronIAM no arranca ni genera otra. Si la base no responde, tampoco crea nada.
- **Rotar:** añadir la clave nueva en la primera línea del archivo y reiniciar. La primera cifra; las demás solo leen. No se retira la antigua hasta volver a cifrar lo que la usa.
- Un archivo de claves del volumen accesible para cualquier usuario impide arrancar.
- Sin volumen, los datos se pierden al eliminar el contenedor. La consola avisa cuando puede detectarlo y la guía siempre incluye `-v`.
- Con PostgreSQL, `/data/keys` sigue siendo necesario salvo que las claves se monten.

## Perfiles

| | Local | Producción |
|---|---|---|
| Base | SQLite, WAL, transacciones inmediatas | PostgreSQL con versión en soporte |
| Acceso | `http://localhost:<puerto>` | HTTPS por proxy |
| Réplicas | 1 | 1 en v1; varias en E8 |
| Comandos | `docker run` y `setup-code` | Compose con PostgreSQL, secretos y URL pública |
| Apto para | Probar, desarrollar | Usuarios reales |

La consola indica siempre el perfil activo. Con `KRONIAM_PROFILE=production`, el arranque falla si la URL es HTTP o la base es SQLite.

### Recorrido de producción

1. Dominio que apunta al servidor.
2. Crear los archivos de secretos.
3. Descargar el Compose versionado y fijar `KRONIAM_PUBLIC_URL` y `KRONIAM_TRUSTED_PROXIES`.
4. Levantar base, KronIAM y proxy con TLS.
5. `setup-code`, asistente y consola.
6. Programar la copia y **probar una restauración** antes de integrar la primera aplicación.

## Arranque, salud y migraciones

Orden: comprobar configuración, esperar a la base con límite, cargar o crear claves, migrar con un solo ejecutor y servir. La base va antes que las claves porque solo ella dice si la instalación es nueva. `kroniam migrate` ya hace los pasos de claves y migración; el servidor no arranca sin claves.

- `/health/live`: el proceso responde.
- `/health/ready`: base accesible, migraciones al día y claves cargadas. El fallo se explica en los registros, no en la respuesta. No depende de correo ni proveedores.
- `KRONIAM_AUTO_MIGRATE=false` permite migrar como paso aparte.
- Un binario más antiguo que la base se niega a arrancar.

## Copia, restauración y actualización

| Operación | Contrato |
|---|---|
| `kroniam backup create` | Copia coherente de base SQLite y claves, cifrada con contraseña del operador. Usa la API de copia de SQLite, no copia el archivo en caliente |
| PostgreSQL | `pg_dump` del operador y copia de `/data/keys`; ambas imprescindibles |
| `kroniam backup verify` | Comprueba versión, integridad y que la clave descifra |
| `kroniam backup restore` | Solo sobre instalación vacía; revoca sesiones y tokens |
| Actualizar | Copia, nueva etiqueta, migración, salud |
| Volver atrás | **Restaurar la copia.** No se prometen migraciones inversas |

Se revoca todo al restaurar porque un token retirado después de la copia volvería a ser válido.

## Mantenimiento

`kroniam maintenance run` limpia sesiones, códigos y tokens caducados y aplica la retención. En v1 lo programa el operador (cron del servidor o equivalente); la guía incluye el ejemplo y la consola muestra la última ejecución.
