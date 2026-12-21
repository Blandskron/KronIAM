# 13. Roadmap maestro

Sin fechas: no hay velocidad medida. Las estimaciones son Fibonacci relativas (XS=1, S=2, M=3, L=5, XL=8, XXL=13), **no compromisos ni horas**. Ninguna tarea llega a 13: las que lo harían ya están divididas.

## Orden

```mermaid
flowchart LR
  E0[E0 Diseño] --> E1[E1 Arranque]
  E1 --> E2[E2 Identidad y permisos]
  E2 --> E3[E3 OIDC y primera integración]
  E3 --> E4[E4 Capacidades progresivas]
  E4 --> V1{{Versión 1.0}}
  E3 --> E5[E5 Organizaciones]
  E3 --> E6[E6 Servicios, agentes y MCP]
  E4 --> E5
  E6 --> E7[E7 Delegación, aprobación y A2A]
  E5 --> E8[E8 Operación avanzada]
```

| Etapa | Al terminar se puede… | Versión | Puntos |
|---|---|---|---|
| E0 | Leer y ejecutar este plan | — | hecho |
| E1 | Instalar, crear el administrador, entrar, reiniciar y restaurar | 0.1 | 51 pendientes de 77 |
| E2 | Gestionar personas y roles que se aplican en el servidor | 0.2 | 47 |
| E3 | Usar KronIAM como inicio de sesión de otra aplicación | 0.3 | 59 |
| E4 | Activar correo, MFA y Google desde la consola | 0.4 → 1.0 | 58 |
| E5 | Separar organizaciones y delegar su administración | 1.1 | 31 |
| E6 | Dar identidad a servicios y agentes, y proteger un servidor MCP | 1.2 | 43 |
| E7 | Delegar en un agente con aprobación humana | 1.3 | 34 |
| E8 | Operar con réplicas, SSO empresarial y SCIM | 1.4+ | 79 |

### Cambios respecto a la hipótesis inicial

