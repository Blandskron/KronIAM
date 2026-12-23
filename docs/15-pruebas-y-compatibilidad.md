# 15. Pruebas y compatibilidad

Lo hecho y su prueba están en [ESTADO](ESTADO.md#hecho); lo que nadie ha comprobado, en [no verificado](ESTADO.md#no-verificado).

## Reglas

- Rápidas en cada cambio; imagen y navegador antes de integrar; conformidad y proveedores reales antes de publicar. Las partes independientes, en paralelo.
- Una prueba **simulada** demuestra la lógica propia, no que el proveedor real responda así. Todo informe dice versión, motor y entorno.
- Un secreto centinela, creado en la prueba, no aparece en respuestas, errores, registros, auditoría ni exportaciones.
- Lo que depende de concurrencia se prueba con procesos distintos, no solo hilos.
- Una prueba inestable se corrige o se aparta con motivo; no se repite hasta que pase.

## Matriz de compatibilidad

| Componente | Probado | Sin probar |
|---|---|---|
| Python | 3.14, en Windows y Linux | |
| Django | 5.2.20 y, sin bloquear, 6.0 | 6.2 LTS (T8-12) |
| PostgreSQL | 18 y 19 en la CI; 18 en Windows | |
| SQLite | La de la imagen, 3.46.1 | |
| Arquitectura | `linux/amd64` y `linux/arm64`, cada una en su equipo de la CI; las guías en Chrome, solo en `amd64` | |
| DOT y allauth | 3.4.2 y 65.23.3, en ambos motores | |
| Navegadores | Chrome, y los Firefox y WebKit de Playwright; passkeys, solo en Chrome y Edge | Safari de Apple |
| Agnara, MCP y A2A | | Nada: solo leído ([11](11-agentes-mcp-a2a.md)) |

## Conformidad OpenID Connect

**Pasar la suite no es estar certificado**: la certificación la concede la OpenID Foundation, y KronIAM no la ha pedido.

El 2026-12-22, con `0.3.0.dev2`, la suite `release-v5.3.5` y el plan `oidcc-basic-certification-test-plan`, sobre el Compose de producción: **2 módulos pasan, 30 fallan y 3 se omiten**. Se repite con [run.py](../tests/conformance/run.py).

| Módulos | Resultado | Motivo |
|---|---|---|
| `oidcc-ensure-request-with-valid-pkce-succeeds`, `oidcc-response-type-missing` | Pasan | |
| 28 | Fallan | El plan no envía PKCE y KronIAM lo exige a todos. Depende de [P-05](06-decisiones.md#pendientes-del-propietario) |
| `oidcc-ensure-registered-redirect-uri`, `oidcc-ensure-request-object-with-redirect-uri` | Fallan | KronIAM hace lo debido, mostrar su error sin volver a la aplicación; la suite espera que una persona aporte una captura |
| `oidcc-scope-address`, `oidcc-scope-phone`, `oidcc-scope-all` | Omitidos | KronIAM no ofrece esos datos |

La tabla completa está en el commit `4b675c9`, `docs/conformidad/README.md`.

## Tiempos

Medidos el 2026-12-21 con [measure_startup.py](../deploy/measure_startup.py), imagen `0.1.0.dev1` y SQLite, 20 repeticiones, en un portátil con Intel Core i7-1165G7, Windows 11 y Docker Desktop. Es un solo equipo: en un servidor modesto será más lento.

| Medida | p50 | p95 | Objetivo |
|---|---|---|---|
| M1, descarga | 65,6 MB comprimidos (`amd64`) | — | Se publica el tamaño, no el tiempo |
| M2, arranque en frío, sin descarga | 2,9 s | 3,4 s | p95 ≤ 30 s: cumplido |
| M3, rearranque | 2,4 s | 2,8 s | p95 ≤ 10 s: cumplido |
| M4, crear la cuenta de administrador | — | — | ≤ 2 min, una persona con la guía: **sin medir** |
| M5, primera integración | — | — | ≤ 15 min, una persona con la guía: **sin medir**. La parte mecánica tarda entre 11 y 15 s |

## Pruebas con personas

**No se han hecho** y no bloquean ninguna versión ([ADR-24](06-decisiones.md#adr-24)). Lo que revise un agente no cuenta.

- **Instalar (T1-16):** quien no participó en el desarrollo sigue solo [la guía](guias/instalar.md). Se anota fecha, experiencia con Docker, sistema, tiempo hasta la consola, dónde dudó y si terminó sin ayuda.
- **Lector de pantalla (T9-06):** con [NVDA](https://www.nvaccess.org/download/) y Firefox o Chrome, sin mirar la pantalla: instalar, entrar con segundo factor, añadir a una persona, registrar una aplicación y borrar la propia cuenta. Se anota versión, recorrido y qué falló o costó.

## Afirmaciones públicas

| Para decir… | Hace falta |
|---|---|
| «Proveedor OpenID Connect» | Los ejemplos de integración verdes: se cumple |
| «Pasa la suite de conformidad» | Que pase, con informe y versión: hoy no pasa |
| «OpenID Certified» | La certificación formal, no planificada |
| «Compatible con MCP» o «con A2A» | T6-08 o T7-04, con la versión y el subconjunto |
| «En segundos» | M2, aclarando que excluye la descarga |
| «Seguro», «enterprise-ready», «soporte completo» | No se usan; se describe el control concreto |
