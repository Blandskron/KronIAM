# Operación y configuración de Auth

## Inicio con Google

Configura `GOOGLE_OIDC_CLIENT_ID` con el identificador público de un cliente web de Google. Registra el origen exacto de la interfaz, por ejemplo `http://localhost:3000`, y comprueba que esté incluido en `DJANGO_CORS_ALLOWED_ORIGINS`. No se necesita un secreto de cliente en React. El botón del [SDK de Google Identity Services](https://developers.google.com/identity/gsi/web/reference/js-reference) solo se carga en el acceso cuando ya existe la primera cuenta y el cliente está configurado. El usuario puede reintentar si el SDK no carga. Vaciar el identificador y recrear Auth deshabilita el proveedor.

Para actualizar una instalación, ejecuta `manage.py migrate --noinput` y `manage.py grant_auth_runtime` con el rol de migración antes de iniciar la API. Compose lo hace en auth-migrate. La migración 0005 crea users_googleidentity. El runtime puede consultar, insertar y retirar el vínculo al eliminar la cuenta. Un inicio previo a 0005 se reconoce solo si existe una cuenta inequívoca y su evento histórico contiene el mismo identificador de Google completo. Las demás coincidencias de correo se rechazan con 409. No se reasignan cuentas automáticamente.

Para revertir la aplicación deshabilita primero Google y conserva la tabla de vínculos. Revertir 0005 elimina esos datos y requiere una copia verificada. La [validación de identidad](https://developers.google.com/identity/gsi/web/guides/verify-google-id-token) usa claves públicas de Google, sin almacenar el ID token.

## Recuperación por correo

Configura `EMAIL_HOST`, `EMAIL_PORT` (587 por defecto), `EMAIL_USE_TLS=true` para STARTTLS y `DEFAULT_FROM_EMAIL` con un remitente autorizado. Inyecta `EMAIL_HOST_USER` y `EMAIL_HOST_PASSWORD` desde el entorno privado si el servidor exige autenticación. El timeout SMTP es de ocho segundos. Usa un buzón sintético local en las pruebas y desactiva TLS solo para un receptor local aislado sin credenciales.

`PASSWORD_RESET_ORIGIN` debe ser el origen exacto de la interfaz incluido en `DJANGO_CORS_ALLOWED_ORIGINS`. En desarrollo se utiliza `http://localhost:3000`. Producción exige HTTPS. La interfaz lee el enlace en la ruta de acceso y elimina el fragmento del historial actual. Nunca registres enlaces, tokens o mensajes de correo.

El límite por origen es de diez solicitudes por minuto para cada operación y de tres envíos por dirección cada quince minutos. Si el usuario no recibe el correo, comprueba la configuración, el evento `password_reset_delivery` y el estado del servidor SMTP. Sin un host configurado se conserva la asistencia manual. Vaciar `EMAIL_HOST` y recrear Auth detiene nuevos envíos.

Todos los comandos de Compose parten de la raíz. Para el arranque inicial y la creación automática del administrador, sigue el [README de Auth](../README.md).

## Flujo de arranque

1. `database-schema` prepara PostgreSQL y las tablas multiempresa del repositorio.
2. `auth-db-roles` aprovisiona `auth_migrate` y `auth_runtime`. Al actualizar, transfiere al rol de migración solo la propiedad de las tablas de Django.
3. `auth-migrate` aplica migraciones versionadas y concede acceso al rol web. Usa claves efímeras y carece del volumen de firma.
4. `tenant-integrity` aplica la migración 006 como operador del esquema, después de Django. Una referencia inconsistente o deriva detiene el arranque.
5. `auth-bootstrap` ejecuta `bootstrap_admin` con credenciales iniciales explícitas, rol DML `auth_runtime`, bloqueo asesor transaccional y claves efímeras. No promueve cuentas existentes ni cambia contraseñas.
6. `auth-service` sirve HTTP en loopback con Gunicorn como UID 10001. El entrypoint prepara permisos de los volúmenes y la imagen incluye los archivos estáticos.

Si un paso falla, consulta su salida antes de reintentar:

```powershell
docker compose -f docker/docker-compose.yml ps -a auth-db-roles auth-migrate tenant-integrity auth-bootstrap auth-service
docker compose -f docker/docker-compose.yml logs auth-db-roles auth-migrate tenant-integrity auth-bootstrap auth-service
```

Para volver a la imagen anterior, conserva los volúmenes y verifica la compatibilidad del esquema aplicado. El usuario de base de la versión anterior de Compose sigue teniendo acceso a las tablas tras el cambio de propiedad.

La integridad de membresías se aplica con `scripts/database/migrations/006_tenant_user_links.sql` solo después de `auth-migrate`, por `tenant-integrity`. No ejecutarla en `database-schema` antes de Django. Las instalaciones existentes requieren respaldo, escritores detenidos, preflight y disposición explícita de cualquier referencia heredada inconsistente antes de actualizar Compose. La [guía SQL](../../../scripts/database/docs/OPERATIONS.md#identidad-auth-y-membresías--segundo-incremento-plat-001c) detalla bloqueo, coste de la columna STORED y verificación de deriva. `run_all.sql` aplica las restricciones compartidas previas; la referencia a Auth queda fuera de él para respetar el orden de Django.

Una baja definitiva elimina membresías y asignaciones; no elimina documentos ni cambia su propietario histórico. Para suspender acceso conservando configuración, deshabilita la cuenta. Las altas normales usan la secuencia de Auth: no reasignar IDs eliminados, reiniciar esa secuencia ni importar cuentas reutilizando identificadores históricos. Al restaurar una copia, restaurar identidad y documentos coherentes y mantener la secuencia por encima de los IDs históricos; la FK no impide una reutilización manual privilegiada. No modificar tablas de Django ni ampliar permisos del rol web para aplicar este DDL. `makemigrations --check --dry-run` corresponde al rol de migración, no al rol HTTP.

## Entornos y secretos

Compose usa `AUTH_ENV=development`. Si necesitas credenciales locales propias para los roles, exporta `AUTH_DB_RUNTIME_PASSWORD` y `AUTH_DB_MIGRATE_PASSWORD` en el proceso que ejecuta Compose. Compose inyecta solamente las variables explícitas de cada servicio; Auth ya no carga otro `.env.example`. El `.env` raíz suministra `POSTGRES_PASSWORD`, `DJANGO_SECRET_KEY` y las credenciales iniciales; conserva los valores de instalaciones existentes al actualizar.

En un despliegue separado con `AUTH_ENV=production`, inyecta las variables siguientes desde el sistema de secretos. La validación efectiva está en [core/environment.py](../core/environment.py).

| Variable | Requisito |
|---|---|
| `DJANGO_SECRET_KEY` | Secreto aleatorio de al menos 50 caracteres. |
| `DJANGO_ALLOWED_HOSTS` | Lista explícita de hosts, sin comodines. |
| `DJANGO_CORS_ALLOWED_ORIGINS` | Opcional. Lista de orígenes HTTPS sin rutas. |
| `POSTGRES_DB`, `POSTGRES_HOST`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | Valores explícitos. Rol dedicado distinto de `postgres` y contraseña de al menos 16 caracteres. |
| `DJANGO_PRIVATE_KEY_PATH`, `DJANGO_PUBLIC_KEY_PATH` | Rutas explícitas. La clave privada debe existir antes del arranque y tener permisos de propietario. |

Producción fuerza HTTPS y activa cookies seguras. Si TLS termina en un proxy, configura Gunicorn para reconocer el esquema desde ese proxy de confianza. Los verificadores documentales solo reciben la clave pública.

## Actualización desde el volumen JWT compartido

1. Detén el stack anterior con `docker compose -f docker/docker-compose.yml stop` y conserva los volúmenes de datos.
2. Si conservas el administrador de demo anterior, cambia su contraseña antes de reabrir Auth con `docker compose -f docker/docker-compose.yml run --build --rm auth-service python manage.py changepassword blandskronadmin`.
3. Recrea el stack con `docker compose -f docker/docker-compose.yml up -d --build --wait` y vuelve a iniciar sesión.

La ejecución puntual del paso 2 no publica el puerto del servicio. Los JWT anteriores dejan de ser válidos tras la rotación. El volumen antiguo queda desmontado y puede contener material sensible. Retíralo según tu política de almacenamiento después de verificar la transición. Si solo falta el PEM público, Auth puede regenerarlo a partir de la clave privada actual.

## Límite de intentos y auditoría

La API y Django Admin comparten un límite de 8 intentos por cuenta normalizada y 30 por dirección de conexión en cada ventana fija de un minuto. El origen es `REMOTE_ADDR`. Detrás de un proxy puede ser la misma dirección para varios clientes.

El logger `blandskron.auth.audit` emite JSON a stderr para login, cambios de contraseña y mutaciones administrativas exitosas por API. Incluye un ID interno cuando corresponde. Omite cuerpos, contraseñas, tokens, nombres de usuario e IP. Programa la limpieza diaria de contadores antiguos:

```powershell
docker compose -f docker/docker-compose.yml exec -T auth-service python manage.py prune_login_budgets
```

Consulta las [pruebas y evidencia de auditoría](TESTS.md) y la [verificación de entrega](../../../docs/release/README.md) para integridad compartida y avisos de imagen.

## Reanudación de descargas de Ollama

Al iniciar cada proceso de Gunicorn, core/gunicorn_config.py busca trabajos interrumpidos. Un bloqueo de sesión PostgreSQL por trabajo coordina los procesos. Se permite un reintento automático dentro de los 30 minutos de vigencia, previa comprobación de cuenta, permisos, empresa, destino y modelo. Los trabajos antiguos sin actor o destino no se reproducen. Ante error, revisar la configuración y el estado en el panel antes de solicitar otra descarga. Mantener el archivo de configuración de Gunicorn en el comando de arranque. La ejecución depende del proceso web y no ofrece garantías de una cola duradera.