| Cambio | Motivo |
|---|---|
| La primera aplicación integrada pasa de E2 a E3 | [ADR-14](06-decisiones.md#adr-14): evita un contrato propio desechable |
| Copia, restauración y SBOM bajan de E8 a E1 | [ADR-15](06-decisiones.md#adr-15) |
| Organización por defecto y aislamiento en E1-E2, interfaz en E5 | Seguridad estructural antes que función |
| E5 y E6 pueden intercambiarse | E6 necesita E3, no varias organizaciones |

**Regla de salida común:** suite verde en SQLite y PostgreSQL, sin regresiones, documentación y [estado](ESTADO.md) actualizados y recorrido demostrado con la imagen, no solo en desarrollo.

## Agrupación propuesta hasta la versión 1.0

Estado: `PROPUESTA`. Las 44 tareas pendientes (215 puntos) caben en 18 bloques, en este orden y sin romper dependencias. Cada tarea conserva sus criterios; se comparte la entrega, la verificación y el commit. Un bloque se separa si crece demasiado para revisarse de una vez.

| Bloque | Etapa | Entrega | Tareas | Puntos |
|---|---|---|---|---|
| 1 | E1 | Inicialización por terminal | T1-07, T1-08 | 11 |
| 2 | E1 | Acceso, asistente y recuperación | T1-10, T1-09, T1-11, T1-17 | 16 |
| 3 | E1 | Imagen y su control | T1-12, T1-13, T1-15 | 11 |
| 4 | E1 | Copia y restauración | T1-14 | 8 |
| 5 | E1 | Recorrido completo y guías | T1-16 | 5 |
| 6 | E2 | Permisos y aislamiento | T2-01, T2-07, T2-09 | 16 |
| 7 | E2 | Personas y roles | T2-02, T2-03, T2-04 | 15 |
| 8 | E2 | Sesiones y panel personal | T2-05, T2-06 | 8 |
| 9 | E2 | API y consulta de auditoría | T2-08, T2-10 | 8 |
| 10 | E3 | Prueba de DOT | T3-01 | 5 |
| 11 | E3 | Aplicaciones y autorización | T3-02, T3-03, T3-04 | 18 |
| 12 | E3 | Ciclo de los tokens | T3-05, T3-06, T3-10 | 13 |
| 13 | E3 | Registro de aplicaciones y ejemplos | T3-07, T3-08, T3-09 | 15 |
| 14 | E3 | Conformidad OIDC | T3-11 | 8 |
| 15 | E4 | Capacidades y correo | T4-02, T4-03, T4-04, T4-12 | 19 |
| 16 | E4 | MFA y passkeys | T4-01, T4-05, T4-08 | 13 |
| 17 | E4 | Proveedores externos | T4-06, T4-07, T4-11 | 16 |
| 18 | E4 | Datos y migración | T4-09, T4-10 | 10 |

E5 a E8 se agruparán al llegar: dependen de lo que se aprenda antes, y E8 se elige por demanda.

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

| ID | Tarea y resultado | Depende | Componentes | Criterios de aceptación | Est. |
|---|---|---|---|---|---|
| T2-01 | Catálogo de permisos, roles y servicio de decisión | T1-07 | authorization | Deniega por defecto; tabla de casos con rol, ámbito, caducidad y suspensión | 8 |
| T2-02 | Ciclo de vida del usuario con `allauth.account` | T1-09 | accounts | Alta, activación, suspensión y baja; registro público apagado y probado; ninguna alta da rol de plataforma | 5 |
| T2-03 | Gestión de personas en la consola | T2-01, T2-02 | console | Buscar, crear, suspender; la contraseña inicial es un enlace de un uso, visible una vez | 5 |
| T2-04 | Asignar roles con límite de delegación | T2-01, T2-03 | authorization, console | Nadie concede lo que no tiene; el último propietario no puede perderse, tampoco con dos peticiones simultáneas | 5 |
| T2-05 | Sesiones visibles y revocables | T2-02 | accounts | Revocar surte efecto en la siguiente petición; suspender las cierra todas | 5 |
| T2-06 | Panel personal | T2-05 | account_portal | Cambiar datos y contraseña; cerrar otras sesiones; un usuario normal no ve la consola | 3 |
| T2-07 | Aislamiento por organización y arnés de pruebas | T2-01 | organizations | Consulta sin organización falla en pruebas; dos organizaciones de prueba no se ven | 5 |
| T2-08 | Consulta y retención de auditoría; `maintenance run`, que también llama a `core.limits.purge` | T2-01 | audit | Filtros por actor y fecha; retención aplicada; acceso solo con rol | 3 |
| T2-09 | Contrato de acceso por endpoint | T2-01 | api, console | Un endpoint sin clasificar rompe la suite | 3 |
| T2-10 | API v1, OpenAPI, Swagger UI y ReDoc | T2-07, T2-09 | api | Esquema válido y versionado; activos locales; exige sesión con rol | 5 |

## E3. Proveedor OIDC y primera integración

- **Objetivo observable:** una aplicación Django ajena inicia sesión con KronIAM usando una biblioteca estándar, recibe sus roles y pierde el acceso al suspender al usuario.
- **Excluye:** registro dinámico, access token JWT, proveedores externos.
- **Depende de:** E2.
- **Riesgos:** límites de DOT (T3-01 va primero y puede reabrir ADR-03); issuer distinto entre contenedores (T3-08).
- **Documentación:** protocolo, producción y cuatro quickstarts.

| ID | Tarea y resultado | Depende | Componentes | Criterios de aceptación | Est. |
|---|---|---|---|---|---|
| T3-01 | Prueba de concepto de DOT con usuario propio, Python 3.14 y los dos motores | T2-10 | oidc | Informe sobre `resource`, `aud`, `iss`, rotación, secretos con hash e issuer en la raíz; ADR-03 confirmado o reabierto | 5 |
| T3-02 | Modelos de aplicación y cliente | T3-01 | applications | Cliente con organización; retornos exactos; secreto con hash, visible una vez | 5 |
| T3-03 | Código de autorización, PKCE, acceso y consentimiento | T3-02 | oidc | Rechaza `plain`, implícito, contraseña, código repetido y retorno no exacto | 8 |
| T3-04 | Descubrimiento, JWKS y claves | T3-01 | oidc, core | `kid` presente; rotar mantiene válidos los ID Token vigentes; ajustes RFC 9700 comprobados | 5 |
| T3-05 | Claims mínimos, roles por aplicación y audiencia | T3-03, T3-04 | oidc, authorization | Una aplicación no ve roles de otra; token de A rechazado para B | 5 |
| T3-06 | Renovación, revocación e introspección | T3-05 | oidc | Reutilizar renovación revoca la familia; usuario suspendido queda inactivo en la siguiente introspección | 5 |
| T3-07 | Registrar aplicación desde la consola | T3-02 | console | Tipos web, frontend y API; muestra issuer y retornos con copia; definir roles y asignarlos | 5 |
| T3-08 | Quickstart Django, red local y medición M5 | T3-06, T3-07 | ejemplos | Funciona con la aplicación en contenedor y fuera de él; biblioteca OIDC de terceros; tiempo registrado | 5 |
| T3-09 | Quickstarts FastAPI, frontend y uno que no sea Python | T3-08 | ejemplos | Cada uno corre en CI contra la imagen | 5 |
| T3-10 | Cierre de sesión iniciado por la aplicación | T3-06 | oidc | Retorno registrado; sin redirección abierta | 3 |
| T3-11 | Suite de conformidad OIDC y guía de producción | T3-09, T3-10 | oidc, operación | Resultado publicado íntegro, con fallos si los hay; Compose con TLS probado. **Pasarla no es estar certificado** | 8 |

## E4. Capacidades progresivas y versión 1.0

- **Objetivo observable:** desde la consola se activa Google en pasos guiados, con prueba previa; un error de configuración no deja fuera al administrador.
- **Excluye:** SAML, SCIM, SMS, Facebook, enlaces mágicos.
- **Depende de:** E3.
- **Riesgos:** cuentas externas de prueba necesarias (se piden al propietario); vinculación insegura (reglas fijas y pruebas).
- **Documentación:** guías de proveedor, correo, MFA y migración a PostgreSQL.

| ID | Tarea y resultado | Depende | Componentes | Criterios de aceptación | Est. |
|---|---|---|---|---|---|
| T4-01 | Prueba de `allauth.mfa` y `socialaccount` | T3-06 | accounts | Informe: cifrado del TOTP, repetición entre procesos, vinculación | 3 |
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

**Para llamar 1.0:** E1-E4 cerradas, conformidad OIDC publicada, actualización 0.3 → 1.0 probada con datos, licencia y `SECURITY.md`, y estado de la revisión externa declarado.

## E5. Organizaciones y administración delegada

- **Objetivo observable:** dos organizaciones con administradores propios que no ven nada la una de la otra.
- **Depende de:** E4 (invitaciones por correo; sin él, enlace copiado).
- **Riesgo:** cruce de datos; toda la suite se ejecuta con dos organizaciones.
- **Documentación:** modelo multiorganización y guía SaaS.

| ID | Tarea y resultado | Depende | Criterios de aceptación | Est. |
|---|---|---|---|---|
| T5-01 | Crear y suspender organizaciones; selector | T2-07 | Activarlo no migra filas; suspender corta el acceso | 5 |
| T5-02 | Invitaciones | T5-01, T4-03 | Hash, caducidad, un uso, correo coincidente | 5 |
| T5-03 | Grupos con roles | T5-01 | Salir del grupo retira el permiso al momento | 3 |
| T5-04 | Administrador de organización | T5-01, T2-04 | No alcanza plataforma ni otra organización; último propietario protegido | 5 |
| T5-05 | Políticas por organización | T5-04, T4-05 | Solo restringen; nunca relajan la instancia | 5 |
| T5-06 | Batería completa de aislamiento | T5-02, T5-03, T5-04 | Cada endpoint, vista y token probado entre dos organizaciones | 5 |
| T5-07 | Organización en tokens | T5-01, T3-05 | Solo la elegida en ese acceso | 3 |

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

| ID | Tarea y resultado | Depende | Criterios de aceptación | Est. |
|---|---|---|---|---|
| T8-01 | Prueba de carga y límites publicados | T3-11 | Método y equipo descritos; decide sobre ADR-11 | 5 |
| T8-02 | Varias réplicas | T8-01 | Sesiones, límites y claves coherentes; actualización sin corte | 8 |
| T8-03 | Rotación de claves en caliente | T8-02 | Sin reinicio ni tokens inválidos | 5 |
| T8-04 | SSO OIDC por organización con dominio verificado | T5-05, T4-07 | Un proveedor no puede afirmar correos de otro dominio | 8 |
| T8-05 | SCIM | T5-04 | Alta y baja con dos proveedores; freno ante bajas masivas | 8 |
| T8-06 | SAML como cliente | T8-04 | Primero, evaluación de biblioteca mantenida y tamaño de imagen | 8 |
| T8-07 | Webhooks firmados | T5-04 | Reintentos, firma, protección SSRF y de repetición | 8 |
| T8-08 | Métricas y trazas | T8-01 | Sin datos personales; acceso protegido | 3 |
| T8-09 | Decisión por relación con motor externo | T5-03 | Interfaz probada con OpenFGA o Cerbos; si falla, deniega | 8 |
| T8-10 | Preparar revisión externa de seguridad | T3-11 | Alcance, modelo de amenazas e informe público de resultados | 5 |
| T8-11 | Facebook, enlace mágico y API de correo | T4-12, T4-07 | Una guía y una prueba por capacidad | 5 |
| T8-12 | Pasar a Django 6.2 LTS | T3-11 | Suite completa y actualización con datos; **antes de abril de 2028**, aunque el resto de E8 espere | 8 |
