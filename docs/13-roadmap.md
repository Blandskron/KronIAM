# 13. Roadmap maestro

Sin fechas: no hay velocidad medida. Las estimaciones son Fibonacci relativas (XS=1, S=2, M=3, L=5, XL=8, XXL=13), **no compromisos ni horas**. Ninguna tarea llega a 13: las que lo harían ya están divididas.

## Orden

```mermaid
flowchart LR
  E0[E0 Diseño] --> E1[E1 Arranque]
  E1 --> E2[E2 Identidad y permisos]
  E2 --> E3[E3 OIDC y primera integración]
  E3 --> E5a[E5 primera parte: organizaciones]
  E5a --> E4[E4 Capacidades progresivas]
  E4 --> V1{{Versión 1.0}}
  E3 --> E6[E6 Servicios, agentes y MCP]
  E4 --> E5[E5 segunda parte: invitaciones y políticas]
  E6 --> E7[E7 Delegación, aprobación y A2A]
  E5 --> E8[E8 Operación avanzada]
```

| Etapa | Al terminar se puede… | Versión | Puntos |
|---|---|---|---|
| E0 | Leer y ejecutar este plan | — | hecho |
| E1 | Instalar, crear el administrador, entrar, reiniciar y restaurar | 0.1 | 1 pendiente de 77 |
| E2 | Gestionar personas y roles que se aplican en el servidor | 0.2 | hecho |
| E3 | Usar KronIAM como inicio de sesión de otra aplicación | 0.3 | 49 |
| E5, primera parte | Separar organizaciones, delegar su administración y consultar sus miembros | 0.4 | 26 |
| E4 | Activar correo, Google y MFA desde la consola | 0.5 → 1.0 | 71 |
| E5, segunda parte | Invitar y fijar políticas por organización | 1.1 | 10 |
| E6 | Dar identidad a servicios y agentes, y proteger un servidor MCP | 1.2 | 43 |
| E7 | Delegar en un agente con aprobación humana | 1.3 | 34 |
| E8 | Operar con réplicas, SSO empresarial y SCIM | 1.4+ | 74 |
| E9, transversal | Ver un solo producto, con su identidad, en todas las pantallas | 0.4 → 1.0 | 28 |

