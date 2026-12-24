# Auditoría, mantenimiento y API

## Consultar la auditoría

**Consola → Auditoría** muestra qué ha pasado, quién lo hizo y a quién afecta. La ven el propietario y el auditor. Se filtra por persona, hecho, resultado y fechas, siempre en UTC. De quien se dio de baja solo queda su identificador, que también sirve para filtrar.

**Código o renovación usados dos veces**, con resultado *Denegado*, es la señal de que alguien copió una credencial: KronIAM ya revocó lo que salió de ella. También ocurre si una aplicación renueva dos veces a la vez. Si se repite en la misma aplicación sin esa causa, renueva su secreto.

Los hechos no se pueden cambiar ni borrar desde KronIAM. Quien administra la base de datos sí podría.

## Relacionar un hecho con los registros

La **Petición** de cada hecho es el `request_id` de los registros del servidor y la cabecera `X-Request-ID` de la respuesta. Si la aplicación que llama envía `traceparent` ([W3C Trace Context](https://www.w3.org/TR/trace-context/)), esas líneas llevan además su `trace_id`. Lo escribe quien llama: sirve para buscar, no como prueba.

## Programar el mantenimiento

Borra las sesiones, los enlaces, los tokens y los contadores de intentos caducados, y los hechos de auditoría que superan su plazo. Se puede ejecutar con KronIAM en marcha y repetir sin problema:

```bash
docker exec kroniam kroniam maintenance run
```

**KronIAM no lo ejecuta solo.** Prográmalo una vez al día en el servidor; con cron, por ejemplo:

```text
15 3 * * * docker exec kroniam kroniam maintenance run
```

**Consola → Sistema** muestra cuándo se hizo por última vez.

## Plazo de conservación

Son 365 días. Para cambiarlo, define `KRONIAM_AUDIT_RETENTION_DAYS` con un número entre 30 y 36500 y recrea el contenedor. Al acortarlo, el siguiente mantenimiento borra los hechos sobrantes **y no se pueden recuperar** salvo desde una copia.

## Consultar desde la API

`/api/v1/` ofrece las personas con sus roles y la auditoría, **solo para leer**. Usa la sesión y los permisos de quien ha entrado en la consola. Un programa solo puede leer los miembros de una organización, con un token ([directorio](organizaciones.md#directorio-de-miembros-para-una-aplicación)). Los cambios se hacen en la consola.

Su documentación está en `/api/docs/` (Swagger UI, para probar) y `/api/redoc/` (ReDoc, para leer), enlazadas en la portada. Si la consola lleva 30 minutos sin usarse, la API responde `confirmation_required` hasta que confirmes allí tu contraseña.
