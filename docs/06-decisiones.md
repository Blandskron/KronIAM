# 06. Decisiones de arquitectura

"Revisar si" indica qué hecho obligaría a reabrir una decisión. La 14, la 15 y la 24 trataban de etapas ya terminadas y se retiraron.

## ADR-01

**Monolito modular Django.** Un proyecto, un proceso web y una base de datos.

- **Porque** el objetivo principal es instalar con un contenedor. Separar servicios añade red, despliegue y problemas de consistencia sin necesidad demostrada.
- **Descartado:** servicios separados al estilo Ory; gateway obligatorio de Identity Bridge.
- **Revisar si** una medición muestra que emitir tokens y administrar deben escalar por separado.

## ADR-02

**Python 3.14 y Django 5.2 LTS**, con salto planificado a 6.2 LTS (prevista para abril de 2027, soporte hasta abril de 2030).

- **Porque** todas las dependencias elegidas declaran 5.2. DOT 3.4.2 declara hasta Django 6.0. Agnara exige Python 3.14.
- **Descartado:** Django 6.1, que DOT aún no declara y cuyo soporte termina en diciembre de 2027; Python 3.13, incompatible con Agnara.
- **Consecuencia:** la CI prueba 5.2 y, sin bloquear, la siguiente versión. El salto a 6.2 debe terminar antes de abril de 2028.
- **Revisada el 2026-12-24 con Django 6.1.4:** el mismo código sirve para las dos. Lo único obsoleto era cómo se creaba la conexión SMTP, y ya no se usa ([email.py](../capabilities/email.py)). Queda una diferencia, solo al desarrollar: `kroniam check` abre la base y falla si aún no existe `data/`.

## ADR-03

**django-oauth-toolkit 3.4.x como proveedor OIDC**, con los controles de RFC 9700 activados explícitamente.

| Criterio | DOT 3.4.2 | `allauth.idp` 65.23 |
|---|---|---|
| Código con PKCE, OIDC, JWKS | Sí | Sí |
| Audiencia por recurso (RFC 8707) | **Sí** | No aparece en las páginas leídas |
| Parámetro `iss` (RFC 9207) | **Sí**, con ajuste | No aparece |
| Metadatos de recurso protegido (RFC 9728) | **Sí** | No aparece |
| CIMD y registro dinámico | Sí | Sí |
| Introspección | Sí | Sí, desactivada por defecto |
| Rotación de claves | Lista de claves inactivas | Lista con fecha |
| Access token JWT | No | Sí |
| Integración con cuentas allauth | Manual | Directa |