E9 no va al final: se reparte entre las demás ([bloques 22 a 24](#bloques-hasta-la-versión-10)).

### Cambios respecto a la hipótesis inicial

| Cambio | Motivo |
|---|---|
| La primera aplicación integrada pasa de E2 a E3 | [ADR-14](06-decisiones.md#adr-14): evita un contrato propio desechable |
| Copia, restauración y SBOM bajan de E8 a E1 | [ADR-15](06-decisiones.md#adr-15) |
| Organización por defecto y aislamiento en E1-E2, interfaz en E5 | Seguridad estructural antes que función |
| Seis tareas de E5 pasan delante de E4 (2026-12-21) | Un consumidor con varias organizaciones las necesita, y fijan el contrato del token ([18](18-sistemas-consumidores.md#versiones-de-la-imagen)) |
| E9, evolución visual, en tres entregas intercaladas (2026-12-21) | Rehacer pantallas una vez y no dos, sin retrasar la 0.3 ([19](19-evolucion-visual.md#orden-y-coste)) |
| E5 y E6 pueden intercambiarse | E6 necesita E3, no varias organizaciones |

**Regla de salida común:** suite verde en SQLite y PostgreSQL, sin regresiones, documentación y [estado](ESTADO.md) actualizados y recorrido demostrado con la imagen, no solo en desarrollo.

## Bloques hasta la versión 1.0

Se trabaja por bloques desde el 2026-12-20. Las 37 tareas pendientes (175 puntos) caben en 14 bloques, **en el orden de la tabla** y sin romper dependencias; el número solo identifica al bloque. Cada tarea conserva sus criterios; se comparte la entrega, la verificación y el commit. Un bloque se separa si crece demasiado para revisarse de una vez.

| Bloque | Etapa | Entrega | Tareas | Puntos | Versión al cerrarlo |
|---|---|---|---|---|---|
| 5 | E1 | Prueba con personas; la organiza el propietario y no bloquea lo demás | T1-16 | 1 | — |
| 12 | E3 | Ciclo de los tokens | T3-05, T3-06, T3-10 | 13 | — |
| 13 | E3 | Registro de aplicaciones y red interna | T3-07, T3-12, T3-13 | 15 | `0.3.0.dev1` |
| 14 | E3 | Ejemplos y dos arquitecturas | T3-08, T3-09, T3-14 | 13 | — |
| 15 | E3 | Conformidad OIDC | T3-11 | 8 | `0.3.0` |
| 22 | E9 | Identidad y piezas de interfaz | T9-01, T9-02 | 8 | — |
| 16 | E5 | Varias organizaciones | T5-01, T5-03, T5-04 | 13 | — |
| 17 | E5 | Organización en el token, directorio y aislamiento | T5-06, T5-07, T5-08 | 13 | `0.4.0` |
| 23 | E9 | Tema único y pantallas | T9-03, T9-04, T9-05 | 15 | — |
| 18 | E4 | Capacidades, correo y registro | T4-02, T4-03, T4-04, T4-13 | 21 | — |
| 19 | E4 | Google e importación | T4-01, T4-06, T4-14 | 19 | `0.5.0` |
| 20 | E4 | MFA y passkeys | T4-05, T4-08, T4-11, T4-12 | 16 | — |
| 21 | E4 | Otros proveedores, datos y migración | T4-07, T4-09, T4-10 | 15 | `0.6.0` |
| 24 | E9 | Verificación visual y accesible | T9-06 | 5 | — |

Publicar cada versión exige autorización del propietario. El resto de E5 y E6 a E8 se agruparán al llegar: dependen de lo que se aprenda antes, y E8 se elige por demanda.

## E1. Arranque

- **Objetivo observable:** una persona con Docker instala, crea su cuenta y entra en la consola; tras reiniciar, todo sigue ahí.
- **Excluye:** alta de más usuarios, OIDC, correo, MFA, publicación de la imagen.
- **Depende de:** nada. P-01 y P-02 bloquean publicar, no construir.
- **Detalle completo:** [backlog del primer hito](14-backlog-hito-1.md).
- **Riesgos:** servidor web sin soporte declarado en Python 3.14 (se prueba en T1-12, con alternativa); cambios del sistema de diseño alfa (capa propia).

## E2. Identidad local, roles y permisos

- **Objetivo observable:** el propietario crea a Ana y a Luis con roles distintos; cada uno ve solo lo suyo, también si llama a la API directamente. Suspender a Luis cierra su sesión.
- **Excluye:** interfaz de varias organizaciones, correo, roles de aplicación externa.
- **Depende de:** E1.
- **Documentación:** conceptos de roles, API v1.

Todas sus tareas están hechas; la evidencia, en [ESTADO](ESTADO.md#hecho). La API v1 es de solo lectura hasta que haya tokens ([12](12-interfaces-y-documentacion.md#api)).

## E3. Proveedor OIDC y primera integración

- **Objetivo observable:** una aplicación Django ajena inicia sesión con KronIAM usando una biblioteca estándar, recibe sus roles y pierde el acceso al suspender al usuario.
- **Excluye:** registro dinámico, access token JWT, proveedores externos.
- **Depende de:** E2.
- **Riesgos:** [carencias de DOT](17-prueba-dot.md#carencias-y-dónde-se-cierran), repartidas entre las tareas y parte de sus criterios; issuer distinto entre contenedores (T3-08).
- **Documentación:** protocolo, producción y cuatro quickstarts.

T3-01 a T3-04 están hechas; la evidencia, en [ESTADO](ESTADO.md#hecho).

| ID | Tarea y resultado | Depende | Componentes | Criterios de aceptación | Est. |
|---|---|---|---|---|---|
| T3-05 | Claims mínimos, roles por aplicación y audiencia | — | oidc, authorization | Rol de aplicación asignado por organización, con caducidad y sin escalada; una aplicación no ve roles de otra; token de A rechazado para B | 5 |
| T3-06 | Renovación, revocación e introspección | T3-05 | oidc | Cumple el [contrato](18-sistemas-consumidores.md#contrato-de-introspección) y su latencia está medida; reutilizar renovación revoca la familia, y repetir un código, lo que emitió; usuario suspendido queda inactivo en la siguiente introspección | 5 |
| T3-07 | Registrar aplicación desde la consola | — | console | Tipos web, frontend y API; muestra issuer y retornos con copia; definir roles y asignarlos | 5 |
| T3-08 | Quickstart Django, red local y medición M5 | T3-06, T3-07, T3-13 | ejemplos | Funciona con la aplicación en contenedor y fuera de él; biblioteca OIDC de terceros; tiempo registrado | 5 |
| T3-09 | Quickstarts FastAPI, frontend y uno que no sea Python | T3-08 | ejemplos | Cada uno corre en CI contra la imagen; el del navegador canjea su código en `/oauth/token` desde otro origen (CORS), que hoy no se permite | 5 |
| T3-10 | Cierre de sesión iniciado por la aplicación | T3-06 | oidc | Retorno registrado; sin redirección abierta | 3 |
| T3-11 | Suite de conformidad OIDC y guía de producción | T3-09, T3-10, T3-14 | oidc, operación | Resultado publicado íntegro, con fallos si los hay; Compose con TLS probado. **Pasarla no es estar certificado** | 8 |
| T3-12 | Registrar una aplicación desde la terminal | T3-05 | applications, installation | Un manifiesto sin secretos declara aplicación, roles y clientes; repetirlo no cambia nada y dice qué cambió; no retira nada sin pedirlo. El secreto se lee de un archivo o se escribe una vez en uno protegido. `create-owner` distingue "ya inicializada" de un fallo. Auditado con `actor=cli`; probado en los dos motores y sobre la imagen | 5 |
| T3-13 | Dirección interna para contenedores | — | core, oidc | [ADR-16](06-decisiones.md#adr-16): por ella solo responden los extremos entre servidores y el issuer no cambia; consola y acceso, 400. Navegador y API en red Docker separada, sobre la imagen | 5 |
| T3-14 | Publicar `amd64` y `arm64` bajo una etiqueta | — | operación | Un índice con las dos imágenes que probó la CI, cada una con su SBOM; metadatos OCI; la etiqueta de licencia espera a P-01. El script no publica sin confirmación | 3 |

## E4. Capacidades progresivas y versión 1.0

- **Objetivo observable:** desde la consola se activa Google en pasos guiados, con prueba previa; un error de configuración no deja fuera al administrador.
- **Excluye:** SAML, SCIM, SMS, Facebook, enlaces mágicos.
- **Depende de:** E3.
- **Riesgos:** cuentas externas de prueba necesarias (se piden al propietario); vinculación insegura (reglas fijas y pruebas).
- **Documentación:** guías de proveedor, correo, MFA y migración a PostgreSQL.

| ID | Tarea y resultado | Depende | Componentes | Criterios de aceptación | Est. |
|---|---|---|---|---|---|
| T4-01 | Prueba de allauth: `account`, `mfa` y `socialaccount` | T3-06 | accounts | Informe: convivencia con el acceso propio, cifrado del TOTP, repetición entre procesos, vinculación | 3 |
| T4-02 | Motor de capacidades: estados, revisiones, precedencia | T3-06 | capabilities | Los siete estados se calculan; volver atrás funciona; ningún secreto en respuestas, registros ni auditoría | 8 |
| T4-03 | Correo SMTP con prueba | T4-02 | capabilities | Prueba solo al correo del administrador que la pide; fallo mostrado sin credenciales | 3 |
| T4-04 | Verificación y recuperación | T4-03 | accounts | Un uso, caducidad, respuesta idéntica, no salta el MFA | 5 |
| T4-05 | TOTP y códigos de recuperación | T4-01, T4-02 | accounts | Código no reutilizable entre procesos; política obligatoria sin bloquear a nadie | 5 |
| T4-06 | Google con asistente y vinculación segura | T4-01, T4-02 | accounts, console | Correo coincidente **no** vincula; la prueba no crea usuario; se identifica por `sub` | 8 |
| T4-07 | GitHub, Microsoft y OIDC genérico | T4-06 | accounts | Alcances mínimos; descubrimiento protegido contra SSRF | 5 |
| T4-08 | Passkeys | T4-05 | accounts | Alta y acceso en dos navegadores; aviso si la URL no lo permite | 5 |
| T4-09 | Paso de SQLite a PostgreSQL | T3-11 | operación | Mismos recuentos y `sub`; clientes siguen funcionando; vuelta atrás documentada | 5 |
| T4-10 | Exportar y anonimizar la propia cuenta | T4-04 | account_portal | Exportación completa; auditoría seudonimizada; el último propietario no puede borrarse | 5 |
| T4-11 | Prevención de bloqueo y `restore-local` | T4-05, T4-06 | capabilities | Se rechaza todo cambio que deje sin acceso al último propietario | 3 |
| T4-12 | Código por correo | T4-04 | accounts | Límite de envíos; no se presenta como segundo factor si el correo permite recuperar la contraseña | 3 |
| T4-13 | Registro abierto opcional | T4-04 | accounts, capabilities | Apagado por defecto; exige correo verificado; respuesta idéntica exista o no la cuenta; límite de altas; nunca concede roles de plataforma ni de administración | 5 |
| T4-14 | Importar identidades desde la terminal | T4-01, T4-04, T4-06, T5-01 | accounts, organizations, installation | `kroniam import-users` con un JSONL neutro: personas, organizaciones, membresías y vínculos (emisor, `sub`). Ensayo sin escribir; todo o nada; repetible; informa de cada conflicto; devuelve la correspondencia de identificadores. Rechaza contraseñas y secretos | 8 |

**Para llamar 1.0:** E1-E4, E9 y la primera parte de E5 cerradas, conformidad OIDC publicada, actualización 0.3 → 1.0 probada con datos, licencia y `SECURITY.md`, y estado de la revisión externa declarado.

## E5. Organizaciones y administración delegada

- **Objetivo observable:** dos organizaciones con administradores propios que no ven nada la una de la otra.
- **Depende de:** E3. Las invitaciones (T5-02) y las políticas (T5-05) esperan a E4 y salen en 1.1; el resto va antes, en 0.4.
- **Riesgo:** cruce de datos; toda la suite se ejecuta con dos organizaciones.
- **Documentación:** modelo multiorganización y guía SaaS.

| ID | Tarea y resultado | Depende | Criterios de aceptación | Est. |
|---|---|---|---|---|
| T5-01 | Crear y suspender organizaciones; selector | — | Activarlo no migra filas; suspender corta el acceso | 5 |
| T5-02 | Invitaciones | T5-01, T4-03 | Hash, caducidad, un uso, correo coincidente; pasa la batería de T5-06 | 5 |
| T5-03 | Grupos con roles | T5-01 | Salir del grupo retira el permiso al momento | 3 |
| T5-04 | Administrador de organización | T5-01 | No alcanza plataforma ni otra organización; último propietario protegido | 5 |
| T5-05 | Políticas por organización | T5-04, T4-05 | Solo restringen; nunca relajan la instancia | 5 |
| T5-06 | Batería completa de aislamiento | T5-03, T5-04, T5-07, T5-08 | Cada endpoint, vista y token probado entre dos organizaciones | 5 |
| T5-07 | Organización en tokens | T5-01, T3-05 | Solo la elegida en ese acceso, entre las que tienen habilitada la aplicación; suspenderla o salir de ella inactiva el token | 3 |
| T5-08 | Directorio de miembros para aplicaciones | T5-01, T3-06 | `GET /api/v1/organizations/{id}/members/` con `client_credentials` y audiencia de KronIAM; exige `kroniam:members:read` concedido a la aplicación y que la organización la tenga habilitada; otra organización, 404; devuelve `sub`, nombre, correo y estado, paginado | 5 |

## E6. Servicios, agentes y MCP

- **Objetivo observable:** un cliente MCP que no usa Agnara obtiene un token de KronIAM para un servidor MCP de ejemplo, y otro servidor lo rechaza.
- **Depende de:** E3 y T4-02 (activación).
- **Riesgos:** especificación MCP y CIMD en cambio (versión fijada, etiqueta experimental); dependencia de Agnara (solo T6-07).
- **Documentación:** proteger un servidor MCP; cuentas de servicio.

| ID | Tarea y resultado | Depende | Criterios de aceptación | Est. |
|---|---|---|---|---|
| T6-01 | Cuentas de servicio | T3-06, T4-02 | `client_credentials`, alcance y audiencia limitados; revocar es inmediato | 5 |
| T6-02 | Autenticación asimétrica de cliente | T6-01 | Confirmada en versión publicada de DOT, o informe de aplazamiento | 5 |
| T6-03 | Claves de API | T6-01 | Hash, prefijo, caducidad; autentican de verdad; revocar conserva el rastro | 5 |
| T6-04 | Identidades de agente | T6-01 | Responsable activo obligatorio; al desactivarlo, el agente se suspende | 5 |
| T6-05 | Recursos MCP y audiencia | T6-01 | Sin `resource` válido no hay token; `iss` presente | 5 |
| T6-06 | CIMD experimental | T6-05 | Lista de dominios; batería SSRF; apagado por defecto | 5 |
| T6-07 | Herramientas MCP de consulta con Agnara | T6-04, T6-05 | Extra opcional; la suite base pasa sin él; mismos permisos que la consola | 8 |
| T6-08 | Guía y prueba con cliente MCP oficial | T6-05 | Pasa en CI sin Agnara instalada | 5 |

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
- **Depende de:** E5. Se elige por demanda, no se hace entera.
- **Ya hecho:** rotar la clave de firma en caliente, que era T8-03, llegó con T3-04.

| ID | Tarea y resultado | Depende | Criterios de aceptación | Est. |
|---|---|---|---|---|
| T8-01 | Prueba de carga y límites publicados | T3-11 | Método y equipo descritos; decide sobre ADR-11 | 5 |
| T8-02 | Varias réplicas | T8-01 | Sesiones, límites y claves coherentes; actualización sin corte | 8 |
| T8-04 | SSO OIDC por organización con dominio verificado | T5-05, T4-07 | Un proveedor no puede afirmar correos de otro dominio | 8 |
| T8-05 | SCIM | T5-04 | Alta y baja con dos proveedores; freno ante bajas masivas | 8 |
| T8-06 | SAML como cliente | T8-04 | Primero, evaluación de biblioteca mantenida y tamaño de imagen | 8 |
| T8-07 | Webhooks firmados | T5-04 | Reintentos, firma, protección SSRF y de repetición | 8 |
| T8-08 | Métricas y trazas | T8-01 | Sin datos personales; acceso protegido | 3 |
| T8-09 | Decisión por relación con motor externo | T5-03 | Interfaz probada con OpenFGA o Cerbos; si falla, deniega | 8 |
| T8-10 | Preparar revisión externa de seguridad | T3-11 | Alcance, modelo de amenazas e informe público de resultados | 5 |
| T8-11 | Facebook, enlace mágico y API de correo | T4-12, T4-07 | Una guía y una prueba por capacidad | 5 |
| T8-12 | Pasar a Django 6.2 LTS | T3-11 | Suite completa y actualización con datos; **antes de abril de 2028**, aunque el resto de E8 espere | 8 |

## E9. Evolución visual

- **Objetivo observable:** el asistente, el acceso, la cuenta, la consola y las herramientas técnicas muestran KronIAM by BLANDSKRON con las mismas piezas; el tema elegido en una vale en todas.
- **Excluye:** SPA, marca por organización, tema guardado en la cuenta, rediseño de herramientas de terceros.
- **Depende de:** T3-07, para no rehacer Aplicaciones; lo demás es independiente.
- **Ya hecho, no se repite:** tokens y tipografías de KDS, detección del tema del sistema, elección manual con cookie y axe en ambos temas ([punto de partida](19-evolucion-visual.md#de-dónde-se-parte)).
- **Riesgos:** KDS es alfa; falta el logotipo vectorial (P-04).
- **Documentación:** [19](19-evolucion-visual.md) y [ADR-18](06-decisiones.md#adr-18).

Criterio común: ninguna prueba de recorrido, permiso o CSP se relaja, y todo formulario sigue funcionando sin JavaScript.

| ID | Tarea y resultado | Depende | Componentes | Criterios de aceptación | Est. |
|---|---|---|---|---|---|
| T9-01 | Identidad KronIAM by BLANDSKRON | — | core | Logotipo entregado por el propietario, sin deformar ni teñir; la variante correcta en claro, oscuro y tema del sistema, sin parpadeo; una sola mención para el lector de pantalla; icono de pestaña si hay original vectorial. Archivos locales con hash y aviso de marca; todo en una carpeta y una plantilla | 3 |
| T9-02 | Piezas de interfaz y actualización de KDS | — | core | Botón, campo, aviso, estado, tabla, lista vacía, paginación, cabecera de página y confirmación como plantillas propias; una prueba impide clases `k-*` nuevas fuera de ellas, con la lista de pantallas pendientes a la vista. Una orden descarga una versión exacta de KDS, comprueba su integridad y rehace la copia, sin Node | 5 |
| T9-03 | Un solo tema en todas las superficies | T9-02 | core, console, api | Selector compacto con sistema, claro y oscuro, usable con teclado y sin JavaScript; la elección sobrevive a salir y reiniciar el navegador. Django Admin, Swagger UI y ReDoc la siguen, sin selector propio; si una herramienta no admite el oscuro, se fija en claro y se documenta. La CSP no cambia | 5 |
| T9-04 | Asistente, acceso, permiso, cuenta y errores | T9-01, T9-02 | installation, accounts, oidc, account_portal, core | Todas usan las piezas y salen de la lista de pendientes; el permiso sigue mostrando aplicación, organización, datos y destino sin desplegar nada; mismo texto exista o no la cuenta; 320 px sin desbordar | 5 |
| T9-05 | Consola | T9-01, T9-02, T3-07 | console | Navegación que admite las secciones previstas sin rehacerse y muestra solo lo permitido; tablas legibles a 320 px; estados con texto; lo irreversible pide confirmación y se distingue de lo demás. La lista de pendientes queda vacía | 5 |
| T9-06 | Verificación visual y accesible | T9-03, T9-04, T9-05 | operación | Recorridos en Chrome, Firefox y WebKit en la CI; capturas de referencia de cada pantalla en ambos temas y en móvil y escritorio, que fallan si cambian sin aceptarlo; zoom al 400 %, contraste forzado y movimiento reducido; revisión manual con NVDA registrada, con sus fallos. **No se declara conformidad WCAG** | 5 |
