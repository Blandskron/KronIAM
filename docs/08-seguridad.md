# 08. Seguridad y límites de confianza

Estado: los controles de E1 a E3 y el aislamiento de E5 están implementados, con sus pruebas enlazadas en [ESTADO](ESTADO.md#hecho); los demás de E4 en adelante son `PROPUESTA`. Las pruebas de cada control están en [15](15-pruebas-y-compatibilidad.md).

## Límites de confianza

| Quién | Se confía en | No se confía en |
|---|---|---|
| Navegador | Nada sin sesión y CSRF | Cabeceras, campos ocultos, `next` |
| Proxy inverso | `X-Forwarded-*` **solo** si su IP está en `KRONIAM_TRUSTED_PROXIES` | Cualquier otro origen |
| Proveedor externo | Su `sub` firmado | Su correo como prueba de identidad local |
| Aplicación cliente | Sus credenciales, dentro de sus alcances | Que aplique bien los permisos: KronIAM no puede obligarla |
| Agente | Su credencial y delegación vigente | Lo que diga el modelo o el prompt |
| Operador del servidor | Control total | — |

La clave maestra y la base suelen estar en el mismo servidor. El cifrado protege frente a una **copia filtrada de la base**, no frente a quien controla la máquina o el volumen.

## Amenazas principales

| Amenaza | Control | Etapa |
|---|---|---|
| Un visitante toma la instalación | Código de instalación y estado atómico | E1 |
| Fuerza bruta y relleno de credenciales | Límite por cuenta y por IP, sin bloqueo permanente | E1 |
| Enumeración de cuentas | Mensajes y tiempos equivalentes | E1, E4 |
| Fijación o robo de sesión | Rotar al entrar y al elevar privilegio; cookie `HttpOnly`, `SameSite=Lax`, y en HTTPS `Secure` con prefijo `__Host-` | E1 |
| CSRF | Protección de Django en todo formulario y en la API con sesión | E1 |
| Clickjacking y scripts | `frame-ancestors 'none'`, CSP sin scripts en línea, activos locales | E1 |
| Dependencia comprometida | Hashes, SBOM, análisis en CI | E1 |
| Escalada | Regla de delegación y denegación por defecto | E2 |
| Cruce entre organizaciones | Consultas acotadas y pruebas cruzadas; responder 404, no 403 | E2, E5 |
| Robo de código OAuth | PKCE S256, retorno exacto, un solo uso | E3 |
| Confusión de emisor | `iss` en la respuesta | E3 |
| Robo de token de renovación | Rotación; reutilizar revoca la familia | E3 |
| Token usado en otra API | Audiencia obligatoria | E3 |
| Toma de cuenta por correo social | Regla de vinculación | E4 |
| SSRF por URL configurables | Solo HTTPS, bloqueo de redes privadas, límites de tamaño y tiempo, redirecciones no seguidas | E4 |

## Decisiones

**Contraseñas.** Argon2id con al menos 19 MiB, 2 iteraciones y paralelismo 1 ([OWASP](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html)). Mínimo de 15 caracteres mientras la contraseña sea el único factor, al menos 64 admitidos, sin reglas de composición ni caducidad periódica ([NIST SP 800-63B-4](https://pages.nist.gov/800-63-4/sp800-63b.html)), y lista local de contraseñas comunes. Se usan los parámetros de Django (100 MiB, 2 iteraciones, paralelismo 8): cada comprobación ocupa esa memoria, así que cada proceso hace dos a la vez como mucho ([hashers.py](../accounts/hashers.py)). Consultar un servicio externo de filtraciones será opcional.

**Sesiones.** En base de datos. Inactividad: 14 días en la cuenta. La consola y Django Admin piden otra vez la contraseña tras 30 minutos sin usarlos; usar la cuenta no cuenta como uso. Conceder o retirar roles, crear enlaces de contraseña y dar de baja la piden si han pasado 10 minutos desde que se escribió, y después continúan sin repetir la operación ([confirmation.py](../accounts/confirmation.py)). Confirmarla cambia el identificador de la sesión y comparte el límite de intentos del acceso.

**Registro de sesiones.** De cada sesión abierta se guardan la dirección, el navegador y la hora de la contraseña ([sessions.py](../accounts/sessions.py)). Los ve solo su dueño; un propietario ve cuántas hay y puede cerrarlas. Se borran con la sesión y no entran en las copias. Cerrar una vale desde su siguiente petición. Cambiar la contraseña cierra las demás.

**Suspensión.** Suspender un usuario cierra sus sesiones en la misma transacción, y reactivarlo no las recupera. También revoca sus tokens y renovaciones ([apps.py](../oidc/apps.py)), que tampoco vuelven.

**Intentos de acceso.** Por ventana de 15 minutos: 10 por cuenta y 100 por dirección, que en IPv6 es la red /64 ([services.py](../accounts/services.py)). Acertar limpia la cuenta. Quien conozca un correo puede agotar sus intentos: el propietario lo resuelve con `kroniam recover owner`. No hay retraso creciente entre intentos: estaba previsto y no se implementó.

**Duraciones iniciales.** Son valores de diseño, por revisar con uso real.

| Elemento | Duración |
|---|---|
| Código de autorización | 60 s |
| Access token de usuario o servicio | 10 min |
| ID Token | 5 min |
| Renovación | 30 días de inactividad, con rotación |

**Validación local y revocación.** Un ID Token no puede retirarse: solo demuestra un inicio de sesión. Un access token revocado deja de valer en la siguiente introspección. Si la API guarda la respuesta 60 s, ese es el retraso, como dice la [guía](guias/integrar.md).

**Claims mínimos.** Por defecto `sub`. Correo y nombre solo con su alcance. Los roles van en el claim `roles`, con su alcance, y **solo los de la aplicación que pide el token** en la organización por la que entra; la introspección los da siempre ([roles.py](../applications/roles.py)). Nunca `is_superuser`, otras organizaciones ni la lista completa de permisos.

**Autorización de aplicaciones.** Solo código con PKCE S256 y renovación. No hay `plain`, implícito ni contraseña. Las credenciales de cliente son solo para clientes de tipo API, con la API de KronIAM como única audiencia y sin `scope` ([ADR-23](06-decisiones.md#adr-23)). Los flujos que trae la biblioteca no están montados ([server.py](../oidc/server.py)). El cliente y el retorno se comprueban antes que nada; si fallan, no se redirige a ninguna parte. El retorno es exacto carácter a carácter, con `https`, y `http` solo en la propia máquina. El código dura 60 s y se guarda como SHA-256. Canjeado, se marca: si vuelve, por un segundo canje o por varios a la vez, se revoca lo que emitió (RFC 6749, 4.1.2). Al canjearlo, al renovar, en `userinfo` y en la introspección se vuelve a comprobar que la persona, la aplicación y la organización siguen activas.

**Audiencia.** Un token solo puede pedir el recurso de su propia aplicación (RFC 8707); sin él no tiene audiencia y ninguna API lo acepta. Con ella vale para esa API y para `userinfo`, que no le dice nada que no supiera al entrar. La introspección solo responde a un cliente con secreto de la aplicación de la audiencia, y no incluye el correo.

**Renovación.** Se emite con cada código, cambia en cada uso y caduca 30 días después que su último token. Presentar una ya usada revoca toda su familia; de dos renovaciones a la vez vale una. La aplicación la revoca en `/oauth/revoke` (RFC 7009), y retirar el permiso en la cuenta también.

**Salida desde la aplicación.** `/oauth/logout` pregunta siempre antes de cerrar la sesión: un enlace no basta para sacar a nadie. Solo vuelve a un retorno de salida registrado en el cliente, que se identifica con `client_id` o con un ID Token propio, aunque haya caducado o lo firmara una clave que se sigue publicando.

**Consentimiento.** Se pide la primera vez y cuando la aplicación quiere más. Nombra la aplicación, su organización, los datos y el destino. Se retira en la cuenta, lo que anula códigos y tokens de esa aplicación, pero no la sesión que ella mantenga.

**Salida del sitio.** Chrome aplica `form-action 'self'` a toda la cadena de redirecciones de un formulario. En vez de relajar la CSP, tras el acceso y el permiso se responde con una página que continúa sola y lleva un enlace ([http.py](../core/http.py)).

**Claves de firma.** RS256, 3072 bits. La nueva se publica antes de firmar y la antigua se conserva hasta que caduque lo firmado. Está en la base, cifrada con la clave maestra ([ADR-17](06-decisiones.md#adr-17)), y `kroniam keys rotate` la cambia sin reiniciar: la nueva firma a las 2 horas, el doble de lo que se puede guardar en caché la lista, y la anterior se publica una hora más. Con `--compromised` la anterior deja de publicarse en el acto ([signing.py](../core/signing.py)).

**Secretos.** Clave maestra en `/data/keys` o montada. Cifrado AES-256-GCM de `cryptography`, con identificador de clave en cada valor y ligado a su campo: copiado a otro, no se descifra ([crypto.py](../core/crypto.py)). De un secreto de cliente solo se guarda el hash, y se ve una vez; son 128 caracteres aleatorios, así que el hash es rápido ([hashers.py](../applications/hashers.py)). De las claves de API, el hash y un prefijo visible. Las claves de API son aleatorias de 256 bits, así que basta un hash rápido; las contraseñas no.

**Configuración con secretos.** El formulario pide la contraseña al abrirlo si hace más de 10 minutos que se escribió, y un envío tardío no devuelve en la página lo que llevaba ([confirmation.py](../accounts/confirmation.py)). La prueba de correo escribe solo a quien la pide, con 10 intentos cada 15 minutos, comprueba el certificado y muestra un motivo propio, nunca la respuesta del servidor ([email.py](../capabilities/email.py)). El propietario puede apuntar a servidores de la red privada: es lo normal en un relé de correo.

**Segundo factor.** TOTP, con el secreto cifrado y también cifrado en la sesión mientras se configura. Activarlo pide la contraseña y cierra las demás sesiones. Diez códigos de recuperación de un uso, mostrados una vez. 5 intentos cada 15 minutos por persona. Un código no vale dos veces, ni a la vez en procesos distintos: el registro está en la base ([second_factor.py](../accounts/second_factor.py), [test_second_factor.py](../tests/test_second_factor.py)). Se pide después de la contraseña, de un proveedor o del código por correo, y hasta entonces no hay sesión. Si es obligatorio, se comprueba en cada página, así que alcanza a las sesiones ya abiertas ([middleware.py](../accounts/middleware.py)). Un propietario puede retirar el de otra persona, con sus passkeys, nunca el suyo así: cierra sus sesiones, revoca sus tokens, le avisa por correo si está activo y queda auditado.

**Proveedores externos.** Código con PKCE, `state` y `nonce` ligados al navegador y a la persona que empezó, un uso y 10 minutos. El ID Token llega directo del proveedor por TLS, así que se comprueban emisor, audiencia, caducidad y `nonce`, no la firma (OpenID Connect Core, 3.1.3.7). No se guarda ningún token suyo, y de sus errores solo se muestra un motivo propio ([flow.py](../social_access/flow.py), [providers.py](../social_access/providers.py), [test_social_access.py](../tests/test_social_access.py), [test_providers.py](../tests/test_providers.py)). Quien no tiene contraseña no puede hacer operaciones sensibles hasta fijar una, salvo que entre con una passkey.

- A la persona la identifica el emisor y su clave allí: en Microsoft, directorio y `sub`; en GitHub, el número, porque el nombre se puede ceder.
- Un correo solo crea cuenta si el proveedor responde de él. Quien administra un directorio de Microsoft escribe el que quiera, así que se exige `xms_edov`; de GitHub no se pide; en OpenID Connect, solo los dominios que escribe el propietario.
- Cada proveedor tiene su dirección de vuelta y se comprueba `iss` si llega: uno no puede responder por otro.

**Peticiones salientes.** La dirección de un proveedor OpenID Connect la escribe el propietario, y su descubrimiento da otras. Todas salen por [outbound.py](../core/outbound.py): solo HTTPS, sin redirecciones, 5 segundos, 1 MiB y solo a direcciones públicas. Se comprueba la IP al conectar y se usa esa misma, así que cambiar el DNS entre medias no sirve. Un proveedor de la red privada se admite por nombre, con `KRONIAM_PRIVATE_PROVIDERS`: lo decide quien despliega, no la consola ([test_outbound.py](../tests/test_outbound.py)).

**Passkeys.** Ligadas al dominio de la URL pública y a su origen exacto, siempre con huella, cara o PIN: por eso valen por dos factores (`acr` `"2"`). Reto de un uso, 5 minutos y solo en el navegador que lo pidió. Un contador que no avanza se rechaza: sería una copia. No se pide atestación, así que no se sabe qué dispositivo es. Crear una pide confirmar quién eres y avisa por correo si está activo. Cambiar la contraseña no las retira ([services.py](../passkeys/services.py), [test_passkeys.py](../tests/test_passkeys.py)).

**Importar personas.** Solo desde el servidor. No admite contraseñas, secretos ni roles; un correo que ya existe es un conflicto, nunca una vinculación; y los correos entran sin verificar ([services.py](../importing/services.py), [test_importing.py](../tests/test_importing.py)).

**Recuperación y verificación.** Enlace aleatorio de un uso, guardado como hash: 15 minutos desde el servidor, 48 horas el que un propietario entrega en mano y 30 minutos por correo. Recuperar no inicia sesión, así que no salta el segundo factor, y cierra las sesiones y revoca los tokens. Verificar exige la sesión de esa cuenta y pulsar un botón: algunos programas de correo abren solos los enlaces.

**Pedir algo por correo.** La respuesta es idéntica haya o no cuenta. Buscarla, crear el enlace y enviarlo ocurre después de responder ([background.py](../core/background.py)), así que el tiempo tampoco lo dice. Límites: 5 mensajes por hora a una dirección, sumando todos los motivos; 30 peticiones cada 15 minutos por cliente; 200 altas por hora en la instancia ([services.py](../email_access/services.py)). Quien conozca un correo puede agotar los suyos durante una hora: quedan la contraseña, el enlace de un propietario y `kroniam recover owner`. Los envíos pendientes se pierden si el proceso muere.

**Código por correo.** 8 cifras, 10 minutos, 5 intentos y solo en el navegador que lo pidió. Sustituye a la contraseña y no es un segundo factor. Una sesión abierta así escribe la contraseña antes de cada operación sensible.

**Registro abierto.** Hasta abrir el enlace no existe la cuenta, y nadie puede dejarle una contraseña puesta a un correo ajeno. La cuenta nace sin roles, en la organización inicial: puede entrar en todas las aplicaciones que esa organización usa. KronIAM solo les comunica que no tiene roles; limitar lo que hace es cosa de cada aplicación.

**Invitaciones.** Un uso, 7 días y solo el hash. Valen para un correo: con cuenta, únicamente la suya las acepta; sin ella, se crea con ese correo y sin roles. El enlace sale por correo **o** se enseña a quien invita, nunca ambas cosas: solo el enviado da el correo por verificado. Uno copiado y desviado permite crear una cuenta con un correo ajeno, sin verificar. Añadir o sacar a la persona anula la pendiente, y suspender la organización la bloquea. A quien invita no se le dice si había cuenta ([test_invitations.py](../tests/test_invitations.py)).

**Políticas por organización.** Se comprueban después de las de la instancia, así que no pueden relajarlas. Cada código y token guarda cuándo y cómo se entró, y se compara en cada uso con la política de ese momento; renovar no rejuvenece el acceso. Lo emitido antes de guardarlo no cumple ninguna. Los tokens de servicio no son de una persona y no les afectan. Una aplicación que valide por su cuenta solo la firma no se entera hasta que caduque el token: para saberlo, introspección ([test_policies.py](../tests/test_policies.py)).

**Auditoría.** Solo inserción desde la aplicación, y la única salida es vencer su plazo; no protege frente al administrador de la base ni frente a SQL directo. Conservación por defecto de 365 días, configurable con un mínimo de 30, que aplica `kroniam maintenance run`. La leen el propietario y el auditor, también por la API. Al dar de baja a una persona, o si borra su cuenta, desaparecen su correo, su nombre y sus formas de entrar, se revocan sus sesiones, tokens y permisos a aplicaciones, y **los hechos se conservan con su identificador hasta que vence el plazo** (`KRONIAM_AUDIT_RETENTION_DAYS`): es un seudónimo, no un dato anónimo. Quien se lleva sus datos no recibe los de nadie más ([test_personal_data.py](../tests/test_personal_data.py)). Nunca contiene contraseñas, tokens, códigos ni secretos.

## Vinculación de cuentas externas

1. Se identifica por (emisor, `sub`).
2. Si existe ese vínculo, entra.
3. Si no existe y el correo **coincide** con una cuenta local, no se vincula sola: se pide iniciar sesión en la cuenta local y vincularla desde ella. El mensaje es el mismo si no hay cuenta.
4. Si no hay cuenta y el registro está abierto, se crea. El correo cuenta como verificado solo si el proveedor lo afirma **y** es autoritativo para ese dominio.
5. Desvincular exige escribir la contraseña, así que siempre queda otro método.

Permitir vinculación automática con un proveedor concreto es una decisión explícita del propietario, con advertencia.

## Interfaces y datos públicos

| Público | Requiere autorización |
|---|---|
| Descubrimiento, JWKS, metadatos OAuth | API administrativa, con la misma decisión y los mismos 30 minutos que la consola |
| Guías y documentación de protocolo | Swagger UI, ReDoc y el esquema de la instancia |
| `/health/live`, `/health/ready` sin detalle | Detalle de estado y versión |
| Página de acceso | Auditoría, configuración, métricas |

## Clave comprometida de las referencias

| Hecho | Detalle |
|---|---|
| Archivos versionados | `fastapi-gateway/app/keys/jwt_private.pem` y `fastapi-gateway/keys/jwt_private.pem`, en la demostración Identity Bridge del commit `9443bb1` |
| Relación | Son **la misma clave** (mismo SHA-256, prefijo `94e8f6da`) |
| Exposición | Está en el historial del repositorio remoto: se considera **comprometida** |
| Uso real | No confirmado; nada en el repositorio lo demuestra |

- Material de ejemplo. No se usará para firmar nada en KronIAM.
- El contexto de construcción es una lista de permitidos que solo incluye el producto ([imagen](09-imagen-y-operacion.md#contexto-de-construcción)); T1-13 lo comprueba en cada imagen.
- Si el propietario confirma que algún despliegue la usó: generar un par nuevo, desplegar la pública nueva junto a la antigua, firmar con la nueva, retirar la antigua al caducar los tokens, invalidar sesiones y registrar la fecha. Borrarla del árbol **no** la revoca.

**Hallazgo adicional:** en este equipo existían, ignorados por Git, otro par de claves en `auth-1/keys/` y una base vacía. Nunca se mostró su contenido. El propietario confirmó que no se usaban y se borraron el 2026-12-20.

## Antes de publicar una versión

Modelo de amenazas revisado, pruebas de aislamiento verdes, análisis de dependencias sin hallazgos críticos sin tratar y [SECURITY.md](../SECURITY.md) con canal privado. Conviene una revisión externa antes de 1.0; hasta tenerla se dice que **no la ha habido**.
