# Estado de KronIAM

**Última actualización:** 2027-01-01. El detalle de cada cambio está en el historial de Git; aquí queda lo que existe y qué lo prueba. Lo que falta, en el [roadmap](13-roadmap.md).

- **Producto:** proveedor de identidad y acceso autohospedable. Se usa con sus páginas, por OpenID Connect; con las de otro, por su API; o sin nadie delante, para servicios y agentes ([ADR-31](06-decisiones.md#adr-31)). **Completo para integrarlo.**
- **Versión estable:** `1.1.0`, del 2026-12-24. **No lleva las correcciones de seguridad** ni lo nuevo que está [sin publicar](../CHANGELOG.md#sin-publicar).
- **Fase:** los fallos primero, lo publicado no se rompe ([ADR-30](06-decisiones.md#adr-30)) y lo nuevo sigue el orden del [roadmap](13-roadmap.md).

## Hecho

La CI ejecuta la suite, en cada cambio y cada lunes, en Linux con SQLite, PostgreSQL 18 y 19 y, sin bloquear, Django 6; repite los recorridos en Firefox y WebKit y compara las capturas; construye y prueba la imagen en `amd64` y `arm64`. En Windows se prueba con SQLite y PostgreSQL 18.

| Área | Qué funciona | Prueba |
|---|---|---|
| Base | Dependencias entre módulos, configuración validada, registros JSON sin secretos ni correos y con la traza de quien llama, salud, claves de instancia y cifrado con rotación | [test_architecture.py](../tests/test_architecture.py), [test_config.py](../tests/test_config.py), [test_logs.py](../tests/test_logs.py), [test_http.py](../tests/test_http.py), [test_keys.py](../tests/test_keys.py) |
| Arranque y recuperación | Un solo propietario aunque haya 20 intentos en 4 procesos; portada, enlace del arranque local, `setup-code`, `create-owner` y `recover` | [test_installation.py](../tests/test_installation.py), [test_setup_page.py](../tests/test_setup_page.py), [test_recovery.py](../tests/test_recovery.py) |
| Límites de intentos | De 50 simultáneos pasan 10, con hilos y con procesos | [test_limits.py](../tests/test_limits.py) |
| Copia | Cifrada con el servidor en marcha, comprobación y restauración en vacío; guía de PostgreSQL | [test_backup.py](../tests/test_backup.py), [test_guides.py](../tests/test_guides.py) |
| Permisos | Una sola decisión que deniega por defecto; una ruta sin clasificar rompe la suite; nadie da ni quita más de lo que tiene, tampoco por un grupo; lo denegado queda en la auditoría | [test_authorization.py](../tests/test_authorization.py), [test_contract.py](../tests/test_contract.py), [test_organizations.py](../tests/test_organizations.py), [test_denials.py](../tests/test_denials.py) |
| Personas y cuenta | Alta con enlace de un uso, suspensión, baja y roles; siempre queda un propietario; sesiones revocables y contraseña reciente antes de lo sensible; otra contraseña cierra lo demás y avisa | [test_people.py](../tests/test_people.py), [test_account.py](../tests/test_account.py) |
| Auditoría y mantenimiento | Filtros y plazo de conservación; el servidor borra lo caducado una vez al día, solo uno de sus procesos, y lo reintenta si falla | [test_audit.py](../tests/test_audit.py), [test_auditing.py](../tests/test_auditing.py) |
| API de acceso y cuenta | Entrar de todas las formas, con segundo factor; crear la cuenta, recuperarla y aceptar una invitación; todo lo de la cuenta personal. Mismos límites, mensajes y confirmaciones que las páginas | [test_api_access.py](../tests/test_api_access.py), [test_api_account.py](../tests/test_api_account.py) |
| API de administración | Personas, organizaciones, miembros, grupos, aplicaciones, clientes, permisos, roles, capacidades y auditoría; nada de otra organización | [test_api_admin.py](../tests/test_api_admin.py), [test_crossing.py](../tests/test_crossing.py) |
| Páginas y API a la par | Una página que haga algo que la API no puede, o al revés, rompe la suite | [test_parity.py](../tests/test_parity.py) |
| Esquema de la API | OpenAPI 3.1 con ejemplos, errores, permisos y efecto de cada operación; cada respuesta se compara con él; Swagger UI y ReDoc locales | [test_openapi.py](../tests/test_openapi.py), [test_api.py](../tests/test_api.py) |
| Datos mal formados | Cada operación de la API y cada extremo de OAuth reciben lo que nadie debería enviar: ninguno falla por dentro y todos responden lo documentado | [test_malformed.py](../tests/test_malformed.py) |
| Front propio | Un ejemplo entero en Chrome con KronIAM sin ningún puerto publicado, detrás de Caddy y de nginx, y en producción con TLS: entrar, crear la cuenta, recuperar, segundo factor, grupos, permisos y roles; [guía](guias/front.md) | [test_own_front.py](../tests/test_own_front.py), [test_examples.py](../tests/test_examples.py), [test_production.py](../tests/test_production.py) |
| OpenID Connect | Código con PKCE, consentimiento, renovación con rotación, aviso en la auditoría si un código o una renovación vuelve, revocación, introspección con cuándo y cómo se entró, salida y rotación de la clave de firma en marcha | [test_oidc.py](../tests/test_oidc.py), [test_tokens.py](../tests/test_tokens.py), [conformidad](#conformidad-openid-connect) |
| Aplicaciones | Registro en la consola, por la API o con un manifiesto repetible; permisos propios repartidos en roles, roles con caducidad, dirección interna | [test_applications.py](../tests/test_applications.py), [test_console_applications.py](../tests/test_console_applications.py), [test_manifest.py](../tests/test_manifest.py), [test_internal.py](../tests/test_internal.py) |
| Servicios y agentes | Identidad propia para la API de una aplicación, con roles, caducidad y responsable; cambiar el secreto o desactivar anula lo emitido; un agente se desactiva sin su responsable; en la consola y en el manifiesto | [test_machines.py](../tests/test_machines.py) |
| Recursos | Forma canónica sin cambiar los ya registrados; `resource` obligatorio para un servidor MCP; metadatos RFC 9728 de la API | [test_resources.py](../tests/test_resources.py) |
| Aplicaciones propias | Quien entra ve el nombre de la aplicación, sin KronIAM ni permiso; vuelve a ella al recuperar la contraseña y al salir; solo las marca quien gestiona toda la plataforma | [test_own_applications.py](../tests/test_own_applications.py) |
| Organizaciones | Grupos, administración delegada, organización elegida en el token y directorio de miembros; ninguna ruta deja ver ni cambiar lo de otra | [test_organizations.py](../tests/test_organizations.py), [test_directory.py](../tests/test_directory.py), [test_crossing.py](../tests/test_crossing.py), [test_isolation.py](../tests/test_isolation.py) |
| Invitaciones | Un uso, 7 días y solo para ese correo, con cuenta o creándola; por correo o con enlace copiado; anular, repetir y desactivar las invalida; de otra organización no se ven | [test_invitations.py](../tests/test_invitations.py), [test_crossing.py](../tests/test_crossing.py), [test_browser.py](../tests/test_browser.py) |
| Políticas por organización | Segundo factor y antigüedad del acceso; en la consola, al entrar en una aplicación y en los tokens ya emitidos; nunca relajan la instancia | [test_policies.py](../tests/test_policies.py) |
| Integración | Cinco ejemplos seguidos en Chrome contra la imagen: Django, FastAPI, frontend, Node y front propio | [test_examples.py](../tests/test_examples.py) |
| Desde el código | Sin la imagen publicada: Compose que la construye, `kroniam local` en Windows y Linux y `serve` en Linux; [guía](guias/instalar.md#desde-el-código) | [test_source.py](../tests/test_source.py) |
| Añadirlo con un agente | [Guía](guias/agente.md) y [archivos](../deploy/local) que instalan, registran la aplicación y escriben su configuración con una orden, en `sh` y PowerShell; repetible y sin contraseñas de serie | [test_local_kit.py](../tests/test_local_kit.py) |
| Documentación | Todo enlace y apartado existe | [test_docs.py](../tests/test_docs.py) |
| Capacidades y correo | Siete estados calculados, prueba antes de activar, vuelta a lo último que funcionó, dependencias, secretos cifrados y precedencia del despliegue; SMTP con STARTTLS o TLS y prueba a quien la pide | [test_capabilities.py](../tests/test_capabilities.py), [test_browser.py](../tests/test_browser.py) |
| Capacidades con una orden | `config apply` con un archivo sin secretos: repetible, prueba antes de guardar, todo o nada; lo que falta se conserva y se avisa. Los proveedores externos quedan pendientes de una persona | [test_config_apply.py](../tests/test_config_apply.py) |
| Alta directa | `prompt=create` abre «Crear una cuenta» y vuelve a la aplicación; solo existe con el registro abierto; con una sesión dice con qué cuenta se entra | [test_direct_signup.py](../tests/test_direct_signup.py) |
| Secreto sin corte | Al renovar el secreto de un cliente, el anterior puede valer hasta 24 horas; nunca más de dos, y se anula cuando se quiera. Probado al canjear, renovar e introspeccionar | [test_machines.py](../tests/test_machines.py), [test_manifest.py](../tests/test_manifest.py), [test_console_applications.py](../tests/test_console_applications.py) |
| Cambio de correo | Se demuestra el nuevo, se avisa al anterior, el `sub` no cambia y se cierran las demás sesiones; no dice si el nuevo ya tiene cuenta | [test_email_access.py](../tests/test_email_access.py) |
| Acceso por correo | Recuperación, verificación, registro abierto y código; misma respuesta y mismo trabajo haya o no cuenta, un solo uso también a la vez, límites por dirección, cliente e instancia; quien demuestra por primera vez un correo retira lo que otro dejara para entrar; desactivado no existe | [test_email_access.py](../tests/test_email_access.py), [test_browser.py](../tests/test_browser.py) |
| Segundo factor y bloqueo | TOTP y códigos de recuperación de un solo uso, también en procesos simultáneos; obligatorio sin dejar fuera a nadie; `amr` y `acr` en el ID Token; perderlo revoca sesiones y tokens; siempre queda un propietario que puede entrar; `auth restore-local` | [test_second_factor.py](../tests/test_second_factor.py), [test_browser.py](../tests/test_browser.py) |
| Proveedores externos | Google, Microsoft, GitHub y OpenID Connect: asistente con prueba que no crea nada; se identifica por emisor y `sub`, y un correo que coincide nunca vincula; cuenta nueva solo con registro abierto y un correo del que responda el proveedor | [test_social_access.py](../tests/test_social_access.py), [test_providers.py](../tests/test_providers.py) |
| Peticiones salientes | Descubrimiento solo por HTTPS y a direcciones públicas, también si cambia el DNS; las privadas, por nombre desde el despliegue | [test_outbound.py](../tests/test_outbound.py) |
| Passkeys | Crear, entrar y retirar, con verificación de la persona y contador; valen por dos factores; aviso si la URL no lo permite. Recorrido en Chrome y Edge con su dispositivo virtual | [test_passkeys.py](../tests/test_passkeys.py), [test_browser.py](../tests/test_browser.py) |
| Importación | `import-users`: ensayo, todo o nada, repetible, conflictos juntos y correspondencia de identificadores | [test_importing.py](../tests/test_importing.py) |
| Paso a PostgreSQL y actualización | `database from-sqlite` compara cada fila y no toca el original; desde `0.3.0.dev1` y desde la `1.1.0` siguen la sesión, el `sub`, los secretos, los permisos y las claves | [test_moving.py](../tests/test_moving.py), [test_upgrade.py](../tests/test_upgrade.py) |
| Datos propios | Descargarlos en JSON y borrar la cuenta, sin ver nada de otra persona; la auditoría queda con un identificador; el último propietario no puede | [test_personal_data.py](../tests/test_personal_data.py) |
| Imagen y producción | Sin privilegios y de solo lectura; SBOM y vulnerabilidades; Compose con PostgreSQL y TLS, y la administración limitada a una red; publicación de lo que probó la CI | [test_image.py](../tests/test_image.py), [test_production.py](../tests/test_production.py), [test_publish.py](../tests/test_publish.py), [test_dockerhub.py](../tests/test_dockerhub.py) |
| Interfaz | Recorridos en Chrome, Firefox y WebKit solo con teclado y sin errores de axe; 38 pantallas contra su captura, y todas las de dentro al 400 %, con contraste forzado y sin movimiento; firma de marca, todas las pantallas con las piezas, un solo tema también en Django Admin y Swagger UI, navegación según permisos y confirmación de lo irreversible; copia de KDS repetible | [test_browser.py](../tests/test_browser.py), [test_screens.py](../tests/test_screens.py), [test_console.py](../tests/test_console.py), [test_pieces.py](../tests/test_pieces.py), [test_update_kds.py](../tests/test_update_kds.py) |

## Uso real

Comprobado en sus repositorios el 2026-12-31. Ninguno ha encontrado un defecto de KronIAM que le impida integrarse.

| Aplicación | Qué usa | Estado |
|---|---|---|
| KronDocs | Entrada, renovación, introspección, salida, directorio e importación, con la 1.0.0 | KronIAM es su única identidad; retiró la propia |
| KronFlow | Entrada con segundo factor, introspección y manifiesto, con la 1.1.0 | Desde su 3.0.0 es la única forma de entrar. Pidió `auth_time` y `acr` en la introspección, que ya están; espera los avisos de salida ([O-03](13-roadmap.md#operación)) |
| KronLearn | Entrada como aplicación propia, registro, recuperación, introspección y once cuentas de servicio, con la 1.1.0 | Funciona en su equipo; le falta ponerlo en producción con TLS |
| KronRAG | Introspección, para saber quién pregunta | Su prueba con KronIAM real pasó con la 1.0.1 |
| KronMCP | OAuth con KronIAM, opcional | Hecho y probado con respuestas simuladas; espera el canje de tokens ([A-03](13-roadmap.md#agentes)) |

## No verificado

- KronIAM desde el código, sin Docker, en macOS.
- M4: que otra persona instale con la guía, y cuánto tarda. M5, con una persona que siga la guía de integración; el recorrido automático tarda entre 11 y 15 s.
- La interfaz con un lector de pantalla y en el Safari de Apple: el WebKit de Playwright no es el mismo.
- La latencia de la introspección de extremo a extremo, con red y TLS.
- Google, Microsoft y GitHub reales: las pruebas los simulan.
- Passkeys con un dispositivo físico, y en Firefox o Safari: Chrome y Edge comparten motor.
- El correo con un proveedor real: las pruebas usan un servidor simulado.
- Un cliente MCP real. KronMCP prueba su OAuth contra un KronIAM real, pero solo si se le pide, y aquí no se ha repetido.
- Un front propio en Firefox o Safari: el recorrido se hace en Chrome.
- La seguridad, por alguien ajeno al proyecto.
- Uso real de la clave de Identity Bridge ([seguridad](08-seguridad.md#clave-comprometida-de-las-referencias)).

## Matriz de compatibilidad

| Componente | Probado | Sin probar |
|---|---|---|
| Python | 3.14, en Windows y Linux | |
| Django | 5.2.20 y, sin bloquear, 6.1 | 6.2 LTS, que sale en abril de 2027 |
| PostgreSQL | 18 y 19 en la CI; 18 en Windows | |
| SQLite | La de la imagen, 3.46.1 | |
| Arquitectura | `linux/amd64` y `linux/arm64`, cada una en su equipo de la CI; las guías en Chrome, solo en `amd64` | |
| DOT y allauth | 3.4.2 y 65.23.4, en ambos motores | |
| Navegadores | Chrome, y los Firefox y WebKit de Playwright; passkeys, solo en Chrome y Edge | Safari de Apple |
| MCP | Los metadatos y la audiencia que pide | Un cliente MCP real |

## Conformidad OpenID Connect

**Pasar la suite no es estar certificado**: la certificación la concede la OpenID Foundation, y KronIAM no la ha pedido.

El 2026-12-22, con `0.3.0.dev2`, la suite `release-v5.3.5` y el plan `oidcc-basic-certification-test-plan`, sobre el Compose de producción: **2 módulos pasan, 30 fallan y 3 se omiten**. Se repite con [run.py](../tests/conformance/run.py).

| Módulos | Resultado | Motivo |
|---|---|---|
| `oidcc-ensure-request-with-valid-pkce-succeeds`, `oidcc-response-type-missing` | Pasan | |
| 28 | Fallan | El plan no envía PKCE y KronIAM lo exige a todos. Se mantiene ([ADR-30](06-decisiones.md#adr-30)) |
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

## Afirmaciones públicas

| Para decir… | Hace falta |
|---|---|
| «Proveedor OpenID Connect» | Los ejemplos de integración verdes: se cumple |
| «Pasa la suite de conformidad» | Que pase, con informe y versión: hoy no pasa |
| «OpenID Certified» | La certificación formal, no planificada |
| «Compatible con MCP» o «con A2A» | Probarlo con un cliente real, con la versión y el subconjunto: hoy no |
| «En segundos» | M2, aclarando que excluye la descarga |
| «Seguro», «enterprise-ready», «soporte completo» | No se usan; se describe el control concreto |
