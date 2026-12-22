# 15. Pruebas y compatibilidad

Estado: existen las pruebas de lo ya [hecho](ESTADO.md#hecho); lo demás es `PROPUESTA`.

## Tipos de evidencia

| Tipo | Qué demuestra | Qué no demuestra |
|---|---|---|
| **Simulada** | Lógica propia con el exterior sustituido | Que el proveedor real responda así |
| **Integración** | Base real, imagen real, cliente independiente | Cumplimiento completo de un estándar |
| **Conformidad** | Resultado de una suite oficial | Certificación, ni seguridad general |
| **Manual** | Lo que hizo una persona, con fecha y registro | Que siga funcionando mañana |

Todo informe indica tipo, versión, motor y entorno.

## Escenarios obligatorios

| # | Escenario | Tipo | Se cumple en |
|---|---|---|---|
| 1 | Instalación vacía hasta la consola | Integración, imagen | Hecho |
| 2 | Inicialización con 20 intentos simultáneos | Integración, dos motores | Hecho |
| 3 | Recrear el contenedor conserva usuarios, configuración y claves | Integración, imagen | Hecho |
| 4 | Puertos 8000, 8080 y otro | Integración, imagen | Hecho |
| 5 | Entrar, salir y revocar sesión | Integración | Hecho |
| 6 | Permisos aplicados en servidor, no solo ocultos | Integración | Hecho |
| 7 | Usuario suspendido pierde sesión y tokens | Integración | Hecho: sesión, código, `userinfo`, renovación e introspección ([test_tokens.py](../tests/test_tokens.py)) |
| 8 | Aislamiento entre organizaciones | Integración | Hecho: consultas, decisión, cada ruta y cada token ([test_crossing.py](../tests/test_crossing.py)) |
| 9 | Proveedor incompleto o caído no rompe el acceso | Simulada e integración | Hecho ([test_capabilities.py](../tests/test_capabilities.py), [test_social_access.py](../tests/test_social_access.py)) |
| 10 | Login OIDC con cliente independiente | Integración | Hecho ([test_examples.py](../tests/test_examples.py)) |
| 11 | Suite de la OpenID Foundation | Conformidad | Ejecutada, [con fallos](conformidad/README.md) |
| 12 | MFA, recuperación y códigos | Integración | Hecho ([test_email_access.py](../tests/test_email_access.py), [test_second_factor.py](../tests/test_second_factor.py), [test_passkeys.py](../tests/test_passkeys.py)) |
| 13 | Cuentas de servicio y claves de API | Integración | T6-01, T6-03 |
| 14 | Cliente MCP oficial sin Agnara | Integración | T6-08 |
| 15 | Cliente A2A oficial | Integración | T7-04 |
| 16 | OpenAPI coincide con la API real | Integración | Hecho |
| 17 | Actualizar con datos de la versión anterior | Integración, imagen, dos motores | Hecho desde `0.3.0.dev1`, la primera publicada: siguen la sesión, la contraseña, el `sub`, la aplicación con su secreto, el permiso, la renovación y las claves de firma ([test_upgrade.py](../tests/test_upgrade.py)). Entre versiones seguidas se probó a mano hasta `0.6.0.dev1`; la anterior se niega a abrir una base más nueva |
| 17b | Pasar de SQLite a PostgreSQL | Integración, imagen | Hecho: mismas filas, `sub`, secretos y tokens, y vuelta atrás ([test_moving.py](../tests/test_moving.py), [test_upgrade.py](../tests/test_upgrade.py), [test_guides.py](../tests/test_guides.py)) |
| 18 | Restaurar en una instalación vacía | Integración, imagen | Hecho |
| 19 | Google, GitHub y Microsoft reales | **Manual**, cuentas de prueba | Simulados ([test_social_access.py](../tests/test_social_access.py), [test_providers.py](../tests/test_providers.py)); con los reales, falta |

### Pruebas transversales de seguridad

- Cada endpoint clasificado y probado sin sesión y con cada rol ([test_contract.py](../tests/test_contract.py)); con otra organización, cuando reciba una.
- Cada capacidad apagada responde como inexistente en vista, API y protocolo.
- Un secreto centinela, creado en la prueba, no aparece en respuestas, errores, registros, auditoría ni exportaciones.
- Reglas que dependen de concurrencia: con procesos distintos, no solo hilos.

## Ejecución

- Partes independientes en paralelo: SQLite, PostgreSQL, navegador, imagen.
- Rápidas en cada cambio; imagen y navegador antes de integrar; conformidad y proveedores reales antes de publicar.
- Una prueba inestable se corrige o se aparta con tarea y motivo; no se repite hasta que pase.

### Lector de pantalla

La hace una persona con [NVDA](https://www.nvaccess.org/download/) y Firefox o Chrome. Recorre, sin mirar la pantalla: instalar, entrar con segundo factor, añadir a una persona, registrar una aplicación y borrar la propia cuenta. Se anotan también los fallos. **Todavía no se ha hecho** y no bloquea la 1.0 ([ADR-24](06-decisiones.md#adr-24)); lo que revise un agente no cuenta.

| Fecha | Versión de NVDA y navegador | Recorrido | Qué falló o costó |
|---|---|---|---|

## Medición de tiempos

| Medida | Método |
|---|---|
| M1 | Solo tamaño comprimido por arquitectura. No se publica tiempo |
| M2 y M3 | Guion que lanza el contenedor y consulta `/health/ready` cada 100 ms. 20 repeticiones, p50 y p95, CPU, memoria y disco descritos. M2 con volumen nuevo cada vez |
| M4 | Persona que no participó en el desarrollo, con la guía. Cronómetro desde que carga `/setup/`. Se anota dónde duda |
| M5 | Igual, desde la consola hasta ver su nombre en la aplicación de ejemplo. La parte mecánica la mide [test_examples.py](../tests/test_examples.py): registrar en la consola, arrancar el ejemplo de Django y entrar. El 2026-12-21, entre 11 y 15 s en un portátil con Windows y Docker Desktop |
| M6 | Se registran por separado los minutos en KronIAM y en el proveedor |

### Resultados de E1

Medidos el 2026-12-21 con [measure_startup.py](../deploy/measure_startup.py) e imagen `0.1.0.dev1`, SQLite, 20 repeticiones en serie.

| Medida | p50 | p95 | Máximo | Objetivo |
|---|---|---|---|---|
| M1, tamaño comprimido `amd64` | 65,6 MB | — | — | No se promete tiempo |
| M2, arranque en frío, sin descarga | 2,9 s | 3,4 s | 3,4 s | ≤ 30 s: cumplido |
| M3, rearranque | 2,4 s | 2,8 s | 2,8 s | ≤ 10 s: cumplido |
| M4, inicialización por una persona | — | — | — | ≤ 2 min: **no hecha**, aplazada ([ADR-24](06-decisiones.md#adr-24)) |

- **Equipo:** portátil con Intel Core i7-1165G7 (8 hilos), 32 GB y SSD NVMe, con batería. Windows 11 y Docker Desktop, motor 29.9.3 sobre WSL2 con 8 CPU y 15,5 GiB. Había otros contenedores y programas en marcha.
- **Límite:** es un solo equipo. En un servidor modesto será más lento.

Para M4, cada persona sigue solo la guía [Instalar](guias/instalar.md), sin ayuda. Se anota:

| Fecha | Persona (sin nombre) y experiencia con Docker | Sistema | Tiempo desde `/setup/` hasta la consola | Dónde dudó | Terminó sin ayuda |
|---|---|---|---|---|---|

## Matriz de compatibilidad

Solo pasa a "Probado" con enlace a su ejecución.

| Componente | Objetivo | Estado |
|---|---|---|
| Python | 3.14 | Probado en Windows y Linux |
| Django | 5.2 LTS | Código actual probado con 5.2.20 y, sin bloquear, con 6.0.11 |
| Django | 6.2 LTS | Futuro (T8-12) |
| SQLite | La incluida en la imagen | 3.46.1, probada en la imagen |
| PostgreSQL | 19 y 18, las dos últimas al empezar el proyecto | 18 en Windows; 18 y 19 en la CI |
| Arquitectura | `linux/amd64` | Imagen [probada en la CI](https://github.com/Blandskron/KronIAM/actions/runs/50956615370) |
| Arquitectura | `linux/arm64` | Imagen [probada en la CI](https://github.com/Blandskron/KronIAM/actions/runs/50956615370) en un equipo nativo, sin las guías en Chrome |
| DOT | 3.4.2 | En uso, con Django 5.2.20 y 6.0, Python 3.14, SQLite y PostgreSQL 18.3 ([ADR-03](06-decisiones.md#adr-03)) |
| allauth | 65.23.2 | En uso, con Django 5.2.20, Python 3.14, SQLite y PostgreSQL 18.3. Declara Django 4.2-6.1 |
| Agnara | 1.0.4 | Metadatos compatibles; sin integrar |
| MCP | 2026-07-28 | Especificación leída |
| A2A | 1.0 | Especificación leída, subconjunto definido |
| Navegadores | Dos últimas versiones de Chrome, Firefox, Safari y Edge | Chrome actual y los Firefox y WebKit de Playwright 1.66.1, todos los recorridos salvo passkeys; Edge, solo passkeys. WebKit no es Safari: el de Apple no se ha probado |

## Especificaciones de referencia

| Especificación | Estado al consultar | Uso |
|---|---|---|
| [MCP 2026-07-28, autorización](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization) | Vigente | E6 |
| [A2A 1.0](https://a2a-protocol.org/latest/specification/) | Vigente | E7 |
| [RFC 9700](https://www.rfc-editor.org/rfc/rfc9700.html) | Publicada (BCP) | E3 |
| OAuth 2.1 | **Borrador** | Solo orientación |
| [CIMD](https://datatracker.ietf.org/doc/draft-ietf-oauth-client-id-metadata-document/) | **Borrador** | E6, experimental |
| [ID-JAG](https://datatracker.ietf.org/doc/draft-ietf-oauth-identity-assertion-authz-grant/) | **Borrador 06** | Vigilar |
| [RFC 8707](https://www.rfc-editor.org/rfc/rfc8707.html), [RFC 9728](https://www.rfc-editor.org/rfc/rfc9728.html) | Publicadas | E3 y E6 |
| [NIST SP 800-63B-4](https://pages.nist.gov/800-63-4/sp800-63b.html), [OWASP contraseñas](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html) | Publicadas | E1 |

## Afirmaciones públicas

| Para decir… | Hace falta |
|---|---|
| "Proveedor OpenID Connect" | Los ejemplos de integración verdes: se cumple |
| "Pasa la suite de conformidad OIDC, perfil X" | Que pase, con informe y versión: hoy no pasa ([P-05](06-decisiones.md#pendientes-del-propietario)) |
| "OpenID Certified" | Certificación formal de la OpenID Foundation; no planificada |
| "Listo para producción" | Requisitos de 1.0 |
| "Compatible con MCP" | T6-08, indicando la versión |
| "Compatible con A2A" | T7-04, indicando el subconjunto |
| "Seguro", "enterprise-ready", "soporte completo" | No se usan; se describe el control concreto |
| "En segundos" | M2 publicado, aclarando que excluye la descarga |
