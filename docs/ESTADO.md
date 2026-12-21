# Estado de KronIAM

**Última actualización:** 2026-12-20 · **Commit de partida:** `9443bb166670fa20db97075c52f9b5e13b50a419`

## Dónde estamos

- E0 (inventario y diseño): **hecha**, pendiente de que el propietario la revise.
- Producto: configuración validada, registros JSON, salud, claves propias por instalación, auditoría de solo inserción y tablas de usuario, organización, membresía y roles. Solo responde `/health/live` y `/health/ready`: todavía no se puede entrar ni administrar nada.
- Referencias: retiradas del árbol; siguen en el commit `9443bb1`.
- Siguiente tarea: **T1-06**, en el [backlog del primer hito](14-backlog-hito-1.md).

## Tablero

| Ciclo | Tareas | Estado |
|---|---|---|
| C1 | T1-01, T1-02, T1-04, T1-03 | Hecho |
| C2 | T1-05, T1-06, T1-07, T1-08 | T1-05 hecha · sigue T1-06 |
| C3 | T1-09, T1-10, T1-11, T1-17 | Pendiente |
| C4 | T1-12, T1-13, T1-14 | Pendiente |
| C5 | T1-15, T1-16 | Pendiente |

## Cómo retomar

1. Leer [AGENTS.md](../AGENTS.md) y este archivo.
2. Tomar la primera tarea pendiente cuyas dependencias estén hechas. **Una sola.**
3. Leer su ficha y los documentos que enlaza.
4. Confirmar versiones de dependencias: los datos de este plan son del 2026-12-20.
5. Implementar con pruebas, en ambos motores cuando afecte a datos.
6. Añadir una fila al registro con la evidencia y actualizar el tablero.
7. Si un hecho contradice el plan, cambiar el documento y la decisión afectada, no solo el código.

## Hechos, hipótesis y decisiones

| Tipo | Contenido |
|---|---|
| **Hechos** | Siete referencias inspeccionadas; 117 de 118 pruebas pasan en las tres que se pudieron ejecutar; licencias, versiones y especificaciones con fuente y fecha |
| **Hipótesis** | Objetivos de tiempo; Gunicorn en Python 3.14; DOT con issuer en la raíz; TOTP cifrado en allauth; compatibilidad real con Agnara |
| **Decisiones** | [ADR-01 a ADR-15](06-decisiones.md) |

## No verificado

- Pruebas de `Auth`, `auth-google-django-main` y `oauth2-jwt-django-main`: faltan esquemas o dependencias.
- Pruebas con las versiones que fija cada referencia: se usó Django 5.2.15 y Python 3.13.14.
- T1-05 y el traslado a la raíz en Linux y PostgreSQL 19: pendiente de subir el cambio a la CI.
- Construcción de cualquier imagen.
- Productos comparados: solo documentación, sin instalarlos.
- Uso real de la clave de Identity Bridge.

## Decisiones del propietario

P-01 a P-04, en [decisiones](06-decisiones.md#pendientes-del-propietario). Ninguna impide empezar C1. Sin P-01 no se puede publicar como código abierto.

## Registro

| Fecha | Tarea | Resultado | Evidencia |
|---|---|---|---|
| 2026-12-20 | E0 | Planificación escrita | Este directorio; referencias sin modificar |
| 2026-12-20 | T1-01 | Esqueleto, reglas de dependencias, bloqueo con hashes y CI | En Windows, Python 3.14 y Django 5.2.20: 27 pruebas verdes en SQLite y 27 en PostgreSQL 18.3; formato, estilo y tipos sin errores; los paquetes construidos solo contienen `kroniam`. También 27 verdes con Django 6.0.11 |
| 2026-12-20 | T1-01 | CI verde en Linux, PostgreSQL 18 y 19 | [Ejecución](https://github.com/Blandskron/KronIAM/actions/runs/50706033169) |
| 2026-12-20 | T1-02 | Configuración, registros y salud | En Windows: 121 pruebas verdes en SQLite, en PostgreSQL 18.3 y con Django 6.0.11; incluyen un proceso HTTP real sin base accesible |
| 2026-12-20 | T1-04 | Usuario, organización, membresía, rol y asignación, con sus restricciones | En Windows: 145 pruebas verdes en SQLite, en PostgreSQL 18.3 y con Django 6.0.11; migración desde cero en una base PostgreSQL vacía, sin cambios pendientes ni filas creadas |
| 2026-12-20 | Limpieza | Siete referencias retiradas del árbol | Idénticas a `9443bb1`, ya subido a GitHub; `auth-1/keys/` se borró después, con permiso del propietario |
| 2026-12-20 | T1-03 | Claves de instancia y cifrado con rotación | En Windows: 181 pruebas verdes y 1 omitida (permisos POSIX) en SQLite, en PostgreSQL 18.3 y con Django 6.0.11; pérdida de claves probada con el perfil de producción sobre PostgreSQL |
| 2026-12-20 | T1-02, T1-03, T1-04 | CI verde en Linux, PostgreSQL 18 y 19, con los permisos de las claves | [Ejecución](https://github.com/Blandskron/KronIAM/actions/runs/50708474518) |
| 2026-12-20 | Estructura | Módulos en la raíz; `src/kroniam/` deja de existir | Las 180 pruebas anteriores pasaron tras el traslado, antes de añadir nada |
| 2026-12-20 | T1-05 | Auditoría de solo inserción, ligada a la transacción | En Windows: 207 pruebas verdes y 1 omitida con SQLite y con Django 6.0.11. En PostgreSQL 18.3, las 199 que usan la base de pruebas |
