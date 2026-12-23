# 13. Roadmap

Solo lo pendiente. Lo hecho está en [ESTADO](ESTADO.md#hecho); lo publicado, en el [registro de cambios](../CHANGELOG.md) y en [imagen](09-imagen-y-operacion.md#versiones-publicadas). Sin fechas: no hay velocidad medida. Las estimaciones son Fibonacci relativas, **no compromisos ni horas**.

## Orden

| Etapa | Al terminar se puede… | Versión | Puntos |
|---|---|---|---|
| T1-18 | Confiar en que las guías bastan para integrar una aplicación real | 1.0.x | 1 |
| E6 | Dar identidad a servicios y agentes, y proteger un servidor MCP | 1.1 | 66 |
| E7 | Delegar en un agente con aprobación humana | 1.2 | 34 |
| E8 | Operar con réplicas, SSO empresarial y SCIM. Se elige por demanda | 1.3+ | 79 |
| Con personas | Saber cuánto tarda y cómo se oye | — | 2 |

E7 depende de E6. E6 y E8 no dependen de nada pendiente. Se trabaja por paquetes: cada tarea conserva sus criterios, y las suites completas se ejecutan una vez, al final.

**Regla de salida común:** suite verde en SQLite y PostgreSQL, documentación y [estado](ESTADO.md) actualizados y recorrido demostrado con la imagen, no solo en desarrollo. Publicar una versión estable exige autorización del propietario; `latest` la tiene.

## Prioridades

De la auditoría del 2026-12-23 para ecosistemas de agentes, que leyó también cómo usan KronIAM KronDocs, KronRAG y KronLLM. Ordenan lo que ya estaba previsto y añaden las tareas marcadas con **+**. La prioridad decide el orden dentro de cada etapa; las dependencias mandan.

| Prioridad | Tareas | Por qué |
|---|---|---|
| **P0 Seguridad** | T6-01, T6-05, T6-04, **+**[T6-09](#t6-09--canje-de-tokens-entre-servicios), **+**[T6-10](#t6-10--auditar-los-accesos-denegados) | Sin ellas, un servicio que llama a otro reenvía el token de la persona o usa una clave fija |
| **P1 Contratos e interoperabilidad** | **+**[T6-11](#t6-11--contrato-de-permisos-para-el-ecosistema), T6-06, T6-02, **+**[T6-12](#t6-12--tokens-ligados-a-quien-los-usa), T6-08 | Que cada proyecto no invente su propia lectura de los permisos |
| **P2 Operación y escala** | [T8-08](#t8-08--trazas-y-métricas), **+**[T8-13](#t8-13--rotar-un-secreto-sin-corte), T8-01, T8-02 | Seguir una petición entre servicios y cambiar credenciales sin parar |

El resto de E6, E7 y E8 no cambia de orden.

## T1-18 · Validación con agentes (1 punto)
- **Problema:** nadie ajeno al desarrollo ha seguido las guías ni ha integrado la última versión en una aplicación real.
- **Criterios de aceptación:**
  - Un agente sin contexto previo instala KronIAM solo con las guías y lo integra, en KronFlow y en KronDocs, con un informe en cada uno.
  - Los fallos graves de KronIAM o de sus guías se corrigen, con prueba.
  - El resultado se anota como validación con agentes, no con personas.

## E6. Servicios, agentes y MCP

- **Objetivo observable:** un cliente MCP que no usa Agnara obtiene un token de KronIAM para un servidor MCP de ejemplo, y otro servidor lo rechaza.
- **Depende de:** E3.
- **Riesgos:** especificación MCP y CIMD en cambio (versión fijada, etiqueta experimental); dependencia de Agnara (solo T6-07).
- **Documentación:** proteger un servidor MCP; cuentas de servicio.

| ID | Tarea y resultado | Depende | Criterios de aceptación | Est. |
|---|---|---|---|---|
| T6-01 | Cuentas de servicio | — | `client_credentials`, alcance y audiencia limitados; caducidad; rotar el secreto y revocar son inmediatos; un token para un recurso se rechaza en otro; ejemplo documentado | 5 |
| T6-02 | Autenticación asimétrica de cliente | T6-01 | Confirmada en versión publicada de DOT, o informe de aplazamiento | 5 |
| T6-03 | Claves de API | T6-01 | Hash, prefijo, caducidad, rotación; autentican de verdad; limitadas a un recurso; revocar conserva el rastro | 5 |
| T6-04 | Identidades de agente | T6-01 | Responsable activo obligatorio; al desactivarlo, el agente se suspende | 5 |
| T6-05 | Recursos MCP y audiencia | T6-01 | Sin `resource` válido no hay token; `iss` presente; el recurso se guarda en forma canónica y dos que solo difieren en mayúsculas del servidor o en el puerto por defecto son el mismo; `/api/v1/` publica sus metadatos RFC 9728 y los anuncia en el 401 | 5 |
| T6-06 | CIMD experimental | T6-05 | Lista de dominios; batería SSRF; apagado por defecto; se descarga por `core.outbound`, no con el cliente de DOT; el `client_id` del documento es idéntico a su URL; el registro dinámico (RFC 7591) sigue sin ruta | 5 |
| T6-07 | Herramientas MCP de consulta con Agnara | T6-04, T6-05 | Extra opcional; la suite base pasa sin él; mismos permisos que la consola | 8 |
| T6-08 | Guía y prueba con cliente MCP oficial | T6-05 | Pasa en CI sin Agnara instalada | 5 |
| T6-09 | Canje de tokens entre servicios | T6-01, T6-05 | [Ficha](#t6-09--canje-de-tokens-entre-servicios) | 8 |
| T6-10 | Auditar los accesos denegados | — | [Ficha](#t6-10--auditar-los-accesos-denegados) | 5 |
| T6-11 | Contrato de permisos para el ecosistema | T6-05 | [Ficha](#t6-11--contrato-de-permisos-para-el-ecosistema) | 5 |
| T6-12 | Tokens ligados a quien los usa | T6-02 | [Ficha](#t6-12--tokens-ligados-a-quien-los-usa) | 5 |

### T6-09 · Canje de tokens entre servicios

- **Problema:** no hay forma de llamar a otra aplicación en nombre de una persona sin reenviar su token. KronDocs lo hace hoy: su orquestador de agentes envía el token de la persona a su servidor MCP y a los de búsqueda, acceso y exportación. Todos aceptan la misma audiencia, así que cualquiera de ellos, comprometido, actúa como la persona en los demás. Hacia KronRAG y KronLLM solo queda una clave fija, que no dice quién pregunta.
- **Diseño:** RFC 8693 en `/oauth/token`.
  - Lo pide un cliente confidencial de la aplicación de la audiencia del token recibido, con `resource` de **otra** aplicación. Nadie canjea un token que no era para él.
  - Una organización autoriza cada par origen → destino, como ya hace con el directorio ([ADR-23](06-decisiones.md#adr-23)). Sin esa fila, se deniega.
  - El token nuevo conserva `sub` y `organization`, tiene **una** audiencia, dice en `act` qué servicio actúa, no caduca más tarde que el original y no lleva renovación. Sus `roles` son los de la persona en el destino.
  - Se une al original: revocarlo, suspender a la persona o retirar la autorización lo anula en la siguiente introspección.
- **Antes de escribir código:** decidir en un ADR de dónde sale el protocolo. DOT 3.4.2 y oauthlib 4 no lo traen. Los tokens son opacos, así que no hace falta criptografía propia, pero sí un tipo de concesión sobre las piezas de oauthlib: se propone primero a DOT.
- **Criterios de aceptación:** el token canjeado vale en el destino y en ningún otro sitio, tampoco en el origen; no amplía roles, organización ni duración; el canje queda en la auditoría con persona, servicio y destino; el descubrimiento lo anuncia solo si está activo.
- **Pruebas obligatorias:** canjear un token ajeno, caducado, revocado o sin audiencia; pedir un destino no autorizado o de otra organización; encadenar canjes; canjear y revocar a la vez; suspender a la persona entre medias. En SQLite y PostgreSQL.

### T6-10 · Auditar los accesos denegados

- **Problema:** la auditoría tiene el resultado «Denegado», pero solo lo usa `token.replayed`. Un 403 o un 404 por falta de permiso deja una línea en los registros sin decir quién, y una introspección para otra audiencia responde 200 con `active: false`: probar tokens robados contra varias API no se nota.
- **Diseño:** un hecho `access.denied`, escrito en `permission_required`, `HasDeclaredAccess` y la introspección, solo si quien pide está identificado: una persona con sesión o un cliente con su secreto. Lleva el permiso, el patrón de la ruta y la organización, nunca la ruta real ni el token. Se agrupa por quién, qué y ventana de 15 minutos, con un contador en la tabla de límites. Lo anónimo queda en los registros: si se auditara, cualquiera podría llenar la base.
- **Criterios de aceptación:** cada denegación identificada se encuentra en la consola y en la API; mil iguales seguidas dejan un hecho por ventana; la respuesta no cambia ni tarda de forma distinta, así que sigue sin revelar si algo existe.
- **Pruebas obligatorias:** cada ruta con permiso de `test_contract.py` deja su hecho; una ráfaga desde 4 procesos; un token de otra audiencia; ningún dato personal ni token en los detalles.

### T6-11 · Contrato de permisos para el ecosistema

- **Problema:** la introspección da `sub`, `organization` y `roles`, pero no los grupos ni permisos por recurso, y nada fija cómo se convierten en una lista de acceso. KronRAG filtra por `principals`, que escribe quien llama; quiere que salgan del token (su T4-04). KronDocs vacía los roles de KronIAM y guarda los suyos, y sus subagentes comparten la identidad de la persona.
- **Diseño:** una sección versionada del contrato, con su esquema JSON.
  - Claim `groups`, con alcance propio: identificadores de los grupos de la persona **en esa organización**, solo si la organización lo permite a esa aplicación, porque dice cómo se organiza por dentro.
  - Correspondencia fija con principales de texto: `user:<sub>`, `group:<id>`, `role:<código>`, siempre dentro de `organization`. Es lo que KronRAG guarda en `allowed_principals`.
  - Permisos `código:recurso:acción` que cada aplicación declara en su manifiesto y asocia a sus roles, en un campo `permissions` de la introspección. Una herramienta declara el que necesita.
  - Para un subagente, los permisos efectivos son la intersección de T7-01, calculada en KronIAM. Un modelo nunca los elige.
  - Un límite de grupos por respuesta y un aviso explícito al superarlo: una lista recortada en silencio daría permisos equivocados.
- **Criterios de aceptación:** un ejemplo busca documentos con esos principales sin leer ninguno de la petición; salir de un grupo se nota en la siguiente introspección; un consumidor anterior sigue funcionando sin cambios; ampliar el contrato no exige una versión mayor.
- **Pruebas obligatorias:** la respuesta contra su esquema; dos organizaciones con grupos y roles del mismo nombre no se mezclan; una aplicación sin permiso no ve grupos; el número de consultas por introspección sigue acotado.

### T6-12 · Tokens ligados a quien los usa

- **Problema:** los tokens son al portador: quien copia uno lo usa hasta 10 minutos, o hasta que se revoque.
- **Diseño:** DPoP (RFC 9449) para frontends y agentes; mTLS (RFC 8705) para servicios que ya tengan certificados, incluidos los X.509 de SPIFFE. La huella de la clave se guarda con el token y sale en `cnf` al introspeccionar. Opcional por cliente. Con mTLS, el certificado llega de un proxy de `KRONIAM_TRUSTED_PROXIES`, nunca de una cabecera cualquiera.
- **Condición:** que lo ofrezca una biblioteca establecida. DOT 3.4.2 y oauthlib 4 no lo traen; sin ella, el resultado es un informe de aplazamiento, como en T6-02.
- **Criterios de aceptación:** un token ligado, copiado sin su clave, no vale en `userinfo` ni en la API de KronIAM; la introspección da `cnf` para que lo compruebe cada API; los clientes que no lo piden no cambian.
- **Pruebas obligatorias:** prueba repetida, de otra URL, de otro método, caducada o firmada con otra clave; cabecera de certificado enviada por quien no es el proxy.

## E7. Delegación, aprobación y A2A

- **Objetivo observable:** un agente pide suspender a un usuario; una persona ve la operación exacta, la aprueba y queda constancia de los tres papeles.
- **Depende de:** E6.
- **Riesgos:** fatiga de aprobación (pocas operaciones y claras); A2A provisional en Agnara (aislado).

| ID | Tarea y resultado | Depende | Criterios de aceptación | Est. |
|---|---|---|---|---|
| T7-01 | Delegaciones | T6-04 | Permiso efectivo por intersección; pierde alcance si la persona lo pierde | 8 |
| T7-02 | Aprobaciones ligadas a operación | T7-01 | Cambiar un argumento o repetir falla; sobrevive a reinicio | 8 |
| T7-03 | Operaciones administrativas con aprobación por MCP | T7-02, T6-07 | Lista cerrada; sin evidencia, deniega | 5 |
| T7-04 | Guía de KronIAM como esquema de seguridad A2A | T6-05 | Cliente A2A oficial se autentica contra un servicio de ejemplo | 3 |
| T7-05 | Habilidad A2A de consulta | T7-04, T6-07 | Subconjunto declarado; experimental | 5 |
| T7-06 | Pruebas adversarias | T7-03, T7-05 | Inyección de instrucciones, repetición y suplantación no cambian decisiones | 5 |

## E8. Operación avanzada

- **Objetivo observable:** dos réplicas sobre PostgreSQL, una se detiene y las sesiones continúan.
- **Depende de:** E5, hecha. Se elige por demanda, no se hace entera.

| ID | Tarea y resultado | Depende | Criterios de aceptación | Est. |
|---|---|---|---|---|
| T8-01 | Prueba de carga y límites publicados | — | Método y equipo descritos; decide sobre ADR-11 | 5 |
| T8-02 | Varias réplicas | T8-01 | Sesiones, límites y claves coherentes; actualización sin corte | 8 |
| T8-04 | SSO OIDC por organización con dominio verificado | — | Un proveedor no puede afirmar correos de otro dominio | 8 |
| T8-05 | SCIM | — | Alta y baja con dos proveedores; freno ante bajas masivas | 8 |
| T8-06 | SAML como cliente | T8-04 | Primero, evaluación de biblioteca mantenida y tamaño de imagen | 8 |
| T8-07 | Webhooks firmados | — | Reintentos, firma, protección SSRF y de repetición | 8 |
| T8-08 | Métricas y trazas | T8-01 | [Ficha](#t8-08--trazas-y-métricas) | 5 |
| T8-09 | Decisión por relación con motor externo | — | Interfaz probada con OpenFGA o Cerbos; si falla, deniega | 8 |
| T8-10 | Preparar revisión externa de seguridad | — | Alcance, modelo de amenazas e informe público de resultados | 5 |
| T8-11 | Facebook, enlace mágico y API de correo | — | Una guía y una prueba por capacidad | 5 |
| T8-12 | Pasar a Django 6.2 LTS | — | Suite completa y actualización con datos; **antes de abril de 2028**, aunque el resto de E8 espere | 8 |
| T8-13 | Rotar un secreto sin corte | — | [Ficha](#t8-13--rotar-un-secreto-sin-corte) | 3 |

### T8-08 · Trazas y métricas

- **Problema:** hay `request_id` propio en registros y auditoría, y desde la auditoría del 2026-12-23 se anota el `trace_id` de quien llama. No hay tramos: no se ve cuánto tardan la base, el correo o un proveedor, ni cuántos canjes fallan.
- **Diseño:** OpenTelemetry como extra opcional, apagado sin `OTEL_EXPORTER_OTLP_ENDPOINT`. Un tramo por petición, con el patrón de la ruta, y uno por salida en `core.outbound`; `traceparent` no se envía a proveedores externos. Lista de atributos **permitidos**, no de prohibidos: nada de URL completa, cabeceras, cuerpo, SQL con valores, correo ni IP. Métricas de emisión, introspección, denegaciones y límites, sin identificadores de persona.
- **Criterios de aceptación:** una llamada de una aplicación de ejemplo y su introspección salen en la misma traza; sin configurar, la imagen no abre conexiones ni carga el SDK; con el recolector caído, KronIAM responde igual; las métricas no son públicas.
- **Pruebas obligatorias:** recorrido completo con valores centinela en token, código, correo y contraseña, y ninguno en los tramos ni en las métricas; recolector lento o caído; `traceparent` mal formado.

### T8-13 · Rotar un secreto sin corte

- **Problema:** renovar el secreto de un cliente anula el anterior en el acto. Con varios servicios que lo comparten, como los de KronDocs, rotarlo los para hasta que todos lo recarguen, y por eso no se rota.
- **Diseño:** dos secretos por cliente como mucho. Al renovar, el anterior sigue hasta una hora elegida, 24 horas como máximo; «está comprometido» lo anula ya, como en `kroniam keys rotate`. La consola muestra la edad de cada uno y cuándo se usó por última vez.
- **Criterios de aceptación:** durante el plazo valen los dos y después uno; el contrato y el manifiesto no cambian; cada paso queda en la auditoría.
- **Pruebas obligatorias:** canje, renovación e introspección con cada secreto antes y después del plazo; tres renovaciones seguidas; anular el anterior por compromiso.

## Con personas, sin fecha

No bloquean ninguna versión ([ADR-24](06-decisiones.md#adr-24)).

### T1-16 · Prueba con personas (1 punto)
- **Problema:** las promesas de tiempo y de sencillez necesitan personas, no solo pruebas automáticas.
- **Falta:** lo organiza el propietario; no es código.
- **Criterios de aceptación:**
  - [M4](15-pruebas-y-compatibilidad.md#tiempos) con al menos 3 personas que no participaron en el desarrollo, anotado en el informe.
  - Una de ellas completa la guía sin ayuda.
  - Si no se cumple el objetivo, se publica el dato y se revisan la guía o el objetivo.

### T9-06 · Revisión con lector de pantalla (1 punto)
- **Criterio de aceptación:** una persona recorre KronIAM con NVDA y anota los fallos en el [informe](15-pruebas-y-compatibilidad.md#pruebas-con-personas); los graves se corrigen. No se declara conformidad WCAG.
