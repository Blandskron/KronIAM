# 18. Lo que piden los sistemas consumidores

El análisis de una integración real dejó diez solicitudes, MP-01 a MP-10. Aquí se contrastan con el código y el roadmap del 2026-12-21. Todas son genéricas: KronIAM no contiene nombres, permisos ni dependencias de ningún consumidor.

## Diagnóstico

| Solicitud | Hoy | En el roadmap | Qué se añade | Versión |
|---|---|---|---|---|
| MP-01 Proveedor OIDC | Código con PKCE, consentimiento, descubrimiento, claves, roles, audiencia, renovación, revocación, introspección y salida, hechos, y registro desde consola y terminal | Resto: T3-11 | Nada | 0.3 |
| MP-02 Introspección, audiencia y red de contenedores | Hechas. Por `KRONIAM_INTERNAL_URL` responden los extremos entre servidores, con el mismo issuer | Audiencia e introspección, sí. La red era solo una advertencia | [ADR-16](06-decisiones.md#adr-16), T3-13 y el [contrato](#contrato-de-introspección) | 0.3 |
| MP-03 Aplicaciones, roles y claims | Aplicaciones, clientes, qué organizaciones las usan y sus roles por organización, hechos, también en la consola | T3-07 | Qué organizaciones usan cada aplicación, y roles por organización, desde la primera migración | 0.3 |
| MP-04 Provisión por terminal | `create-owner` inicializa sin navegador y distingue «ya inicializada»; `register-application` aplica un manifiesto | Faltaba | T3-12 | 0.3 |
| MP-05 Correo, recuperación y autorregistro | Sin código | T4-02 a T4-04. El registro abierto se mencionaba, sin tarea | T4-13 | 0.5 |
| MP-06 Google | Sin código | T4-01 y T4-06, con las mismas reglas | Nada; se adelanta | 0.5 |
| MP-07 Organizaciones y directorio | Tablas, permisos y consultas aisladas. La API solo admite sesión de consola | T5-01 a T5-07. Faltaba el directorio | T5-08; se adelanta la etapa | 0.4 |
| MP-08 Importar identidades | Nada | Faltaba. T4-09 cambia de base, no importa | T4-14 | 0.5 |
| MP-09 Recursos MCP | Nada | T6-05 y T6-08. Recurso registrado, `aud` e `iss` llegan ya con T3-05 | Nada | 1.2 |
| MP-10 Arquitecturas y licencia | Docker Hub solo tiene `amd64`; `arm64` se prueba en la CI sin publicarse | Faltaba. Licencia: [P-01](06-decisiones.md#pendientes-del-propietario) | T3-14 | 0.3 |

### Lo comprobado sobre el arranque automático

Con `KRONIAM_PUBLIC_URL` definida, `create-owner --password-file` basta: `/health/ready` responde 200, `/setup/` responde 404 y el acceso queda listo. Repetirlo no cambia nada y sale con código 3, distinto del 1 de cualquier fallo; con `--exists-ok`, con 0. Después, `register-application` registra la aplicación desde un manifiesto ([operación](09-imagen-y-operacion.md)).

## Versiones de la imagen

| Versión | Bloques | Qué puede hacer el consumidor |
|---|---|---|
| `0.3.0.dev1` | 11 a 13 | Empezar a integrar: inicio de sesión, tokens, roles, registro por terminal y red interna |
| `0.3.0` | 14 y 15 | Integrar con ejemplos y conformidad publicada, en `amd64` y `arm64` |
| `0.4.0` | 22, 16 y 17 | Varias organizaciones, organización activa en el token y directorio de miembros |
| `0.5.0` | 23, 18 y 19 | Correo, recuperación, registro opcional, Google e importación de cuentas |
| `0.6.0` | 20 y 21 | MFA, passkeys, otros proveedores, exportación y paso a PostgreSQL |
| `1.0.0` | 24 | [Condiciones del roadmap](13-roadmap.md#e4-capacidades-progresivas-y-versión-10) |
| `1.2.0` | E6 | Servidores MCP |

- Publicar cada una exige autorización. Las estables, además, licencia (P-01).
- **Las versiones `dev` son para integrar, no para producción:** hasta `0.3.0` el contrato puede cambiar.
- **Cambio de orden:** seis tareas de E5 pasan delante de E4. Dependen de E3, no del correo, y añadir la organización al token después cambiaría el contrato a quien ya se hubiera integrado. Coste: MFA y passkeys llegan más tarde.

## Contrato de introspección

Estado: `IMPLEMENTADO` en T3-05 y T3-06 ([services.py](../oidc/services.py), [test_tokens.py](../tests/test_tokens.py)). T5-07 completa la organización.

Quien pregunta se identifica con el identificador y el secreto de un cliente confidencial de la aplicación destinataria. Petición `POST` con `token`, según RFC 7662.

| Campo | Contenido |
|---|---|
| `active` | `false`, sin nada más, si el token caducó, se revocó, es de otra audiencia o su usuario, cliente u organización no están activos |
| `iss` | La URL pública |
| `sub` | UUID del usuario, o identificador del cliente si no hay usuario |
| `aud` | Recursos registrados para los que vale |
| `client_id`, `scope`, `exp` | Los del token |
| `organization` | UUID de la organización de ese acceso. Hasta T5-07, la de por defecto si la persona entra por ella, y si no la más antigua por la que entra |
| `roles` | Códigos de los roles del usuario **en la aplicación de `aud` y esa organización**. Se calculan al preguntar |

Nunca incluye correo, roles de otra aplicación ni roles de plataforma.

**Varios servicios por petición.** Cada servicio valida el token que recibe y puede guardar la respuesta un máximo de 60 s y nunca más allá de `exp`, con el SHA-256 del token como clave. Ese es el retraso con que notará una suspensión. Las respuestas `active: false` no hace falta guardarlas. Los servicios de una misma aplicación comparten audiencia; si deben aislarse entre sí, son aplicaciones distintas.

**Cómo se pide.** La aplicación pide `resource` con su identificador de recurso al autorizar o al canjear; solo admite el suyo. Sin él, el token sirve para `userinfo` pero ninguna API lo acepta. Un token de renovación o desconocido responde `active: false`. Sin identificarse, o con un cliente sin secreto, la respuesta es 401.

**Latencia medida** el 2026-12-21: mediana de 15 ms por consulta en SQLite y en PostgreSQL 18, con el servidor de pruebas de Django en un portátil, sin red ni TLS; como mucho seis consultas a la base ([test_tokens.py](../tests/test_tokens.py)). No incluye la red ni un servidor de producción: T3-08 lo medirá de extremo a extremo.

**Access token JWT (RFC 9068).** Sigue fuera ([ADR-05](06-decisiones.md#adr-05)): la latencia medida no lo justifica.

## Decisiones tomadas al planificar

| Tema | Decisión | Consecuencia |
|---|---|---|
| Aplicación usada por varias organizaciones | La aplicación pertenece a una organización y se **habilita** para otras. Un rol de aplicación se asigna a un usuario en una organización | Una persona puede ser editora en una y lectora en otra |
| Quién lee el directorio | El propio cliente de la aplicación, con `client_credentials` y audiencia de KronIAM | No espera a las cuentas de servicio de E6 |
| Alcance del directorio | Solo miembros de organizaciones que tienen habilitada esa aplicación, y solo si el propietario le concede `kroniam:members:read` | Una aplicación no puede listar la instancia |
| Contraseñas importadas | No se importan. La cuenta entra sin contraseña y su dueño la fija con un enlace de un uso | Nadie pierde su cuenta, pero todos fijan contraseña una vez. Evita admitir hashes y contraseñas por debajo de la política actual |
| Identificador importado | KronIAM asigna el `sub` y devuelve la correspondencia. Repetir con la misma pareja de origen e identificador devuelve el mismo `sub` | El consumidor guarda la correspondencia |
