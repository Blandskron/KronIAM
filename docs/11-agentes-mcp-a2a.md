# 11. Agentes, MCP y A2A

Estado: `PROPUESTA`, etapas 6 y 7. Versiones fijadas: **MCP 2026-07-28** y **A2A 1.0**.

## Dos cosas que no deben confundirse

| | A. KronIAM protege a otros | B. KronIAM se administra por agentes |
|---|---|---|
| Qué es | Emite identidad y tokens para agentes, servidores MCP y servicios A2A ajenos | Expone algunas operaciones propias como herramientas MCP o habilidades A2A |
| Quién lo usa | Cualquier proyecto, en cualquier lenguaje | Quien administra KronIAM |
| Agnara | No interviene | Opción de implementación |
| Riesgo | Tokens demasiado amplios | Un agente altera permisos |
| Etapa | E6 | Lectura en E6; escritura con aprobación en E7 |
| Por defecto | Desactivado | Desactivado, incluso con A activo |

Registrar un agente crea una **identidad**. No implementa A2A, igual que registrar un usuario no crea un navegador.

## Identidades no humanas

| | Cuenta de servicio | Agente |
|---|---|---|
| Representa | Un proceso con comportamiento fijo | Un sistema que decide qué herramienta usar |
| Responsable | Equipo o persona | **Persona activa, obligatoria** |
| Caducidad | Recomendada | Obligatoria, renovable |
| En nombre de un usuario | No | Sí, con delegación |
| Suspensión | Revoca tokens | Igual, y cancela aprobaciones pendientes |

Si el responsable se desactiva, el agente queda suspendido hasta reasignarlo. Ni agentes ni servicios pueden tener roles de plataforma ni iniciar sesión en la consola.

### Autenticación

Orden de preferencia: `private_key_jwt`, secreto de cliente, clave de API. La primera [no existe en DOT 3.4.2](17-prueba-dot.md#lo-que-no-trae); T6-02 comprobará si una versión posterior la trae. SPIFFE se evalúa en E8.

## Autónomo o en nombre de alguien

| | Autónomo | Delegado |
|---|---|---|
| Flujo | `client_credentials` | Código de autorización con la persona presente |
| `sub` | El agente | La persona |
| Quién actúa | El agente | El agente, identificado como cliente |
| Permiso efectivo | Los del agente | **Intersección** de persona, agente, aplicación y delegación |
| Renovación | No | Limitada por la delegación |

El permiso delegado se recalcula al emitir y al introspeccionar: si la persona pierde un permiso, el agente lo pierde a la vez. El intercambio de tokens (RFC 8693) [no existe en DOT 3.4.2](17-prueba-dot.md#lo-que-no-trae); las cadenas de varios agentes quedan **fuera** hasta que una biblioteca establecida lo ofrezca.

## Delegación y aprobación (E7)

**Delegación:** persona, agente, organización, aplicación, alcances, caducidad y estado. La crea la persona, con sus propios permisos, y la revoca cuando quiera.

**Aprobación:** autoriza **una operación concreta**. Queda ligada a:

- agente y persona representada;
- operación, versión y objetivo;
- huella de los argumentos normalizados;
- organización, caducidad breve y un solo uso.

Si cambia cualquier argumento, la aprobación no sirve. La decisión se toma en la interfaz de KronIAM, con sesión reciente; nunca por el mismo canal que usa el agente. La pantalla muestra la operación real, no el resumen redactado por el agente.

**Auditoría:** todo evento distingue quién **pidió**, quién **autorizó** y quién **ejecutó**.

**Falta de evidencia:** si no hay delegación, está caducada, no se puede consultar o es ambigua, se **deniega**.

### Lo que un modelo no puede hacer

- Conceder o ampliar permisos, crear delegaciones o aprobar operaciones.
- Convertir texto en autorización: "el usuario ya aprobó" no es evidencia.
- Recibir secretos como resultado de una herramienta.

## MCP: KronIAM como servidor de autorización

| Requisito de la especificación | KronIAM |
|---|---|
| Metadatos RFC 8414 o descubrimiento OIDC | Ambos, desde E3 |
| `resource` en autorización y token (RFC 8707) | Obligatorio para recursos MCP; se rechaza uno no registrado |
| Audiencia comprobada por el servidor MCP | `aud` en la introspección; ejemplo en la guía |
| `iss` en la respuesta (RFC 9207) | Activado siempre |
| PKCE S256 | Obligatorio desde E3 |
| Registro de clientes | Preregistro por defecto. CIMD opcional con lista de dominios permitidos. **Registro dinámico desactivado**: la especificación lo declara obsoleto |
| Metadatos del recurso (RFC 9728) | Los publica **cada servidor MCP**, no KronIAM; se ofrece ejemplo |

**Sin paso de tokens.** Un servidor MCP no reenvía a otra API el token recibido. Para llamar a otro servicio usa su propia identidad y un token para esa audiencia.

CIMD sigue siendo borrador y descargar documentos de URL ajenas abre SSRF: se marcará `EXPERIMENTAL`.

## A2A 1.0: subconjunto

| Incluido | Fuera |
|---|---|
| Que la tarjeta declare OIDC u OAuth de KronIAM como esquema de seguridad | Tarjetas firmadas |
| `client_credentials` y código de autorización | mTLS |
| Tarjeta pública sin datos sensibles; tarjeta ampliada con autenticación | Notificaciones push |
| Autorización por tarea: no revelar si una tarea ajena existe | Autorización en medio de una tarea |
| Una habilidad administrativa de lectura | Tareas largas y transmisión |

El subconjunto de B depende de `agnara-a2a`, que es provisional. El de A no.

## Superficie administrativa propia (B)

| Fase | Operaciones | Condición |
|---|---|---|
| E6, MCP | Consultar aplicaciones, roles, estado de capacidades y eventos de auditoría permitidos | Rol de lectura y alcance específico |
| E7, MCP | Suspender un usuario, revocar una sesión, invitar | Aprobación por operación |
| E7, A2A | Una consulta equivalente | Igual |
| Nunca | Crear propietarios, leer secretos, exportar claves, desactivar auditoría o MFA de instancia | — |

## Pruebas obligatorias

- Un cliente MCP oficial, **sin Agnara**, completa descubrimiento, autorización y llamada.
- Un servidor MCP de ejemplo rechaza un token emitido para otro recurso.
- Un cliente A2A oficial lee la tarjeta y se autentica.
- Un agente suspendido deja de operar en la siguiente introspección.
- Cambiar un argumento invalida la aprobación; reutilizarla falla.
- Un texto con instrucciones de aprobar no altera ninguna decisión.
