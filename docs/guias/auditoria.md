# Auditoría y mantenimiento

## Consultar la auditoría

**Consola → Auditoría** muestra qué ha pasado, quién lo hizo y a quién afecta. La ven el propietario y el auditor. Se filtra por persona, hecho, resultado y fechas, siempre en UTC. De quien se dio de baja solo queda su identificador, que también sirve para filtrar.

**Código o renovación usados dos veces**, con resultado *Denegado*, es la señal de que alguien copió una credencial: KronIAM ya revocó lo que salió de ella. También ocurre si una aplicación renueva dos veces a la vez. Si se repite en la misma aplicación sin esa causa, renueva su secreto.

**Acceso denegado** es que alguien con cuenta, o una aplicación, pidió algo que su rol no le permite, en la consola o por la API. Si sus detalles dicen `beyond_role`, tenía el permiso, pero quiso dar o quitar más de lo que su rol alcanza, como sacar a un propietario: una vez puede ser un descuido. **Token presentado a una API que no es la suya** es que un programa reenvía tokens, o que alguien prueba uno en varios sitios. Los dos se anotan una vez por hora aunque se repitan.

Los hechos no se pueden cambiar ni borrar desde KronIAM. Quien administra la base de datos sí podría.

## Relacionar un hecho con los registros

La **Petición** de cada hecho es el `request_id` de los registros del servidor y la cabecera `X-Request-ID` de la respuesta. Si la aplicación que llama envía `traceparent` ([W3C Trace Context](https://www.w3.org/TR/trace-context/)), esas líneas llevan además su `trace_id`. Lo escribe quien llama: sirve para buscar, no como prueba.

## Mantenimiento

El servidor borra solo, una vez al día, las sesiones, los enlaces, los tokens y los contadores de intentos caducados, y los hechos de auditoría que superan su plazo. Empieza cinco minutos después de arrancar. Si falla, queda en los registros y lo intenta otra vez a la media hora. **Consola → Sistema** muestra cuándo se hizo por última vez.

Para hacerlo ya, también con KronIAM en marcha:

```bash
docker exec kroniam kroniam maintenance run
```

## Plazo de conservación

Son 365 días. Para cambiarlo, define `KRONIAM_AUDIT_RETENTION_DAYS` con un número entre 30 y 36500 y recrea el contenedor. Al acortarlo, el siguiente mantenimiento borra los hechos sobrantes **y no se pueden recuperar** salvo desde una copia.
