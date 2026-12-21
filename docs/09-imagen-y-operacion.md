# 09. Imagen, persistencia y operación

Estado: `PROPUESTA`. No se ha construido ninguna imagen. En este equipo hay cliente Docker 29.9.3; no se comprobó el motor.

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

## Hosts, orígenes y proxies

- Hosts admitidos: el de la URL pública. Mientras esta sea local, también `localhost`, `127.0.0.1` y `[::1]`.
- Antes de inicializar, acceder por otro nombre o IP exige `KRONIAM_PUBLIC_URL`. Un host no permitido recibe 400.
- Nunca `*` en hosts, CORS ni orígenes de confianza.
- `X-Forwarded-*` se descarta salvo que la conexión venga de `KRONIAM_TRUSTED_PROXIES`. Tres referencias confían siempre en `X-Forwarded-Proto`.
- HTTP solo se admite con URL pública local. Cualquier otra exige `https://`, o el arranque falla con explicación.

## La imagen

| Requisito | Decisión | Se demuestra en |
|---|---|---|
| Sin compilar ni Node en el equipo de la persona | Estáticos, plantillas y documentación dentro | T1-12 |
| Construcción | Multietapa; base Python 3.14 *slim* fijada por digest | T1-12 |
| Usuario | UID fijo sin privilegios; solo lectura salvo `/data` y `/tmp` | T1-12 |
| Parada | SIGTERM, terminar peticiones, salir en 30 s | T1-12 |
| Registros | JSON por salida estándar, sin secretos ni cuerpos | T1-02 |
| Etiquetas | `0.1.0` inmutable; `0.1` y `latest` móviles. La guía usa la completa | T1-15 |
| Arquitecturas | `linux/amd64`. `linux/arm64` se anuncia solo si pasa su prueba de arranque | T1-15 |

### Contexto de construcción

`.dockerignore` empieza por `*` y solo readmite `src/`, `pyproject.toml`, el archivo de bloqueo, `LICENSE` y los activos necesarios. Así **no entran** las referencias, `jwt_private.pem`, `auth-1/db.sqlite3` ni `.env`. T1-13 inspecciona la imagen final y falla si encuentra una clave privada o una carpeta de referencia.

### Cadena de suministro

SBOM en formato SPDX o CycloneDX y análisis de dependencias en cada cambio. Procedencia y firma al publicar. Publicar exige autorización del propietario.

## Persistencia

```text
/data
├── kroniam.sqlite3      solo en el perfil local
├── keys/                clave maestra, SECRET_KEY y claves de firma (0600)
└── instance.json        identidad de instancia y marcador, sin secretos
```

- Los secretos se generan en el primer arranque y son únicos por instalación. Se crean con apertura exclusiva: dos procesos simultáneos no generan dos claves.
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

Orden: comprobar configuración, cargar o crear claves, esperar a la base con límite, migrar con un solo ejecutor y servir.

- `/health/live`: el proceso responde.
- `/health/ready`: base accesible, migraciones al día y claves cargadas. No depende de correo ni proveedores.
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
