# Estado de KronIAM

**Última actualización:** 2026-12-21 · **Commit de partida:** `9443bb166670fa20db97075c52f9b5e13b50a419`

## Dónde estamos

- E0 (inventario y diseño): **hecha**, pendiente de que el propietario la revise.
- Producto: se instala desde el navegador o la terminal, se entra con contraseña y se ve el estado de la instancia en la consola. El acceso de administrador se recupera con `kroniam recover`. Hay una imagen de desarrollo en Docker Hub, `blandskron/kroniam:0.3.0.dev1`. Se copia y se restaura cifrada en SQLite, y con una guía en PostgreSQL. Los permisos y el aislamiento entre organizaciones se deciden en el servidor. El propietario da de alta, suspende y da de baja a personas y reparte roles desde la consola. Cada persona gestiona su nombre, su contraseña y sus sesiones. La auditoría se consulta en la consola y por una API de solo lectura. **E2 está completa.** Una aplicación registrada puede usar KronIAM como inicio de sesión con OpenID Connect, código y PKCE, y la persona da y retira su permiso. La aplicación recibe sus roles, renueva y revoca tokens, valida los de su API por introspección y cierra la sesión de KronIAM al salir. Se registra desde la consola, con sus clientes web, frontend o API y sus roles, o desde la terminal con un manifiesto repetible. Otros contenedores la alcanzan por una dirección interna sin cambiar el issuer. Hay cuatro ejemplos de integración probados sobre la imagen (Django, FastAPI, frontend y Node) y un Compose de producción con TLS. La plataforma crea y suspende organizaciones, y cada una tiene administradores y grupos propios que no ven las demás.
- Referencias: retiradas del árbol; siguen en el commit `9443bb1`.
- Siguiente: el **bloque 23** ([roadmap](13-roadmap.md#bloques-hasta-la-versión-10)). Hechos el 15, con la [conformidad OIDC](conformidad/README.md) publicada con sus fallos, casi todos por PKCE obligatorio, que espera a [P-05](06-decisiones.md#pendientes-del-propietario), y el 22, la firma y las piezas de interfaz.
- Hechos en paquetes: los bloques 14 y 16 con el Compose con TLS de T3-11, y el bloque 17 con la licencia. Versión: `0.3.0.dev2`, que KronDocs usa para integrar.
- En curso: la [evolución visual](19-evolucion-visual.md) (E9). Hecho el bloque 22; quedan el 23 y el 24.
- `0.3.0.dev1`, publicada el 2026-12-21 desde el commit `82409c6`, cierra los bloques 11 a 13 ([versiones](13-roadmap.md#versiones-de-la-imagen)). Frente a `0.1.0.dev1` (commit `df85c31`), añade Personas, la cuenta personal, la auditoría, la API y el inicio de sesión OIDC para otras aplicaciones, con su registro desde la consola y la terminal y la dirección interna.

## Tablero

| Ciclo | Tareas | Estado |
|---|---|---|
| C5 | T1-16 | Falta la prueba con 3 personas |

## Cómo retomar

1. Leer [AGENTS.md](../AGENTS.md) y este archivo.
2. Tomar el primer bloque pendiente del [roadmap](13-roadmap.md). **Uno solo**, salvo que el propietario pida un paquete de bloques independientes.
3. Leer sus fichas y los documentos que enlaza.
4. Confirmar versiones de dependencias: los datos de este plan son del 2026-12-20.
5. Implementar con pruebas, en ambos motores cuando afecte a datos.
6. Retirar las fichas del backlog, añadir una fila a [Hecho](#hecho) con la evidencia y actualizar el tablero.
7. Si un hecho contradice el plan, cambiar el documento y la decisión afectada, no solo el código.

## Hechos, hipótesis y decisiones

| Tipo | Contenido |
|---|---|
| **Hechos** | Lo que figura en [Hecho](#hecho), con su prueba |
| **Hipótesis** | Objetivo de tiempo M4; TOTP cifrado en allauth; compatibilidad real con Agnara |
| **Decisiones** | [ADR-01 a ADR-21](06-decisiones.md) |

## No verificado

- M4: que otra persona instale con la guía, y cuánto tarda.
- La interfaz con un lector de pantalla y en Firefox o Safari.
- Productos comparados: solo documentación, sin instalarlos.
- Uso real de la clave de Identity Bridge.
- Los cambios de la CI de este paquete: el almacén de containerd en los equipos de GitHub, el trabajo `arm64` ya obligatorio y los artefactos de imagen. No se han ejecutado todavía.
- `publish_image.py` contra un registro real: solo se ha probado con las órdenes simuladas.
- M5 con una persona que siga la guía de integración. El recorrido automático tarda entre 11 y 15 s.
- La salida pedida con `POST`: hoy solo se admite `GET`. El plan básico de conformidad no la prueba. La salida desde la aplicación ya se prueba en Chrome, con el ejemplo de Django.

## Decisiones del propietario

P-02 a P-04, en [decisiones](06-decisiones.md#pendientes-del-propietario). Ninguna bloquea lo que queda. La licencia es Apache-2.0 ([ADR-22](06-decisiones.md#adr-22)).

## Hecho

Las pruebas se ejecutan en Windows con SQLite y PostgreSQL 18.3. La CI añade Linux y PostgreSQL 19.

| Tarea | Resultado | Commit | CI |
|---|---|---|---|
| E0 | Planificación | `fa455ae` | — |
| T1-01 | Esqueleto, reglas de dependencias, bloqueo con hashes | `0891c29` | [Verde](https://github.com/Blandskron/KronIAM/actions/runs/50706033169) |
| T1-02 | Configuración validada, registros JSON y salud | `fa20028` | [Verde](https://github.com/Blandskron/KronIAM/actions/runs/50708474518) |
| T1-04 | Usuario, organización, membresía, rol y asignación | `d2c0d40` | La misma |
| T1-03 | Claves de instancia y cifrado con rotación | `2ef276f` | La misma |
| T1-05 | Auditoría de solo inserción; módulos en la raíz | `0b0d00a` | [Verde](https://github.com/Blandskron/KronIAM/actions/runs/50710041227) |
| T1-06 | Límite de intentos: de 50 simultáneos pasan 10, con hilos y con procesos | `90c56e5` | La siguiente |
| T1-07, T1-08 | Inicialización atómica: de 20 intentos en 4 procesos se crea un propietario; `setup-code` y `create-owner` | `0ee6f8d` | La siguiente |
| T1-09, T1-10, T1-11, T1-17 | Acceso, asistente, consola, Django Admin de solo lectura y recuperación; recorrido en Chrome solo con teclado y sin errores de axe | `e050aae` | [Verde](https://github.com/Blandskron/KronIAM/actions/runs/50719457687) |
| T1-12, T1-13, T1-15 | Imagen sin privilegios y de solo lectura; control de capas, SBOM y vulnerabilidades; los puertos 8000, 8080 y 9123 con el mismo artefacto | `e1b2872` | [Imagen verde](https://github.com/Blandskron/KronIAM/actions/runs/50723407116) en `amd64` y `arm64` |
| T1-14 | Copia cifrada con el servidor en marcha, comprobación y restauración en vacío; guía de PostgreSQL seguida de principio a fin por una prueba | `3840035` | [Roja](https://github.com/Blandskron/KronIAM/actions/runs/50723407116): una prueba creaba en Linux una clave con permisos abiertos. Corregida en T1-16 |
| T1-16, sin las personas | Guías de E1 seguidas en Chrome con sus órdenes literales, en SQLite y PostgreSQL; M2 p95 3,4 s y M3 p95 2,8 s | `26452fe` | [Verde](https://github.com/Blandskron/KronIAM/actions/runs/50727769003), con las guías y la corrección de T1-14 |
| T2-01, T2-07, T2-09 | Catálogo de permisos y una sola decisión, que deniega por defecto; toda consulta de datos de una organización exige decir cuál; las rutas sin clasificar rompen la suite | `fb9a07d` | La siguiente |
| T2-02, T2-03, T2-04 | Alta con enlace de un uso, suspensión, baja y roles desde la consola, en Chrome solo con teclado; con seis procesos a la vez siempre queda un propietario, y sin el turno la prueba falla | `1e4c192` | La siguiente |
| T2-05, T2-06 | Sesiones visibles y revocables, cuenta personal y contraseña de nuevo antes de lo sensible, sin perder lo enviado; en Chrome solo con teclado | `1da15bc` | La siguiente |
| T2-08, T2-10 | Auditoría con filtros, conservación y `maintenance run`; API v1 con cada respuesta comprobada contra su esquema, y Swagger UI y ReDoc locales en Chrome sin infringir la CSP | `df85c31` | [Verde](https://github.com/Blandskron/KronIAM/actions/runs/50866599752), con PostgreSQL 18 y 19, Django 6 y la imagen en `amd64` y `arm64` |
| T3-01 | Prueba de DOT: 56 casos en SQLite, PostgreSQL y Django 6. [ADR-03](06-decisiones.md#adr-03) confirmada. Sin cambios en el producto | `b119fae` | Pendiente |
| T3-02, T3-03, T3-04 | Aplicaciones con retornos exactos y secreto con hash; código con PKCE y consentimiento, en Chrome solo con teclado y sin infringir la CSP; de cuatro canjes simultáneos vale uno; la clave de firma rota con el servidor en marcha y los ID Token vigentes siguen valiendo ([test_oidc.py](../tests/test_oidc.py), [test_applications.py](../tests/test_applications.py)) | `b024c41` | Pendiente |
| T3-05, T3-06, T3-10 | Roles de aplicación por organización, con caducidad y sin dar poder en KronIAM; audiencia limitada a la propia aplicación; renovación con rotación, en la que reutilizar revoca la familia y de cuatro simultáneas vale una; repetir un código revoca lo emitido; revocación e introspección según el contrato, a unos 15 ms; suspender revoca y reactivar no devuelve; salida que siempre pregunta y solo vuelve a un retorno registrado ([test_tokens.py](../tests/test_tokens.py)) | `23b3967` | Pendiente |
| T3-07, T3-12, T3-13 | Aplicaciones en la consola: registro de clientes web, frontend o API, issuer, descubrimiento y retornos con copia, secreto visible una vez tras la contraseña reciente, roles y concesiones con caducidad ([test_console_applications.py](../tests/test_console_applications.py), recorrido con teclado en [test_browser.py](../tests/test_browser.py)). `register-application` aplica un manifiesto TOML sin secretos, repetible, que dice qué cambió y solo retira con `--prune`; secreto leído de archivo o escrito una vez con permisos 600; auditado con `actor=cli` ([test_manifest.py](../tests/test_manifest.py)). `create-owner` sale con 3 si ya está inicializada, o 0 con `--exists-ok`. `KRONIAM_INTERNAL_URL`: por ella solo responden los extremos entre servidores, con el mismo issuer, y lo demás da 400 ([test_internal.py](../tests/test_internal.py)). Probado en SQLite, PostgreSQL 18 y sobre la imagen `0.3.0.dev1` local, con redes Docker separadas para navegadores y servidores ([test_image.py](../tests/test_image.py)) | `82409c6` | Pendiente |
| T3-08, T3-09 | Cuatro ejemplos en [examples/](../examples), seguidos en Chrome contra la imagen ([test_examples.py](../tests/test_examples.py)): Django con Authlib dentro y fuera de un contenedor, este solo por la dirección interna; FastAPI por introspección, donde el token de una aplicación es inactivo en la API de otra; un frontend que canjea su código desde otro origen; Node con openid-client. CORS en `token` y `revoke` solo para el origen de un retorno de un frontend, también en los errores ([ADR-20](06-decisiones.md#adr-20), [test_tokens.py](../tests/test_tokens.py)). M5 automático, de la consola al nombre: entre 11 y 15 s. [Guía](guias/integrar.md) | `e1166f3` | Pendiente |
| T3-14 | [publish_image.py](../deploy/publish_image.py) publica el índice `amd64` y `arm64` con lo que probó la CI del commit, cada imagen con su SBOM adjunto, y solo tras escribir la etiqueta; sin terminal o con el árbol cambiado, no publica ([test_publish.py](../tests/test_publish.py), con las órdenes simuladas). Metadatos OCI de versión, commit, fecha y licencia. La CI guarda la imagen probada de cada arquitectura y `arm64` pasa a ser obligatoria | `e1166f3` | Pendiente |
| T3-11 | [Compose de producción](../deploy/production/compose.yaml) con PostgreSQL, KronIAM de solo lectura y sin puertos, y Caddy con TLS: certificado válido para el dominio, HTTP a HTTPS, cookies `Secure` y perfil de producción ([test_production.py](../tests/test_production.py)). [Guía](guias/produccion.md). [Conformidad OIDC](conformidad/README.md) publicada con sus fallos: 2 pasan, 30 fallan (27 por PKCE, [P-05](06-decisiones.md#pendientes-del-propietario)), 3 omitidas; [run.py](../tests/conformance/run.py) la repite. Corrigió la autorización por `POST` y la recarga al salir del sitio ([test_oidc.py](../tests/test_oidc.py)) | `e1166f3`, `a755823` | Pendiente |
| T5-01, T5-03, T5-04 | Organizaciones: crearlas no mueve filas; suspenderlas corta en el acto roles, aplicaciones y tokens. Grupos con roles de organización y de aplicación: salir del grupo los retira en la petición siguiente. Administrador de organización sin acceso a la plataforma ni a otra organización; el último propietario, directo o por un grupo, está protegido. Consola con selector y solo los apartados permitidos ([test_organizations.py](../tests/test_organizations.py), [ADR-21](06-decisiones.md#adr-21), [guía](guias/organizaciones.md)) | `e1166f3` | Pendiente |
| T5-07 | La persona elige la organización al entrar, entre las que sirven, y queda en el código, en cada token y en su renovación; ID Token, `userinfo` e introspección dicen `organization` y los roles son los de ella. Salir de ella, suspenderla o dejar de usar la aplicación inactiva solo sus tokens. Lo emitido antes se une al migrar ([test_organizations.py](../tests/test_organizations.py), [ADR-23](06-decisiones.md#adr-23)) | `0a0ee59` | Pendiente |
| T5-08 | Directorio de miembros para aplicaciones: credenciales de cliente solo para un cliente API, sin alcances y con la audiencia de KronIAM; cada organización da `kroniam:members:read` en su consola, y se pierde al dejar de usarla; sin permiso 403, otra organización 404; también por la dirección interna ([test_directory.py](../tests/test_directory.py), [ADR-23](06-decisiones.md#adr-23)) | `0a0ee59` | Pendiente |
| T5-06 | Batería de aislamiento: quien administra una organización prueba cada ruta con lo de otra, también mezclando la suya en la ruta, y no recibe datos ni cambia una fila; el selector no abre otra organización; los tokens de una no sirven en la otra ([test_crossing.py](../tests/test_crossing.py)) | `0a0ee59` | Pendiente |
| P-01 | Licencia Apache-2.0, sin garantías; cada instalación pone las credenciales de sus proveedores ([LICENSE](../LICENSE), [NOTICE](../NOTICE), [ADR-22](06-decisiones.md#adr-22)) | `0a0ee59` | — |
| T9-01 | Firma «KronIAM by» con el logotipo de BLANDSKRON en el pie: los archivos entregados, con su hash y su aviso de marca, en una carpeta y una plantilla; la variante del tema elegido o del sistema, sin parpadeo, con su proporción y sin teñir; una sola mención al lector de pantalla. Sin icono de pestaña hasta el original vectorial ([test_pieces.py](../tests/test_pieces.py), [signature.html](../core/templates/brand/signature.html), P-04) | Este | Pendiente |
| T9-02 | Piezas `{% ui %}`: botón, campo, aviso, estado, tabla, lista vacía, paginación, cabecera, tarjeta y confirmación; una prueba impide clases `k-*` nuevas fuera de ellas y lista las 32 pantallas pendientes. [update_kds.py](../deploy/update_kds.py) rehace la copia de KDS desde npm con su integridad SHA-512 y sin Node; con el paquete `0.1.0-alpha.1` reproduce la copia actual byte a byte ([test_pieces.py](../tests/test_pieces.py), [test_update_kds.py](../tests/test_update_kds.py)) | Este | Pendiente |
