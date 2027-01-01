# 08. Seguridad y límites de confianza

Los controles descritos están implementados; sus pruebas, en [ESTADO](ESTADO.md#hecho).

## Límites de confianza

| Quién | Se confía en | No se confía en |
|---|---|---|
| Navegador | Nada sin sesión y CSRF | Cabeceras, campos ocultos, `next` |
| Proxy inverso | `X-Forwarded-*` **solo** si su IP está en `KRONIAM_TRUSTED_PROXIES` | Cualquier otro origen |
| Quien sirve un [front propio](guias/front.md) | Todo lo de quien lo usa: ve la contraseña mientras se escribe y actúa como la persona | Una aplicación de otros: a esa, OpenID Connect |
| Proveedor externo | Su `sub` firmado | Su correo como prueba de identidad local |
| Aplicación cliente | Sus credenciales, dentro de sus alcances | Que aplique bien los permisos: KronIAM no puede obligarla |
| Operador del servidor | Control total | — |

La clave maestra y la base suelen estar en el mismo servidor. El cifrado protege frente a una **copia filtrada de la base**, no frente a quien controla la máquina o el volumen.

## Amenazas principales

| Amenaza | Control |
|---|---|
| Un visitante toma la instalación | Código de instalación y estado atómico |
| Fuerza bruta y relleno de credenciales | Límite por cuenta y por IP, sin bloqueo permanente |
| Enumeración de cuentas | Mensajes y tiempos equivalentes |
| Fijación o robo de sesión | Rotar al entrar y al elevar privilegio; cookie `HttpOnly`, `SameSite=Lax`, y en HTTPS `Secure` con prefijo `__Host-` |
| CSRF | Protección de Django en todo formulario y en cada cambio de la API, también al entrar |
| Código ajeno en un front propio | Una cookie que no puede leer, la contraseña ante lo sensible y la política de contenido del [ejemplo](../examples/propio/Caddyfile). No lo evita del todo ([ADR-31](06-decisiones.md#adr-31)) |
| Clickjacking y scripts | `frame-ancestors 'none'`, CSP sin scripts en línea, activos locales |
| Dependencia comprometida | Hashes, SBOM, análisis en CI |
| Datos mal formados | Se rechazan con su error, sin llegar a la base ni a un fallo interno ([test_malformed.py](../tests/test_malformed.py)) |
| Escalada | Regla de delegación, también por un grupo; denegación por defecto; intentarlo queda en la auditoría |
| Cruce entre organizaciones | Consultas acotadas y pruebas cruzadas; responder 404, no 403 |
| Robo de código OAuth | PKCE S256, retorno exacto, un solo uso |
| Confusión de emisor | `iss` en la respuesta |
| Robo de token de renovación | Rotación; reutilizar revoca la familia |
| Token usado en otra API | Audiencia obligatoria |
| Toma de cuenta por correo social | Regla de vinculación |
| SSRF por URL configurables | Solo HTTPS, bloqueo de redes privadas, límites de tamaño y tiempo, redirecciones no seguidas |

## Decisiones

**Contraseñas.** Argon2id con al menos 19 MiB, 2 iteraciones y paralelismo 1 ([OWASP](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html)). Mínimo de 15 caracteres mientras la contraseña sea el único factor, al menos 64 admitidos, sin reglas de composición ni caducidad periódica ([NIST SP 800-63B-4](https://pages.nist.gov/800-63-4/sp800-63b.html)), y lista local de contraseñas comunes. Se usan los parámetros de Django (100 MiB, 2 iteraciones, paralelismo 8): cada comprobación ocupa esa memoria, así que cada proceso hace dos a la vez como mucho ([hashers.py](../accounts/hashers.py)).

**Sesiones.** En base de datos. Inactividad: 14 días en la cuenta. La consola y Django Admin piden otra vez la contraseña tras 30 minutos sin usarlos; usar la cuenta no cuenta como uso. Conceder o retirar roles, crear enlaces de contraseña y dar de baja la piden si han pasado 10 minutos desde que se escribió, y después continúan sin repetir la operación ([confirmation.py](../accounts/confirmation.py)). Confirmarla cambia el identificador de la sesión y comparte el límite de intentos del acceso.

**Registro de sesiones.** De cada sesión abierta se guardan la dirección, el navegador y la hora de la contraseña ([sessions.py](../accounts/sessions.py)). Los ve solo su dueño; un propietario ve cuántas hay y puede cerrarlas. Se borran con la sesión y no entran en las copias. Cerrar una vale desde su siguiente petición.

**Otra contraseña.** Cambiarla o recuperarla cierra las demás sesiones, revoca lo emitido a las aplicaciones y anula los enlaces pendientes: quien la cambia porque se la robaron no tiene que acordarse de nada más. Avisa por correo, si está activo, como al activar o retirar el segundo factor.

**API con la sesión.** Es la misma sesión y las mismas reglas que las páginas ([access.py](../api/access.py)). Solo desde el mismo origen: no hay CORS con credenciales, y la cookie no la lee la página. Lo sensible responde `confirmation_required` hasta escribir la contraseña. No devuelve ningún token ([test_api_access.py](../tests/test_api_access.py)).

**Cabeceras.** Con una URL pública `https`, KronIAM envía `Strict-Transport-Security` de un año, menos en `localhost`. Todas las páginas cierran la cámara, el micrófono, la ubicación, los pagos y el USB, además de la política de contenido ([middleware.py](../core/middleware.py)).

**Red privada.** KronIAM puede no publicar ningún puerto y verse solo a través de tu front, o servir la consola solo a tu red con `KRONIAM_ADMIN_FROM` ([producción](guias/produccion.md#quién-llega-a-la-consola)). Es una capa más: los permisos se comprueban igual.

**Suspensión.** Suspender un usuario cierra sus sesiones en la misma transacción, y reactivarlo no las recupera. También revoca sus tokens y renovaciones ([apps.py](../oidc/apps.py)), que tampoco vuelven.

**Intentos de acceso.** Por ventana de 15 minutos: 10 por cuenta y 100 por dirección, que en IPv6 es la red /64 ([services.py](../accounts/services.py)). Acertar limpia la cuenta. Quien conozca un correo puede agotar sus intentos: el propietario lo resuelve con `kroniam recover owner`.

**Duraciones.** Son valores de diseño, por revisar con uso real.

| Elemento | Duración |
|---|---|
| Código de autorización | 60 s |
| Access token de usuario o servicio | 10 min |
| ID Token | 5 min |
| Renovación | 30 días de inactividad, con rotación |

**Validación local y revocación.** Un ID Token no puede retirarse: solo demuestra un inicio de sesión. Un access token revocado deja de valer en la siguiente introspección. Si la API guarda la respuesta 60 s, ese es el retraso, como dice la [guía](guias/integrar.md).

**Claims mínimos.** Por defecto `sub`. Correo y nombre solo con su alcance. Los roles van en el claim `roles`, con su alcance, y **solo los de la aplicación que pide el token** en la organización por la que entra; la introspección los da siempre ([roles.py](../applications/roles.py)). Los permisos que la aplicación define para sí misma, en la introspección y en `userinfo`, no en el ID Token, que no se puede retirar. Nunca `is_superuser`, otras organizaciones ni los permisos de KronIAM.

**Autorización de aplicaciones.** Solo código con PKCE S256 y renovación. No hay `plain`, implícito ni contraseña. Las credenciales de cliente son solo para clientes sin inicio de sesión y sin `scope`: uno de tipo API, con la API de KronIAM como única audiencia ([ADR-23](06-decisiones.md#adr-23)); un servicio o un agente, con la de su aplicación ([ADR-27](06-decisiones.md#adr-27)). Los flujos que trae la biblioteca no están montados ([server.py](../oidc/server.py)). El cliente y el retorno se comprueban antes que nada; si fallan, no se redirige a ninguna parte. El retorno es exacto carácter a carácter, con `https`, y `http` solo en la propia máquina. El código dura 60 s y se guarda como SHA-256. Canjeado, se marca: si vuelve, por un segundo canje o por varios a la vez, se revoca lo que emitió (RFC 6749, 4.1.2) y queda en la auditoría. Al canjearlo, al renovar, en `userinfo` y en la introspección se vuelve a comprobar que la persona, la aplicación y la organización siguen activas.

**Audiencia.** Un token solo puede pedir el recurso de su propia aplicación (RFC 8707); sin él no tiene audiencia y ninguna API lo acepta. Con ella vale para esa API y para `userinfo`, que no le dice nada que no supiera al entrar. La introspección solo responde a un cliente con secreto de la aplicación de la audiencia, y no incluye el correo. Dice cuándo y cómo entró la persona (`auth_time` y `acr`), por si la API exige más para una operación (RFC 9470). Si un token es de otra API, además queda en la auditoría.

**Servicios y agentes.** Sin cuenta, sesión ni permisos en KronIAM. Cambiar su secreto o desactivarlos borra lo emitido, también frente a una emisión simultánea; un agente se desactiva solo si su responsable deja de estar activo ([machines.py](../applications/machines.py), [test_machines.py](../tests/test_machines.py)). Sus tokens siguen siendo al portador: quien copia uno lo usa hasta 10 minutos.

**Renovación.** Se emite con cada código, cambia en cada uso y caduca 30 días después que su último token. Presentar una ya usada revoca toda su familia y lo anota una vez en la auditoría, como `token.replayed`; de dos renovaciones a la vez vale una. La aplicación la revoca en `/oauth/revoke` (RFC 7009), y retirar el permiso en la cuenta también.

**Dos secretos durante un cambio.** El anterior de un cliente vale el plazo elegido, 24 horas como mucho, y da lo mismo que el nuevo: si se ha filtrado, se renueva sin plazo o se anula, y eso borra también los tokens de un servicio ([services.py](../applications/services.py), [test_machines.py](../tests/test_machines.py)).

**Salida desde la aplicación.** `/oauth/logout` pregunta antes de cerrar la sesión: un enlace no basta para sacar a nadie. Solo se omite con una aplicación [propia](06-decisiones.md#adr-25) que envía el ID Token de esa misma persona. Solo vuelve a un retorno de salida registrado en el cliente, que se identifica con `client_id` o con un ID Token propio, aunque haya caducado o lo firmara una clave que se sigue publicando.

**Consentimiento.** Se pide la primera vez y cuando la aplicación quiere más, salvo a las [propias](06-decisiones.md#adr-25), que lo dejan anotado. Nombra la aplicación, su organización, los datos y el destino. Se retira en la cuenta, lo que anula códigos y tokens de esa aplicación, pero no la sesión que ella mantenga.

**Salida del sitio.** Chrome aplica `form-action 'self'` a toda la cadena de redirecciones de un formulario. En vez de relajar la CSP, tras el acceso y el permiso se responde con una página que continúa sola y lleva un enlace ([http.py](../core/http.py)).

**Claves de firma.** RS256, 3072 bits. La nueva se publica antes de firmar y la antigua se conserva hasta que caduque lo firmado. Está en la base, cifrada con la clave maestra ([ADR-17](06-decisiones.md#adr-17)), y `kroniam keys rotate` la cambia sin reiniciar: la nueva firma a las 2 horas, el doble de lo que se puede guardar en caché la lista, y la anterior se publica una hora más. Con `--compromised` la anterior deja de publicarse en el acto ([signing.py](../core/signing.py)).

**Secretos.** Clave maestra en `/data/keys` o montada. Cifrado AES-256-GCM de `cryptography`, con identificador de clave en cada valor y ligado a su campo: copiado a otro, no se descifra ([crypto.py](../core/crypto.py)). De un secreto de cliente solo se guarda el hash, y se ve una vez; son 128 caracteres aleatorios, así que el hash es rápido ([hashers.py](../applications/hashers.py)).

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

**Cambiar el correo.** Pide la contraseña si no es reciente, y el enlace, que va al correo nuevo, solo sirve en la sesión de esa cuenta: ni leer ese correo ni tener la sesión basta. Al confirmarlo se anulan los enlaces y códigos pendientes y se cierran las demás sesiones, porque quien leyera el anterior pudo entrar con un código; los tokens de las aplicaciones siguen. El aviso al anterior no dice cuál es el nuevo ([services.py](../email_access/services.py), [test_email_access.py](../tests/test_email_access.py)).

**Código por correo.** 8 cifras, 10 minutos, 5 intentos y solo en el navegador que lo pidió. Sustituye a la contraseña y no es un segundo factor. Una sesión abierta así escribe la contraseña antes de cada operación sensible.

**Primera prueba de un correo sin verificar.** La cuenta pudo prepararla otra persona, por ejemplo con una invitación copiada. Si ya tenía contraseña, passkey o proveedor, el primer código no abre sesión: da un enlace de 10 minutos, válido solo en ese navegador, para fijar otra contraseña. Al guardarla, por esta vía o por recuperación, se cierran las sesiones, se revocan los tokens, se retiran passkeys y proveedores y el correo queda verificado. El segundo factor se conserva, porque quitarlo dejaría saltárselo a quien lea el correo: si lo puso otro, lo retira un propietario ([test_email_access.py](../tests/test_email_access.py)).

**Registro abierto.** Hasta abrir el enlace no existe la cuenta, y nadie puede dejarle una contraseña puesta a un correo ajeno. La cuenta nace sin roles, en la organización inicial: puede entrar en todas las aplicaciones que esa organización usa. KronIAM solo les comunica que no tiene roles; limitar lo que hace es cosa de cada aplicación.

**Invitaciones.** Un uso, 7 días y solo el hash. Valen para un correo: con cuenta, únicamente la suya las acepta; sin ella, se crea con ese correo y sin roles. El enlace sale por correo **o** se enseña a quien invita, nunca ambas cosas: solo el enviado da el correo por verificado. Uno copiado y desviado permite crear una cuenta con un correo ajeno, sin verificar, hasta que su dueño lo demuestre. Añadir o sacar a la persona anula la pendiente, y suspender la organización la bloquea. A quien invita no se le dice si había cuenta ([test_invitations.py](../tests/test_invitations.py)).

**Políticas por organización.** Se comprueban después de las de la instancia, así que no pueden relajarlas. Cada código y token guarda cuándo y cómo se entró, y se compara en cada uso con la política de ese momento; renovar no rejuvenece el acceso. Lo emitido antes de guardarlo no cumple ninguna. Los tokens de servicio no son de una persona y no les afectan. Una aplicación que valide por su cuenta solo la firma no se entera hasta que caduque el token: para saberlo, introspección ([test_policies.py](../tests/test_policies.py)).

**Auditoría.** Solo inserción desde la aplicación, y la única salida es vencer su plazo; no protege frente al administrador de la base ni frente a SQL directo. Conservación por defecto de 365 días, configurable con un mínimo de 30, que se aplica sola cada día. La leen el propietario y el auditor, también por la API. Al dar de baja a una persona, o si borra su cuenta, desaparecen su correo, su nombre y sus formas de entrar, se revocan sus sesiones, tokens y permisos a aplicaciones, y **los hechos se conservan con su identificador hasta que vence el plazo** (`KRONIAM_AUDIT_RETENTION_DAYS`): es un seudónimo, no un dato anónimo. Quien se lleva sus datos no recibe los de nadie más ([test_personal_data.py](../tests/test_personal_data.py)). Nunca contiene contraseñas, tokens, códigos ni secretos. Lo denegado por falta de permiso se anota una vez por hora para cada quien, permiso y organización, para que insistir no la llene ([denials.py](../authorization/denials.py), [test_denials.py](../tests/test_denials.py)); cada petición sigue en los registros.

**Registros.** Se ocultan los valores con nombre sensible, las cabeceras de autorización, las contraseñas de una URL, los JWT y los correos, también dentro de un error de la base ([logs.py](../core/logs.py), [test_logs.py](../tests/test_logs.py)). Un token opaco suelto, sin nombre al lado, no se reconoce: no debe registrarse. Tampoco un nombre de persona. Sí queda la dirección IP de cada petición, que es un dato personal: quien opera decide cuánto conserva los registros.

## Vinculación de cuentas externas

1. Se identifica por (emisor, `sub`).
2. Si existe ese vínculo, entra.
3. Si no existe y el correo **coincide** con una cuenta local, no se vincula sola: se pide iniciar sesión en la cuenta local y vincularla desde ella. El mensaje es el mismo si no hay cuenta.
4. Si no hay cuenta y el registro está abierto, se crea. El correo cuenta como verificado solo si el proveedor lo afirma **y** es autoritativo para ese dominio.
5. Desvincular exige escribir la contraseña, así que siempre queda otro método.

Permitir vinculación automática con un proveedor concreto es una decisión explícita del propietario, con advertencia.

## Qué es público

Sin sesión responden la portada, el acceso, el descubrimiento y las claves, `/health/*` sin detalle, y Swagger UI, ReDoc y el esquema de la API, iguales en todas las instalaciones ([ADR-25](06-decisiones.md#adr-25)). También las operaciones de `/api/v1/auth/`, que sirven para entrar, crear la cuenta y recuperarla, con los mismos límites y respuestas que las páginas. Los datos de la API, la consola, la auditoría y la versión instalada piden autorización. La lista exacta de rutas está en [test_contract.py](../tests/test_contract.py).

## Clave comprometida de las referencias

| Hecho | Detalle |
|---|---|
| Archivos versionados | `fastapi-gateway/app/keys/jwt_private.pem` y `fastapi-gateway/keys/jwt_private.pem`, en la demostración Identity Bridge del commit `9443bb1` |
| Relación | Son **la misma clave** (mismo SHA-256, prefijo `94e8f6da`) |
| Exposición | Está en el historial del repositorio remoto: se considera **comprometida** |
| Uso real | No confirmado; nada en el repositorio lo demuestra |

- Material de ejemplo. No se usará para firmar nada en KronIAM.
- El contexto de construcción es una lista de permitidos que solo incluye el producto ([imagen](09-imagen-y-operacion.md#contexto-de-construcción)) y se comprueba en cada imagen.
- Si el propietario confirma que algún despliegue la usó: generar un par nuevo, desplegar la pública nueva junto a la antigua, firmar con la nueva, retirar la antigua al caducar los tokens, invalidar sesiones y registrar la fecha. Borrarla del árbol **no** la revoca.

## Antes de publicar una versión

Modelo de amenazas revisado, pruebas de aislamiento verdes, análisis de dependencias sin hallazgos críticos sin tratar y [SECURITY.md](../SECURITY.md) con canal privado. Hasta que haya una revisión externa se dice que **no la ha habido**.
