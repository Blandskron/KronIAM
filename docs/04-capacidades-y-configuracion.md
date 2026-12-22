# 04. Capacidades base, opcionales y configuración progresiva

Estado: la base obligatoria, las organizaciones múltiples, el centro de configuración, el correo SMTP, la recuperación, el código y el registro por correo, el segundo factor, las passkeys y los proveedores externos están [hechos](ESTADO.md#hecho). El resto de las capacidades opcionales es `PROPUESTA`.

## Dos preguntas distintas

- **A. ¿Es estructural?** Si se omite, añadirlo después obliga a rehacer datos o seguridad.
- **B. ¿Está activo o visible al instalar?**

Una capacidad puede ser estructural y estar oculta: la clave de cifrado de los secretos existe desde E1, aunque el correo o el MFA que la usan no estén activos.

Ámbito: **I** instancia, **O** organización, **A** aplicación. "Reinicio" se refiere a activar o cambiar la capacidad.

## Base obligatoria

| Capacidad | Categoría | A | B | Se puede desactivar | Ámbito | Dependencias | Reinicio o migración | Riesgo principal | Etapa |
|---|---|---|---|---|---|---|---|---|---|
| Identidad local y ciclo de vida | Identidad | Sí | Activa | No; el *registro público* sí, y nace apagado | I | — | No | Enumeración | E1, E2 |
| Roles, permisos y asignaciones | Autorización | Sí | Activa | No | I, O, A | Identidad | No | Escalada | E2 |
| Administrador de instancia distinto del usuario normal | Autorización | Sí | Activa | No | I | Roles | No | Perder al último | E1 |
| Sesiones, cierre y revocación | Autenticación | Sí | Activa | No | I | — | No | Fijación | E1, E2 |
| Consola | Interfaz | No | Activa | No | I | Roles | No | Exposición pública | E1 |
| Panel personal | Interfaz | No | Activa | No | I | Sesiones | No | — | E2 |
| Django Admin | Técnica | No | Activa, solo propietarios | Sí | I | Consola | Reinicio | Saltarse servicios | E1 |
| OpenAPI, Swagger UI y ReDoc | API | No | Activa, con sesión | Todavía no | I | API | — | Revelar superficie | E2 |
| Configuración inicial y persistencia | Operación | Sí | Activa | No | I | Volumen o PostgreSQL | — | Pérdida de claves | E1 |
| Auditoría esencial | Seguridad | Sí | Activa | No | I, O | — | No | Datos personales | E1, E2 |
| Controles mínimos (CSRF, límites, cookies, cabeceras) | Seguridad | Sí | Activa | **No, tampoco en modo simple** | I | — | — | Bloqueo legítimo | E1 |
| Registro de aplicaciones y proveedor OIDC | Integración | Sí | Activa | No | O, A | Roles, claves | No | Redirecciones abiertas | E3 |
| Claves de firma y JWKS | Seguridad | Sí | Activa | No | I | Base, cifradas | Se rotan sin reiniciar | Fuga | E3 |

### OIDC y OAuth necesarios para llamarlo proveedor de identidad

Una API que devuelve un JWT tras recibir usuario y contraseña **no** es un proveedor OIDC. La v1 necesita:

| Imprescindible en v1 | No se implementa |
|---|---|
| Código de autorización con PKCE S256 obligatorio | Flujo implícito |
| ID Token RS256 con `iss`, `sub`, `aud`, `exp`, `iat`, `nonce` | Concesión por contraseña |
| Descubrimiento OIDC y JWKS con `kid` | PKCE `plain` |
| UserInfo, revocación e introspección | Comodines en `redirect_uri` |
| Renovación con rotación y detección de reutilización | |
| Cierre de sesión iniciado por la aplicación | |
| `client_credentials`, hoy solo para clientes API y el directorio de miembros; con cuentas de servicio, en E6 | |
| Consentimiento para aplicaciones de terceros | |

## Capacidades opcionales

Todas nacen **desactivadas**. Las organizaciones múltiples son la excepción: ya funcionan y no hay nada que activar, solo crear la segunda.

| Capacidad | Categoría | Ámbito | Dependencias | Al activar | Al desactivar | Reinicio o migración | Riesgo principal | Etapa |
|---|---|---|---|---|---|---|---|---|
| Correo SMTP | Mensajería | I | Servidor del cliente | Habilita verificación y recuperación | Bloqueado si otra capacidad lo necesita | No | Fuga de credenciales | E4 |
| API de proveedor de correo | Mensajería | I | Cuenta externa | Alternativa a SMTP | Igual | No | Dependencia externa | E8 |
| Verificación de correo | Identidad | I | Correo | Va con el correo, sin activarla aparte: cada persona puede verificar el suyo, y el registro abierto lo exige | No borra verificaciones previas | No | Usuarios fuera | E4 |
| Recuperación por correo | Autenticación | I | Correo | Enlace de un uso | Queda la CLI o un administrador | No | Toma por el buzón | E4 |
| Código por correo | Autenticación | I | Correo | Alternativa a la contraseña, que todos conservan | Se entra con la contraseña | No | No es un segundo factor si la contraseña se recupera por ese mismo correo | E4 |
| Registro abierto | Identidad | I | Correo | Cualquiera puede crear una cuenta, sin roles, en la organización inicial | Las cuentas creadas se conservan | No | Altas masivas, enumeración | E4 |
| Enlace mágico | Autenticación | I | Correo | Igual | Igual | No | Escáneres que abren enlaces | E8 |
| TOTP y códigos de recuperación | MFA | I, luego O | Clave de cifrado | Cada persona puede activar el suyo sin esta capacidad; con ella es obligatorio para todos | Las inscripciones se conservan | No | Bloqueo | E4 |
| Passkeys / WebAuthn | MFA y acceso | I | HTTPS y dominio estable | Entrar sin contraseña ni código: valen por los dos factores. Resistente a suplantación | Se conservan | No; **cambiar de dominio las invalida** | Dominio mal elegido | E4 |
| SMS | MFA | I | Proveedor de pago | Factor débil | Igual | No | Duplicado de SIM, coste | Sin etapa: excluido hasta demanda |
| Google | Social | I | App en Google y URL pública | Botón de acceso para quien lo vinculó; con registro abierto, también cuentas nuevas | Quien solo use Google necesita otro método; se rechaza si deja fuera a todos los propietarios | No | Vinculación por correo | E4 |
| GitHub, Microsoft | Social | I | App externa | Igual; GitHub nunca crea cuentas, y Microsoft solo con `xms_edov` | Igual | No | Correo no verificado | E4 |
| Facebook | Social | I | App y revisión de Meta | Igual | Igual | No | Requisitos cambiantes | E8 |
| OIDC genérico | Social | I, luego O | Descubrimiento | Igual; crea cuentas solo de los dominios que se escriban | Igual | No | SSRF al descubrir | E4 |
| Organizaciones múltiples | Organización | I | Modelo de E2 | Muestra selector | No permitido con más de una activa | **Sin migración** | Cruce de datos | E5 |
| Invitaciones | Organización | I | Dirección pública. Con correo, lo envía; si no, el enlace se copia | Alta por invitación | Invalida las pendientes | No | Enlace reenviado: solo vale para ese correo | E5 |
| Políticas por organización | Organización | I | — | Segundo factor o contraseña reciente para esa organización. Solo restringen | Rige lo de la instancia | No | Quien no cumple tiene que entrar otra vez | E5 |
| SSO empresarial OIDC | Federación | O | Dominio verificado | Usuarios del dominio redirigidos | Requiere acceso alternativo | No | Proveedor que afirma correos ajenos | E8 |
| SSO SAML | Federación | O | Biblioteca XML y binarios | Igual | Igual | Imagen mayor | Firmas XML | E8 |
| SCIM | Federación | O | Token por organización | Alta y baja automáticas | Deja de sincronizar | No | Bajas masivas | E8 |
| Cuentas de servicio | Máquinas | O, A | OAuth | `client_credentials` | Revoca sus tokens | No | Secretos largos | E6 |
| Autenticación de cliente asimétrica (`private_key_jwt`) | Máquinas | A | Soporte de la biblioteca | Sin secreto compartido | — | Por confirmar | [DOT 3.4.2 no lo trae](06-decisiones.md#adr-03) | E6 |
| Claves de API | Máquinas | O, A | Cuentas de servicio | Clave con prefijo, caducidad y alcance | Revoca todas | No | Fugas en repositorios | E6 |
| Identidades de agente | Agentes | O | Cuentas de servicio | Agente con responsable | Suspende agentes | No | Agente huérfano | E6 |
| Autorización para MCP | Agentes | I, A | Audiencias | Metadatos y CIMD | Clientes MCP dejan de renovar | No | SSRF al leer metadatos | E6 |
| Delegación y aprobación humana | Agentes | O | Agentes | Operaciones con aprobación | Deniega lo que la exige | Migración aditiva | Fatiga de aprobación | E7 |
| A2A | Agentes | O | Delegación | Tarjeta y seguridad declarada | Retira la tarjeta | No | API provisional | E7 |
| Permisos contextuales o por relación | Autorización | A | Motor externo | Consulta de decisión | Vuelve a roles | No | Latencia | E8 |
| Webhooks | Integración | O | Cola en base de datos | Eventos firmados | Descarta pendientes tras avisar | Proceso adicional | SSRF, repetición | E8 |
| Alta disponibilidad | Operación | I | PostgreSQL, balanceador | Varias réplicas | — | Cambio de despliegue | Claves no compartidas | E8 |

## Aclaraciones

- JWT es un **formato** de token, no un método de autenticación.
- "Clave pública/privada" pertenece a mecanismos concretos: firma de ID Token, passkeys, `private_key_jwt`.
- Un código por correo demuestra acceso al buzón. No es automáticamente un segundo factor.
- **Ocultar una opción no la protege.** Cada capacidad se comprueba en el servidor, en vistas, API y flujos; desactivada responde 404 o error de protocolo. Hay una prueba por capacidad.

## Centro de configuración

Está en la consola, en **Capacidades** ([services.py](../capabilities/services.py), [test_capabilities.py](../tests/test_capabilities.py)). Lo ve quien tiene `kroniam:system:read`; lo cambia quien tiene `kroniam:system:manage`, que solo da el rol de propietario. Una capacidad nueva se declara con sus campos, su prueba y sus dependencias en [catalog.py](../capabilities/catalog.py), o en el módulo que la usa si está por encima, que la registra al arrancar ([email_access](../email_access/capabilities.py)). La que no tiene datos propios no se prueba: le basta con que funcione aquello de lo que depende. La prueba puede ser algo que hace la persona en otro sitio, como entrar en Google (`trial`).

Lo guardado no se usa hasta probarlo y activarlo. Mientras tanto sigue en uso la configuración anterior.

### Estados

| Estado | Significado | Cómo se llega |
|---|---|---|
| Disponible | Incluida en esta versión, sin tocar | Instalación |
| Sin configurar | Se eligió, falta todo | "Añadir" |
| Configuración incompleta | Faltan datos, una dependencia o la prueba | Validación local |
| Lista para activar | Datos válidos y prueba correcta | Prueba |
| Activa | En uso | Acción explícita |
| Error de conexión | Activa, pero falla la última comprobación | Uso o prueba |
| Desactivada | Conserva los datos, no se usa | Acción explícita |

El estado se calcula de los datos reales; no se escribe a mano. Una capacidad no compilada en la versión no aparece como disponible. **Error de conexión** no apaga la capacidad: muestra desde cuándo y qué falla.

### Ejemplo: añadir Google

En [flow.py](../social_access/flow.py), con [test_social_access.py](../tests/test_social_access.py); la [guía](guias/acceso.md#google) es para quien lo instala.

1. Se explica qué hará y qué pasos ocurren fuera de KronIAM.
2. Se muestra la URL de retorno exacta, calculada desde la URL pública configurada, para copiarla.
3. Se piden solo identificador y secreto de cliente.
4. Validación de formato al guardar.
5. Prueba: el administrador hace un inicio de sesión real de ensayo. **No crea usuario, no vincula cuenta ni abre sesión.** El resultado enseña el emisor y si el correo está verificado.
6. "Lista para activar" → confirmación → "Activa".

Si la URL pública no está confirmada, lo dice y no se puede probar. Solo se admite HTTPS, salvo `localhost`.

### Precedencia

| Prioridad | Origen | Uso | En la consola |
|---|---|---|---|
| 1 | Archivo montado (`*_FILE`) | Secretos | Solo lectura, "gestionado por el despliegue" |
| 2 | Variable de entorno | Infraestructura | Solo lectura |
| 3 | Consola (base de datos) | Todo lo demás | Editable |
| 4 | Valor por defecto seguro | — | Visible |

Si coinciden archivo y variable para el mismo dato, el arranque **falla con mensaje claro**; no elige en silencio.

| Solo despliegue, exige reinicio | En caliente desde la consola |
|---|---|
| Base de datos, directorio de datos, clave maestra, proxies de confianza, puerto interno | Proveedores, correo, registro, políticas de MFA y sesión, organizaciones, aplicaciones |
| URL pública e issuer: consola con asistente propio, y reinicio | |

### Reglas

- **Ámbito:** lo global fija máximos; organización y aplicación solo pueden restringir. Una organización puede exigir MFA; no puede eliminar el de la instancia.
- **Secretos:** se cifran al guardar, nunca se devuelven. La consola muestra "Configurada el [fecha]" y permite reemplazar. No aparecen en respuestas, errores, registros ni auditoría. Uno guardado solo vale para la conexión con la que se escribió: si cambia el servidor, hay que escribirlo otra vez.
- **Auditoría:** quién, cuándo, qué campo y, si no es secreto ni puede ser un correo, valor anterior y nuevo.
- **Recuperación:** cada cambio crea una revisión; se puede volver a la última que pasó la prueba, también con `kroniam config rollback email`. Se conservan las 10 últimas y la que esté en uso.
- **Prevención de bloqueo:** suspender, dar de baja o quitar el rol a un propietario, y desactivar un proveedor o las passkeys, se rechazan si después ningún propietario activo puede entrar con contraseña, con una passkey o con un proveedor activos ([reach.py](../accounts/reach.py), [test_second_factor.py](../tests/test_second_factor.py)). El correo no cuenta: puede fallar justo entonces. Exigir el segundo factor no deja fuera a nadie: quien no lo tiene lo configura al entrar. `kroniam auth restore-local` devuelve el acceso desde el servidor.
- **Vinculación de cuentas:** [reglas de seguridad](08-seguridad.md#vinculación-de-cuentas-externas).

### Modo simple

Es una vista, no una configuración: oculta lo que no está en uso y muestra "Añadir capacidad". No cambia ningún control.

### Sin dependencias externas

La base arranca sin SMTP, Google, Redis ni proveedor de IA. Sin correo, la consola **no ofrece** "recuperar contraseña"; indica que un administrador o la CLI pueden restablecerla.