- **Porque** la especificación MCP obliga al cliente a enviar `resource` y al servidor a comprobar la audiencia. Añadirlo por cuenta propia sería escribir protocolo.
- **Atención:** en 3.4 los ajustes `COMPLIANT_BCP_RFC9700_*` valen `False`. KronIAM los fija a `True` y una prueba lo comprueba.
- **Confirmada** el 2026-12-21 con una prueba de 56 casos en los dos motores (commit `b119fae`). Sus 16 carencias en 3.4.2 se cerraron heredando de sus clases, sin bifurcarlo.
- **No trae:** `private_key_jwt`, intercambio de tokens (RFC 8693) ni access token JWT, que v1 no usa ([ADR-05](#adr-05)).
- **Al actualizar a DOT 4.0** hay que repetir esa prueba: cambia los ajustes RFC 9700 a `True`.
- **Secretos de cliente:** los genera KronIAM con 128 caracteres aleatorios y se guardan con el PBKDF2 de Django de una iteración ([hashers.py](../applications/hashers.py)). Argon2id costaba 40 ms por introspección y protege contraseñas que se pueden adivinar; estos no.
- **En uso.** De DOT se usan sus modelos, su validador y su enlace con `oauthlib`; las vistas y la lista de flujos son propias, porque las suyas ofrecen más de lo que KronIAM admite ([server.py](../oidc/server.py), [views.py](../oidc/views.py)).
- **Revisar si** cerrar una carencia exige bifurcar DOT, o si `allauth.idp` documenta RFC 8707. El módulo `oidc` aísla la biblioteca para poder cambiarla.

Fuentes: [DOT 3.4.2](https://raw.githubusercontent.com/django-oauth/django-oauth-toolkit/3.4.2/CHANGELOG.md), [allauth.idp](https://docs.allauth.org/en/latest/idp/openid-connect/configuration.html).

## ADR-04

**Una sola autoridad de tokens.** Solo DOT los emite; SimpleJWT no se instala.

- **Porque** `oauth2-jwt-django-main` muestra el problema: dos emisores con revocación independiente.
- **Consecuencia:** la API administrativa acepta sesión con CSRF o access token con audiencia de KronIAM.

## ADR-05

**Access token opaco e ID Token firmado (RS256).**

- **Porque** la revocación surte efecto en la siguiente introspección, no se filtran datos del usuario y se evitan claims pesados como los de `Auth`.
- **Coste:** cada API consulta a KronIAM o guarda el resultado poco tiempo. El retraso de revocación es ese tiempo de caché.
- **Descartado para v1:** access token JWT (RFC 9068). Se valida sin conexión, pero sigue valiendo tras revocarlo hasta caducar.
- **Medida:** unos 15 ms por introspección en el servidor ([contrato](guias/contrato.md#introspección)).
- **Revisar si** un consumidor real no puede usar introspección o la latencia de extremo a extremo, aún sin medir, es un problema.

## ADR-06

**allauth para MFA y proveedores sociales.** El acceso con contraseña y el ciclo de vida de la cuenta son propios.

- **Cambio del 2026-12-21:** `allauth.account` estaba previsto. Al llegar, el acceso, los límites, los enlaces de un uso y la auditoría ya existían sobre las piezas de Django. Instalarlo habría añadido un segundo camino de acceso y otra tabla de correos sin función nueva.
- **Consecuencia:** `mfa` y `socialaccount` necesitan `account` instalado. Conviven con el acceso propio, como se comprobó.
- **Porque** cubre los flujos con mantenimiento activo y trae desactivada la autenticación social por correo (`SOCIALACCOUNT_EMAIL_AUTHENTICATION`).
- **Descartado:** Authlib con vínculo propio, como en `auth-google-django`; MFA propio, como en `auth-1`.
- **Confirmada** el 2026-12-22 con allauth 65.23.2 sobre los modelos y claves de KronIAM, en SQLite. **En uso**: se usan sus modelos, su lógica de MFA y su cliente de Google; las páginas y rutas son propias, como con DOT.

| Pregunta | Resultado | Qué exige |
|---|---|---|
| ¿Convive con el acceso propio? | Sí. No pide migrar `User`, y el acceso propio sigue registrando sesión y auditoría | `account` queda instalado con su tabla de correos vacía. Sus rutas no se montan |
| ¿Cifra el TOTP? | Sí, con `encrypt` y `decrypt` de su adaptador; también la semilla de los códigos de respaldo | Esos métodos no reciben a la persona: el contexto de cifrado es común a todas |
| ¿Un TOTP vale dos veces? | Con la caché de serie, **sí: una vez por proceso** (8 de 8). Con caché en la base, 1 de 8 | El uso se anota en la base con una sola sentencia ([second_factor.py](../accounts/second_factor.py)) |
| ¿Un código de respaldo vale dos veces? | No: 1 de 8 a la vez | Probado también en PostgreSQL, con 4 procesos |
| ¿Vincula por correo? | No, aunque el proveedor lo dé por verificado | Mantener `SOCIALACCOUNT_EMAIL_AUTHENTICATION` apagado, con prueba |
| ¿Crea cuentas? | **Sí, por defecto**, en estado `invited` y sin sesión | No se usa su alta: la hace `social_access`, solo con registro abierto |
| ¿Deja entrar a quien está suspendido? | No | — |
| ¿Audita? | No: con un vínculo abre sesión, que se registra, pero sin evento | Todo acceso pasa por `accounts.services.enter`, que además pide el segundo factor |

- **Passkeys:** se guardan en su modelo, pero el protocolo se habla directamente con `fido2`. Su adaptador toma el dominio de la petición; aquí sale de la URL pública, con el origen exacto, verificación de la persona obligatoria y contador comprobado.
- **Trae:** `requests`, `pyjwt`, `fido2` y `qrcode`.
- **Al actualizar allauth:** se usan piezas de sus módulos `internal`, que pueden cambiar sin aviso. La versión va fijada y las pruebas de segundo factor y Google las recorren.

## ADR-07

**Usuario propio con UUID desde la primera migración.** El UUID es la clave y el `sub`; el correo solo sirve para entrar.

- **Porque** cambiar el modelo de usuario después es de las migraciones más costosas de Django, y un correo puede cambiar de dueño.

## ADR-08

**Organización por defecto siempre presente**, con clave no nula.

- **Descartado:** añadir la columna después, que reescribe datos; un esquema o una base por cliente, que complica la operación y SQLite.

## ADR-09

**SQLite local y PostgreSQL en producción.** PostgreSQL es obligatorio con más de una réplica.

- **Porque** elimina el segundo contenedor en la primera prueba.
- **Coste:** toda la suite corre en ambos motores; ninguna regla de seguridad depende de funciones de PostgreSQL.
- **Límites:** una escritura a la vez y volumen local, no sistemas de archivos de red. Se puede [pasar de SQLite a PostgreSQL](guias/copia.md#pasar-a-postgresql), con el servidor parado; al revés no.

## ADR-10

**Código de instalación bajo demanda.** Se genera con `docker exec … kroniam setup-code`, se muestra una vez en esa terminal y solo se guarda su hash. En una prueba local, el arranque lo enseña también en los registros ([ADR-25](#adr-25)).

- **Descartado:** escribirlo en los registros, que suelen reenviarse a terceros; que gane la primera visita (`Auth`); credenciales con valor por defecto (Identity Bridge).
- **Coste:** un segundo comando. Alternativa para plataformas sin `exec`: secreto montado.

## ADR-11

**Sin Redis, Celery ni SPA.** Límites de intentos y caché compartida en la base; el mantenimiento diario, en un hilo del propio servidor; plantillas en servidor.

- **Porque** no hay carga medida que lo exija. `Auth` demuestra un límite atómico sin Redis.
- **El mantenimiento no se programa** desde el 2026-12-31: quien no leía la guía se quedaba con una base que crecía y una auditoría que no vencía. El turno se reparte con el mismo límite de la base.
- **Revisar si** una carga real muestra contención.

## ADR-12

**URL pública explícita.** Issuer, enlaces y retornos salen de la configuración, nunca de `Host` ni `X-Forwarded-*`.

- **Porque** `auth-google-django` construye el retorno desde la petición, y un `Host` manipulado lo contamina.

## ADR-13

**Agnara entra por etapas, y el acceso nunca depende de ella.** El propietario quiere que [Agnara](https://github.com/Blandskron/agnara) llegue a ser el framework principal junto a Django. Hasta el 2026-12-31 la decisión era no integrarla.

| Etapa | Qué | Cuándo |
|---|---|---|
| Hecha | Su vocabulario: cada operación de la API declara `effect`, `risk`, `confirmation` e `idempotent` con sus nombres ([rules.py](../api/rules.py)). Sin instalarla | — |
| 1 | Un servidor MCP hecho con ella, en un proceso aparte, que llama a la API como cualquier otro cliente | [G-01](13-roadmap.md#agnara) |
| 2 | Las operaciones se declaran como capacidades suyas, y de ellas salen la API, la consola y MCP | [G-02](13-roadmap.md#agnara) |
| 3 | Compone la aplicación. Django sigue con los datos, las migraciones y su administración | [G-03](13-roadmap.md#agnara) |

- **Porque** ya resuelve lo que un IAM para agentes necesita y aquí habría que escribir: qué hace cada operación, qué riesgo tiene, cuándo la aprueba una persona y cómo se ofrece por MCP.
- **Por qué no ya,** con la 1.1.0 del 2026-12-29: por HTTP toda llamada es anónima, su adaptador MCP no comprueba tokens OAuth, no deja registro de quién hizo qué, no separa organizaciones y convive solo con vistas asíncronas de Django 6.1. KronIAM es síncrono, con la 5.2. Su propio [roadmap](https://github.com/Blandskron/agnara/blob/main/ROADMAP.md) lo cubre entre 2027 y 2029.
- **Lo que no cambia en ninguna etapa:** entrar, las sesiones, los tokens y la auditoría funcionan si Agnara falla o no está; quien autoriza es `is_allowed`; y una aplicación hecha con ella usa KronIAM por OpenID Connect, como cualquier otra.
- **Revisar si** una etapa obliga a repetir una regla de acceso en dos sitios.

## ADR-16

**Una dirección interna explícita para los contenedores.** `KRONIAM_INTERNAL_URL`, sin definir por defecto, por ejemplo `http://kroniam:8000`. Implementada ([prueba](../tests/test_internal.py) y [sobre la imagen](../tests/test_image.py)).

- **Porque** el navegador llega por `http://localhost:8080` y otro contenedor no puede: para él, `localhost` es él mismo. Sin ella, llamar por el nombre del servicio devuelve 400.
- **Qué cambia:** por esa dirección solo responden descubrimiento, JWKS, `token`, `introspect`, `revoke`, `userinfo` y el directorio de miembros ([ADR-23](#adr-23)); cada vista lo declara con `core.access.internal`. El resto de la API responde 400 por ella. Acceso, consentimiento y consola siguen solo en la pública. Su nombre no puede coincidir con el público.
- **Qué no cambia:** el issuer y `authorization_endpoint` son siempre los públicos (ADR-12). El descubrimiento pedido por la dirección interna muestra los demás extremos con ella, tomada de la configuración y no de `Host`.
- **Coste:** en HTTP, los tokens viajan sin cifrar por esa red. Se documenta que debe ser privada y no publicarse.
- **Descartado:** aceptar cualquier `Host`; dos issuers; compartir la red del contenedor o editar `hosts`, que funciona en un equipo pero no se puede pedir a todos.
- **Confirmado** ([test_examples.py](../tests/test_examples.py)): las bibliotecas estrictas comparan el issuer con la URL de la que leen el descubrimiento. Authlib 1.10 lo rechaza salvo que se le pase `issuer` con el público, y entonces lo sigue comprobando: así lo hace el [ejemplo de Django](../examples/django/app.py), que en un contenedor entra solo por la dirección interna. openid-client 6 no admite otro origen: lee el descubrimiento del issuer o se configura a mano. La guía [integrar](guias/integrar.md) lo explica.

## ADR-17

**La clave de firma vive en la base, cifrada con la clave maestra.** Sustituye al plan inicial, que la guardaba en el volumen y exigía reiniciar al rotarla.

- **Porque** todos los procesos y réplicas ven la misma sin coordinarse, y rotar surte efecto sin reiniciar. También funciona con la clave maestra montada y sin volumen de escritura.
- **Qué no cambia:** quien obtenga solo la base no puede firmar; hace falta la clave maestra, que nunca está en ella.
- **Consecuencia:** entra en las copias. Al restaurar una anterior a una rotación por fuga vuelve la clave filtrada, y hay que rotar otra vez ([operación](09-imagen-y-operacion.md#claves-de-firma)).
- **Descartado:** un archivo por clave, que obliga a recargar DOT en cada proceso; derivarla de la maestra, que impediría rotarlas por separado.

## ADR-18

**KronDesignSystem es la base visual, como copia local detrás de una capa propia.** La identidad es KronIAM by BLANDSKRON. El detalle, en [identidad visual](12-interfaces-y-documentacion.md#identidad-visual).

- **Porque** el ecosistema ya tiene tokens, componentes y una marca `kroniam` registrada; repetirlos aquí los haría divergir.
- **Independencia:** versión exacta con hash, sin CDN, Node ni npm en la imagen. Ningún módulo de dominio lo conoce, y las aplicaciones conectadas no tienen que usarlo.
- **Coste:** es alfa. Cambiar de versión lo hace [update_kds.py](../deploy/update_kds.py), pero exige revisar la capa y las capturas.
- **La capa** son las [piezas](12-interfaces-y-documentacion.md#piezas): una prueba impide clases de KDS fuera de ellas.
- **Descartado:** depender del paquete npm al construir, que añade Node a la cadena de suministro; un sistema propio; editar la copia.
- **Revisar si** KDS se abandona o rompe la compatibilidad sin alternativa: la copia seguiría funcionando y se mantendría desde la capa propia.

## ADR-19

**Lo que piden los sistemas consumidores**, decidido el 2026-12-21 al planificar su integración.

| Tema | Decisión | Consecuencia |
|---|---|---|
| Aplicación usada por varias organizaciones | La aplicación pertenece a una organización y se **habilita** para otras. Un rol de aplicación se asigna a un usuario en una organización | Una persona puede ser editora en una y lectora en otra |
| Quién lee el directorio | El propio cliente de la aplicación, con `client_credentials` y audiencia de KronIAM | No necesita una cuenta de servicio |
| Alcance del directorio | Solo miembros de organizaciones que tienen habilitada esa aplicación, y solo si el propietario le concede `kroniam:members:read` | Una aplicación no puede listar la instancia |
| Contraseñas importadas | No se importan. La cuenta entra sin contraseña y su dueño la fija con un enlace de un uso | Nadie pierde su cuenta, pero todos fijan contraseña una vez. Evita admitir hashes y contraseñas por debajo de la política actual |
| Identificador importado | KronIAM asigna el `sub` y devuelve la correspondencia. Repetir con la misma pareja de origen e identificador devuelve el mismo `sub` | El consumidor guarda la correspondencia |

- **Porque** fijan el contrato del token antes de que alguien se integre: cambiarlo después rompería a ese consumidor.

## ADR-20

**CORS en `/oauth/token` y `/oauth/revoke` solo para frontends, desde el origen de un retorno suyo.** Implementada ([oidc/views.py](../oidc/views.py), [test_tokens.py](../tests/test_tokens.py), [en Chrome](../tests/test_examples.py)).

- **Porque** una página sin servidor canjea su código desde su propio origen, y sin CORS el navegador no le deja leer la respuesta. El origen ya está registrado en sus retornos: no hace falta otra lista que mantener ni que pueda desviarse.
- **Cómo:** `Access-Control-Allow-Origin` con el origen exacto, también en los errores, para que la página sepa por qué falló; `Vary: Origin`; sin `Access-Control-Allow-Credentials`, porque no viaja la cookie de KronIAM. El cuerpo es de formulario: el navegador no pregunta antes con `OPTIONS`.
- **Qué no cambia:** un cliente web o API no recibe CORS; su secreto no debe estar en una página. Descubrimiento y JWKS ya respondían con `*`: son públicos y no llevan cookies.
- **Descartado:** el CORS de oauthlib, que solo admite HTTPS (se pierden las pruebas en `localhost`) y no cubre los errores; el campo `allowed_origins` de DOT, que sería una segunda lista; `*`.

## ADR-21

**Grupos con roles de organización, y administración delegada sin camino a la plataforma.** Implementada ([authorization/groups.py](../authorization/groups.py), [authorization/organizations.py](../authorization/organizations.py), [test_organizations.py](../tests/test_organizations.py)).

- **Un grupo** pertenece a una organización y solo recibe roles de esa organización y roles de aplicación concedidos en ella. Nunca roles de plataforma: un grupo no puede convertir a nadie en administrador de la instancia.
- **Al momento:** `is_allowed` y los roles de aplicación leen de la base en cada petición, también lo que llega por un grupo. Salir del grupo retira sus roles en la siguiente petición, también en la introspección. Suspender la membresía o la organización deja además inactivos los tokens que dependían de ella.
- **Delegar no es ascender.** Nadie da un rol con permisos que no tiene, ni directamente ni metiendo a alguien en un grupo que los da; tampoco suspende, saca ni cambia a quien tiene más permisos que él ([people.py](../authorization/people.py)). Los roles de aplicación son la excepción buscada: quien puede conceder roles decide qué da un grupo, y quien administra los miembros, quién está en él. En KronIAM no permiten nada.
- **Propietario de una organización:** `org.owner`, directo o por un grupo. No se puede retirar, sacar ni suspender al último; la comprobación bloquea la fila de la organización para que dos cambios simultáneos no lo dejen sin nadie.
- **Quién crea y suspende organizaciones:** solo la plataforma (`kroniam:organizations:manage`). La organización por defecto no se suspende. Crear una no mueve filas: nace vacía.
- **Selector:** la consola guarda en la sesión la organización en uso, entre las que la persona puede administrar. Las rutas de una organización llevan su identificador y el permiso se comprueba en ella, no en la del selector.
- **Descartado:** grupos anidados; grupos de toda la instancia; heredar roles entre organizaciones.

## ADR-22

**Apache-2.0, sin garantías, y cada instalación con sus propias credenciales.** Decidida por el propietario el 2026-12-21; cierra P-01 ([LICENSE](../LICENSE), [NOTICE](../NOTICE)).

- **Licencia:** Apache-2.0, la de Agnara. Sus cláusulas 7 y 8 dejan el software «tal cual», sin garantía ni responsabilidad del autor: quien lo instala responde de su uso. Concede además las patentes de forma expresa, que MIT no hace.
- **La marca queda fuera:** los nombres y los logotipos de BLANDSKRON y KronIAM no entran en la licencia (cláusula 6). Lo dice `NOTICE`.
- **Proveedores externos:** Google, GitHub, Microsoft, Facebook, SMTP o cualquier otro se activan en cada instalación, por quien la opera, con las credenciales que esa persona obtiene del proveedor y entrega a su KronIAM. El producto no trae ninguna, ni de prueba, ni un proveedor activado por defecto. Sin ellas, esa forma de entrar no aparece.
- **Qué no cambia:** de las referencias sin licencia del commit `9443bb1` sigue sin copiarse código: la licencia de KronIAM no las relicencia.

## ADR-23

**La organización se elige al entrar y queda en cada token; una API lee el directorio solo si cada organización se lo da.** Implementada ([oidc/models.py](../oidc/models.py), [applications/services.py](../applications/services.py), [api/organizations.py](../api/organizations.py); [test_organizations.py](../tests/test_organizations.py), [test_directory.py](../tests/test_directory.py)).

- **Elegir:** quien puede usar la aplicación por varias organizaciones elige una en la página de permiso, solo entre las que sirven en ese momento. Con una sola no se pregunta. La elegida se recuerda en el consentimiento como preferencia, no como permiso: se comprueba en cada uso, y si ya no sirve se vuelve a preguntar. Con `prompt=none` y varias sin una recordada, `consent_required`.
- **Queda en el token:** una tabla propia une el código, el token de acceso y el de renovación a la organización elegida; la renovación la hereda. El ID Token, `userinfo` y la introspección dicen `organization`, y los roles son los de esa organización. Lo emitido antes se une, al migrar, a la organización que se usaba entonces.
- **Suspender o salir:** el token deja de valer en la siguiente petición si la persona deja de ser miembro activo de esa organización, si esta se suspende o si deja de usar la aplicación, aunque la persona siga en otras. Lo emitido por otra organización sigue valiendo.
- **Directorio:** `GET /api/v1/organizations/{id}/members/` con un token de credenciales de cliente de un cliente API, con la audiencia de KronIAM (`<issuer>/api/v1/`), sin alcances y sin renovación. Una organización que la usa le da `kroniam:members:read` en su consola; lo puede dar quien gestiona sus aplicaciones y tiene ese permiso, y se borra si deja de usarla. Sin permiso, 403; una organización que no la usa, o que no existe, 404. Devuelve `sub`, nombre, correo y estado, sin quien salió.
- **Dirección interna:** el directorio responde también por ella (ADR-16).
- **Descartado:** el permiso por alcance (un prompt o una petición no conceden nada); un permiso para todas las organizaciones a la vez; la organización como parámetro de la petición de autorización, que la aplicación podría forzar.

## ADR-25

**Lo más simple para quien lo instala, e invisible para quien usa sus aplicaciones.** Lo pidió el propietario el 2026-12-22 ([branding.py](../oidc/branding.py), [entry.py](../core/entry.py), [services.py](../installation/services.py); [test_own_applications.py](../tests/test_own_applications.py), [test_setup_page.py](../tests/test_setup_page.py)).

- **Portada pública en `/`**, con enlaces a la consola, Swagger, ReDoc y las guías. El esquema de la API y su documentación dejan de pedir sesión: son iguales en todas las instalaciones y ya están en el repositorio. Los datos siguen pidiéndola.
- **Enlace en el arranque:** sin inicializar, cada arranque local emite un código y lo escribe en los registros dentro de un enlace. Cambia lo que descartaba el [ADR-10](#adr-10), solo ahí: sin `KRONIAM_PROFILE=production`, sin URL pública HTTPS y sin código montado. Quien lea esos registros antes de que se cree la cuenta puede crearla; en un equipo propio es quien lo arrancó. Caduca a los 30 minutos, vale una vez y no sale en los registros JSON.
- **Aplicación propia (`first_party`):** el acceso muestra su nombre, no hay página de permiso y la salida con el ID Token de esa persona no pregunta. El permiso queda anotado y se puede retirar en la cuenta. Solo la marca quien gestiona las aplicaciones de toda la plataforma, nace desactivada y cada cambio se audita.
- **Lo que protege:** solo se muestra un nombre, nunca un logotipo ajeno, y solo para un cliente activo de una aplicación propia. Una página sin servidor que vuelve a `http://localhost` sigue confirmando (RFC 8252, 8.6). Con varias organizaciones se elige una.
- **Descartado:** que la primera visita cree al administrador sin código, porque el puerto puede verse desde la red; que cada organización marque las suyas, que podrían hacerse pasar por otra.
- **Sin cubrir:** la cuenta personal, las invitaciones y los enlaces de correo abiertos en otro navegador llevan la marca de KronIAM.

## ADR-26

**Git Flow de Blandskron (BLK-ENG-001 v1.0), perfil A, con `develop` como excepción.** Lo pidió el propietario el 2026-12-23. El detalle está en [CONTRIBUTING.md](../CONTRIBUTING.md) y lo comprueban [pr.yml](../.github/workflows/pr.yml) y las reglas de GitHub.

- **La excepción:** el estándar tiene `main` como única rama permanente y admite `develop` solo documentada. Aquí cada cambio de `main` publica `latest`; con `develop` se integran varias tareas antes de publicarla.
- **Promoción:** tarea → `develop` por *squash*; `develop` → `main` por *merge*, que conserva la relación entre las dos. **Sincronización:** tras un `hotfix/`, un PR de `main` a `develop`.
- **Revisión:** el 2027-06-23, o antes si `develop` se separa más de una semana de `main` o si `latest` deja de publicarse sola.
- **Perfil A:** hay un solo mantenedor. El B, que el estándar pide para código abierto en equipo, exige una aprobación independiente que hoy nadie puede dar. Se cambia al haber otro mantenedor.
- **Lo que no se sigue del estándar:** las doce *skills* para agentes de su Anexo A. Los secretos los busca y bloquea GitHub al subir, no la CI.

**GitHub Packages** se publica desde el mismo día como copia firmada; Docker Hub sigue siendo el registro de las guías.

## ADR-27

**Un servicio o un agente es un cliente de la aplicación cuya API llama, y solo vale para ella.** Implementada el 2026-12-23 ([machines.py](../applications/machines.py), [validator.py](../oidc/validator.py), [uris.py](../applications/uris.py); [test_machines.py](../tests/test_machines.py), [test_resources.py](../tests/test_resources.py)).

- **Dónde se registra:** en la aplicación dueña de la API, así que decide quien responde de ella y no hace falta una autorización cruzada. Quien llama a dos APIs tiene dos identidades. **Descartado:** una identidad con una lista de destinos, que al filtrarse los abriría todos.
- **Qué puede hacer:** lo dicen los roles de esa aplicación, que concede quien los concede a las personas. No hay `scope`: una petición no pide permisos. En KronIAM no puede nada, ni preguntar por tokens ajenos.
- **Organización:** la dueña de la aplicación, siempre. Trabajar en otra exigiría que esa lo autorizara.
- **`sub`** es su `client_id` (RFC 9068, 2.2, para `client_credentials`), y `subject_type` distingue `person`, `service` y `agent`. Un token así solo existe si la dueña de la API lo registró: nadie los recibe por actualizar.
- **Agente:** responsable activo y caducidad de hasta 365 días, exigidos también por la base. Si el responsable se suspende, se da de baja o sale de la organización, se desactiva en la misma transacción y no vuelve solo.
- **Revocar es inmediato:** cambiar el secreto o desactivarlo borra lo emitido. La emisión comprueba el secreto otra vez con el turno del cliente, para que no salga nada después.
- **Recurso canónico:** servidor en minúsculas y sin puerto por defecto; la ruta se respeta, también la barra final. Los de antes se comparan así, pero **no se reescriben**: sus APIs comparan `aud` con lo que ya reciben.
- **`requires_resource`** es de cada aplicación y nace apagado: exigirlo a todas rompería a quien hoy entra sin él. Para servicios y agentes es obligatorio siempre.
- **RFC 9728:** los metadatos de `/api/v1/` se anuncian en su 401. La consola y el resto de la API siguen con sesión.

## ADR-28

**Alta directa desde una aplicación, con `prompt=create`.** Lo pidió el propietario el 2026-12-23. Sigue [Initiating User Registration via OpenID Connect 1.0](https://openid.net/specs/openid-connect-prompt-create-1_0.html), final desde diciembre de 2022 ([views.py](../oidc/views.py), [test_direct_signup.py](../tests/test_direct_signup.py)).

- **Solo con el registro abierto en uso** se anuncia en `prompt_values_supported` y se acepta. Si no, responde `invalid_request` al retorno, como ante cualquier valor desconocido.
- **Con una sesión abierta**, que la especificación no trata: se muestra la página de permiso, con la cuenta con la que se va a entrar, también a una aplicación propia o con permiso previo. Entrar en silencio daría una cuenta que quizá no quería; cerrar la sesión permitiría a cualquier web echar a la persona. Si no era esa cuenta, sale desde ahí y la página de acceso la lleva de vuelta a la aplicación.
- **Va solo.** La especificación recomienda no combinarlo y con `none` se contradice. Se rechaza cualquier combinación en vez de inventar un orden.
- **La petición espera sin `create`** en la dirección y en la cookie que ya recordaba la entrada (ADR-25). Al volver se comprueba entera, retorno incluido, y no depende de que el registro siga activo.
- **No inicia sesión al terminar:** la persona escribe la contraseña que acaba de fijar, como hasta ahora. Toda entrada sigue pasando por `accounts.services.enter`.

## ADR-29

**Las capacidades se configuran también con un archivo: `kroniam config apply`.** Lo pidió el propietario el 2026-12-23 ([manifest.py](../capabilities/manifest.py), [test_config_apply.py](../tests/test_config_apply.py)).

- **Los servicios son los de la consola,** con sus validaciones, límites y auditoría, y `actor=cli`. El archivo no lleva secretos: nombra los archivos montados.
- **Se prueba antes de guardar.** La prueba habla con otro servidor y no cabe en una transacción; después, todo se escribe en una sola, y solo se activa si lo guardado es exactamente lo probado. Un fallo deja un evento de auditoría y nada más.
- **Lo que no está en el archivo se conserva y se avisa,** como en `register-application`. No hay `--prune`: para apagar algo se escribe `enabled = false`.
- **Los proveedores externos quedan pendientes** de una persona: su prueba es entrar en ellos. **Descartado:** activarlos sin prueba, que rompería la regla de la consola, y sondear su extremo de tokens con un código falso, que no demuestra que la vuelta funcione.

## ADR-30

**Los fallos primero, y lo publicado no se rompe.** Lo pidió el propietario el 2026-12-24, para integrar KronIAM en KronDocs, KronFlow y KronLearn sin cambiarlo. El 2026-12-31 pidió que además evolucione ([ADR-31](#adr-31)): lo nuevo se suma, y esto sigue valiendo.

- **Orden:** un fallo de seguridad va antes que todo. Después, el mantenimiento y lo que necesite una aplicación ya integrada. Al final, los pasos de la evolución, en el orden del [roadmap](13-roadmap.md) y cumplida su condición.
- **El [contrato](guias/contrato.md) solo se amplía** dentro de la misma versión mayor: actualizar no obliga a tocar una aplicación.
- **PKCE sigue siendo obligatorio para todos,** también con secreto (RFC 9700 lo recomienda). El plan básico de la suite de conformidad seguirá sin pasar, y se dice.
- **La clave de Identity Bridge** se trata como comprometida, se usara o no ([seguridad](08-seguridad.md#clave-comprometida-de-las-referencias)).

Lo que se dejó fuera entonces y sigue fuera:

| Fuera | Por qué | Se revisa si |
|---|---|---|
| Claves de API | Las sustituyen las cuentas de servicio, que caducan, se revocan y tienen roles | — |
| Grupos en el token | Una aplicación decide con roles y permisos, que ya recibe. Los grupos son cosa de quien administra | Una aplicación integrada no puede resolverlo con ellos |
| Permisos sobre un recurso concreto, como «editar el documento 42» | Los conoce la aplicación, no KronIAM. KronDocs y KronFlow guardan los suyos | — |
| Registro dinámico de clientes | La [especificación MCP](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization/client-registration) de julio de 2026 lo declara obsoleto, y dejaría registrarse a cualquiera | — |
| SAML, SCIM, LDAP, SSO por organización y motores externos de permisos | Nadie integrado los usa | Un cliente lo exige |
| Facebook y enlace mágico | Ya hay contraseña, passkeys, código por correo y cuatro proveedores | — |
| A2A | Su soporte en Agnara es provisional y no hay con quién probarlo | Un agente externo que lo hable |

## ADR-31

**Todo lo que hacen sus páginas se puede hacer por API, desde un front propio en el mismo origen.** Lo pidió el propietario el 2026-12-31: KronIAM debe servir como IAM y como autenticación corriente, también en una red privada, con las pantallas de quien lo usa y para personas y agentes ([guía](guias/front.md), [api/](../api/operations.py); [test_parity.py](../tests/test_parity.py), [test_own_front.py](../tests/test_own_front.py)).

- **Tres formas que se combinan:** con sus páginas, por OpenID Connect; con un front propio, por la API; y sin nadie delante, para servicios y agentes. Es la misma instancia, con las mismas reglas.
- **La sesión, en una cookie que la página no lee.** El front y la API comparten origen, detrás del mismo servidor web, y cada cambio lleva un token CSRF. **Descartado:** devolver tokens a la página, que quien ejecute algo en ella se llevaría; CORS con credenciales, que abre la API a otros orígenes; el flujo de contraseña de OAuth, que RFC 9700 prohíbe.
- **La API ya no es de solo lectura.** Lo era porque, con la sola sesión, un cambio sensible se saltaría la confirmación de la contraseña. Ahora la pide donde la pide la consola (`confirmation_required`), y usa sus mismos servicios, límites y auditoría.
- **Una sola declaración por operación** ([operations.py](../api/operations.py)): de ella salen quién puede llamarla, qué se comprueba, el esquema y `x-kroniam`, que dice a un agente qué hace antes de llamarla. La documentación no puede decir otra cosa que el código.
- **No se queda atrás:** una página nueva sin su operación rompe la suite, salvo con un motivo escrito.
- **Quien sirve el front es de confianza,** porque ve la contraseña mientras se escribe y actúa como la persona. Es solo para aplicaciones propias; a las demás, OpenID Connect.
- **Riesgo aceptado:** quien consiga ejecutar código en ese front hace lo que pueda hacer quien lo está usando. Lo limitan la cookie, que no puede llevarse, la contraseña ante lo sensible y la política de contenido del [ejemplo](../examples/propio/Caddyfile).
- **Permisos de cada aplicación.** Quien la administra los define, como `facturas:leer`, y los reparte en roles. KronIAM los comunica en la introspección, en `userinfo` y en `me/access/`, calculados al preguntar; no en el ID Token, que no se puede retirar. No decide nada con ellos.
- **Lo que solo se hace en el servidor:** crear al primer propietario, recuperar el acceso, copiar, importar personas y rotar las claves de firma. Exigen controlar la máquina, y así una sesión robada no llega a ellos.
- **Qué no cambia:** nada viene activado ni con credenciales, y ni el registro ni una invitación dan permisos en KronIAM.
