# Estado de KronIAM

**Última actualización:** 2026-12-20 · **Commit de partida:** `9443bb166670fa20db97075c52f9b5e13b50a419`

## Dónde estamos

- E0 (inventario y diseño): **hecha**, pendiente de que el propietario la revise.
- Producto: configuración validada, registros JSON, salud, claves propias por instalación, auditoría de solo inserción, límite de intentos y tablas de usuario, organización, membresía y roles. Solo responde `/health/live` y `/health/ready`: todavía no se puede entrar ni administrar nada.
- Referencias: retiradas del árbol; siguen en el commit `9443bb1`.
- Siguiente tarea: **T1-07**, en el [backlog del primer hito](14-backlog-hito-1.md).

## Tablero

| Ciclo | Tareas | Estado |
|---|---|---|
| C2 | T1-07, T1-08 | Sigue T1-07 |
| C3 | T1-09, T1-10, T1-11, T1-17 | Pendiente |
| C4 | T1-12, T1-13, T1-14 | Pendiente |
| C5 | T1-15, T1-16 | Pendiente |

## Cómo retomar

1. Leer [AGENTS.md](../AGENTS.md) y este archivo.
2. Tomar la primera tarea pendiente cuyas dependencias estén hechas. **Una sola.**
3. Leer su ficha y los documentos que enlaza.
4. Confirmar versiones de dependencias: los datos de este plan son del 2026-12-20.
5. Implementar con pruebas, en ambos motores cuando afecte a datos.
6. Retirar la ficha del backlog, añadir una fila a [Hecho](#hecho) con la evidencia y actualizar el tablero.
7. Si un hecho contradice el plan, cambiar el documento y la decisión afectada, no solo el código.

## Hechos, hipótesis y decisiones

| Tipo | Contenido |
|---|---|
| **Hechos** | Siete referencias inspeccionadas; 117 de 118 pruebas pasan en las tres que se pudieron ejecutar; licencias, versiones y especificaciones con fuente y fecha |
| **Hipótesis** | Objetivos de tiempo; Gunicorn en Python 3.14; DOT con issuer en la raíz; TOTP cifrado en allauth; compatibilidad real con Agnara |
| **Decisiones** | [ADR-01 a ADR-15](06-decisiones.md) |

## No verificado

- T1-05, T1-06 y el traslado a la raíz en Linux y PostgreSQL 19: pendiente de subir el cambio a la CI.
- Construcción de cualquier imagen.
- Productos comparados: solo documentación, sin instalarlos.
- Uso real de la clave de Identity Bridge.

## Decisiones del propietario

P-01 a P-04, en [decisiones](06-decisiones.md#pendientes-del-propietario). Ninguna bloquea lo que queda de E1, salvo publicar. Sin P-01 no se puede publicar como código abierto.

## Hecho

Las pruebas se ejecutan en Windows con SQLite y PostgreSQL 18.3. La CI añade Linux y PostgreSQL 19.

| Tarea | Resultado | Commit | CI |
|---|---|---|---|
| E0 | Planificación | `fa455ae` | — |
| T1-01 | Esqueleto, reglas de dependencias, bloqueo con hashes | `0891c29` | [Verde](https://github.com/Blandskron/KronIAM/actions/runs/50706033169) |
| T1-02 | Configuración validada, registros JSON y salud | `fa20028` | [Verde](https://github.com/Blandskron/KronIAM/actions/runs/50708474518) |
| T1-04 | Usuario, organización, membresía, rol y asignación | `d2c0d40` | La misma |
| T1-03 | Claves de instancia y cifrado con rotación | `2ef276f` | La misma |
| T1-05 | Auditoría de solo inserción; módulos en la raíz | `0b0d00a` | Pendiente |
| T1-06 | Límite de intentos: de 50 simultáneos pasan 10, con hilos y con procesos | `git log --grep=T1-06` | Pendiente |
