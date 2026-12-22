# Estado de KronIAM

**Última actualización:** 2026-12-22. El detalle de cada tarea terminada está en el historial de Git; aquí queda lo que existe y qué lo prueba.

## Dónde estamos

- **Producto:** proveedor OpenID Connect autohospedable, con consola, cuenta personal, organizaciones, grupos, auditoría y API de solo lectura. E1, E2, E3 y la primera parte de E5 están hechas, salvo la prueba con personas (T1-16).
- **Versión:** `0.5.0.dev2`. Las publicadas están en [imagen](09-imagen-y-operacion.md#versiones-publicadas).
- **Sin publicar:** el paquete C, con segundo factor, Google y prevención de bloqueo.
- **Siguiente:** el **paquete D**, otros proveedores, passkeys e importación ([roadmap](13-roadmap.md#paquetes-hasta-la-versión-10)).
- **Del propietario:** T1-16, que necesita a 3 personas, y las decisiones P-02 a P-05 ([decisiones](06-decisiones.md#pendientes-del-propietario)). Comprobar Google con el real necesita un proyecto de Google Cloud del propietario.

## Cómo retomar

1. Leer [AGENTS.md](../AGENTS.md) y este archivo.
2. Tomar el primer paquete pendiente del [roadmap](13-roadmap.md). **Uno solo.**
3. Leer sus fichas y los documentos que enlaza.
4. Confirmar versiones de dependencias: los datos externos de este plan son del 2026-12-20.
5. Implementar con pruebas, en ambos motores cuando afecte a datos.
6. Retirar las fichas del roadmap y reflejar lo nuevo en [Hecho](#hecho), con su prueba.
7. Si un hecho contradice el plan, cambiar el documento y la decisión afectada, no solo el código.

## Hecho

La CI ejecuta la suite en Linux con SQLite, PostgreSQL 18 y 19 y, sin bloquear, Django 6; construye y prueba la imagen en `amd64` y `arm64`. En Windows se prueba con SQLite y PostgreSQL 18.

| Área | Qué funciona | Prueba |
|---|---|---|
| Base | Dependencias entre módulos, configuración validada, registros JSON, salud, claves de instancia y cifrado con rotación | [test_architecture.py](../tests/test_architecture.py), [test_config.py](../tests/test_config.py), [test_logs.py](../tests/test_logs.py), [test_keys.py](../tests/test_keys.py) |
| Arranque y recuperación | Un solo propietario aunque haya 20 intentos en 4 procesos; asistente, `setup-code`, `create-owner` y `recover` | [test_installation.py](../tests/test_installation.py), [test_setup_page.py](../tests/test_setup_page.py), [test_recovery.py](../tests/test_recovery.py) |
| Límites de intentos | De 50 simultáneos pasan 10, con hilos y con procesos | [test_limits.py](../tests/test_limits.py) |
| Copia | Cifrada con el servidor en marcha, comprobación y restauración en vacío; guía de PostgreSQL | [test_backup.py](../tests/test_backup.py), [test_guides.py](../tests/test_guides.py) |
| Permisos | Una sola decisión que deniega por defecto; una ruta sin clasificar rompe la suite | [test_authorization.py](../tests/test_authorization.py), [test_contract.py](../tests/test_contract.py) |
| Personas y cuenta | Alta con enlace de un uso, suspensión, baja y roles; siempre queda un propietario; sesiones revocables y contraseña reciente antes de lo sensible | [test_people.py](../tests/test_people.py), [test_account.py](../tests/test_account.py) |
| Auditoría y API | Filtros, conservación y `maintenance run`; cada respuesta contra su esquema; Swagger UI y ReDoc locales | [test_audit.py](../tests/test_audit.py), [test_auditing.py](../tests/test_auditing.py), [test_api.py](../tests/test_api.py) |
| OpenID Connect | Código con PKCE, consentimiento, renovación con rotación, revocación, introspección, salida y rotación de la clave de firma en marcha | [test_oidc.py](../tests/test_oidc.py), [test_tokens.py](../tests/test_tokens.py), [conformidad](conformidad/README.md) |
| Aplicaciones | Registro en la consola o con un manifiesto repetible, roles con caducidad, dirección interna | [test_applications.py](../tests/test_applications.py), [test_console_applications.py](../tests/test_console_applications.py), [test_manifest.py](../tests/test_manifest.py), [test_internal.py](../tests/test_internal.py) |
| Organizaciones | Grupos, administración delegada, organización elegida en el token y directorio de miembros; ninguna ruta deja ver ni cambiar lo de otra | [test_organizations.py](../tests/test_organizations.py), [test_directory.py](../tests/test_directory.py), [test_crossing.py](../tests/test_crossing.py), [test_isolation.py](../tests/test_isolation.py) |
| Integración | Cuatro ejemplos seguidos en Chrome contra la imagen: Django, FastAPI, frontend y Node | [test_examples.py](../tests/test_examples.py) |
| Capacidades y correo | Siete estados calculados, prueba antes de activar, vuelta a lo último que funcionó, dependencias, secretos cifrados y precedencia del despliegue; SMTP con STARTTLS o TLS y prueba a quien la pide | [test_capabilities.py](../tests/test_capabilities.py), [test_browser.py](../tests/test_browser.py) |
| Acceso por correo | Recuperación, verificación, registro abierto y código; misma respuesta y mismo trabajo haya o no cuenta, un solo uso también a la vez, límites por dirección, cliente e instancia; desactivado no existe | [test_email_access.py](../tests/test_email_access.py), [test_browser.py](../tests/test_browser.py) |
| Segundo factor y bloqueo | TOTP y códigos de recuperación de un solo uso, también en procesos simultáneos; obligatorio sin dejar fuera a nadie; `amr` y `acr` en el ID Token; perderlo revoca sesiones y tokens; siempre queda un propietario que puede entrar; `auth restore-local` | [test_second_factor.py](../tests/test_second_factor.py), [test_browser.py](../tests/test_browser.py) |
| Google | Asistente con prueba que no crea nada; se identifica por `sub` y un correo que coincide nunca vincula; cuenta nueva solo con registro abierto | [test_social_access.py](../tests/test_social_access.py) |
| Imagen y producción | Sin privilegios y de solo lectura; SBOM y vulnerabilidades; Compose con PostgreSQL y TLS; publicación de lo que probó la CI | [test_image.py](../tests/test_image.py), [test_production.py](../tests/test_production.py), [test_publish.py](../tests/test_publish.py) |
| Interfaz | Recorridos en Chrome solo con teclado y sin errores de axe; firma de marca, todas las pantallas con las piezas, un solo tema también en Django Admin y Swagger UI, navegación según permisos y confirmación de lo irreversible; copia de KDS repetible | [test_browser.py](../tests/test_browser.py), [test_console.py](../tests/test_console.py), [test_pieces.py](../tests/test_pieces.py), [test_update_kds.py](../tests/test_update_kds.py) |

## No verificado

- M4: que otra persona instale con la guía, y cuánto tarda. M5, con una persona que siga la guía de integración; el recorrido automático tarda entre 11 y 15 s.
- La interfaz con un lector de pantalla y en Firefox o Safari (T9-06).
- La latencia de la introspección de extremo a extremo, con red y TLS.
- La salida pedida con `POST`: hoy solo se admite `GET`. El plan básico de conformidad no la prueba.
- Google real: las pruebas usan uno simulado.
- El correo con un proveedor real: las pruebas usan un servidor simulado.
- La compatibilidad real con Agnara (T6-07).
- Uso real de la clave de Identity Bridge ([seguridad](08-seguridad.md#clave-comprometida-de-las-referencias)).
- Productos comparados: solo documentación, sin instalarlos.
