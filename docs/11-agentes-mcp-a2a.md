# 11. Agentes, MCP, A2A y Agnara

Estado: las identidades de servicio y de agente y la audiencia obligatoria están hechas ([guía](guias/servicios.md), [ADR-27](06-decisiones.md#adr-27)). Lo demás es `PROPUESTA`, etapas E6 y E7 del [roadmap](13-roadmap.md). Versiones de referencia: **MCP 2026-07-28** y **A2A 1.0**.

## Dos cosas que no deben confundirse

| | A. KronIAM protege a otros | B. KronIAM se administra por agentes |
|---|---|---|
| Qué es | Emite identidad y tokens para agentes, servidores MCP y servicios A2A ajenos | Expone algunas operaciones propias como herramientas MCP o habilidades A2A |
| Quién lo usa | Cualquier proyecto, en cualquier lenguaje | Quien administra KronIAM |
| Agnara | No interviene | Opción de implementación |
| Etapa | E6 | Lectura en E6; escritura con aprobación en E7 |
| Por defecto | Desactivado | Desactivado, incluso con A activo |

Registrar un agente crea una **identidad**; no implementa A2A.

## Identidades no humanas

| | Cuenta de servicio | Agente |
|---|---|---|
| Representa | Un proceso con comportamiento fijo | Un sistema que decide qué herramienta usar |
| Responsable | No se guarda | **Persona activa, obligatoria** |
| Caducidad | Opcional | Obligatoria, renovable, 365 días como mucho |
| En nombre de un usuario | No | Con delegación (E7); hoy, no |
| Suspensión | Revoca tokens | Igual; en E7, también cancela aprobaciones pendientes |

- Si el responsable se desactiva, el agente queda suspendido hasta reasignarlo.
- Ni agentes ni servicios tienen roles de plataforma ni entran en la consola.
- Se autentican con el secreto de cliente. `private_key_jwt`, preferible, [no existe en DOT 3.4.2](06-decisiones.md#adr-03) (T6-02); las claves de API son T6-03.

| | Autónomo | Delegado |
|---|---|---|
| Flujo | `client_credentials` | Código de autorización con la persona presente |
| `sub` | El agente | La persona |
| Permiso efectivo | Los del agente | **Intersección** de persona, agente, aplicación y delegación |
| Renovación | No | Limitada por la delegación |

El permiso delegado se recalcula al emitir y al introspeccionar. Llamar a otro servicio en nombre de la persona necesita el canje de tokens (RFC 8693), que ni DOT 3.4.2 ni oauthlib 4 traen: lo resuelve [T6-09](13-roadmap.md#t6-09--canje-de-tokens-entre-servicios). Las cadenas de varios agentes quedan **fuera** hasta entonces.

## Delegación y aprobación (E7)

- **Delegación:** persona, agente, organización, aplicación, alcances, caducidad y estado. La crea la persona, con sus propios permisos, y la revoca cuando quiera.
- **Aprobación:** autoriza **una operación concreta**. Queda ligada a agente, persona, operación, objetivo, huella de los argumentos y organización, caduca pronto y vale una vez. Si cambia un argumento, no sirve.
- Se decide en la interfaz de KronIAM, con sesión reciente, nunca por el canal del agente. La pantalla muestra la operación real, no el resumen del agente.
- La auditoría distingue quién **pidió**, quién **autorizó** y quién **ejecutó**.
- Sin evidencia, o si es ambigua, se **deniega**.

**Un modelo no puede** conceder permisos, crear delegaciones, aprobar ni recibir secretos. «El usuario ya aprobó» no es evidencia.

## MCP: KronIAM como servidor de autorización

| Requisito de la especificación | KronIAM |
|---|---|
| Metadatos RFC 8414 o descubrimiento OIDC, `iss` (RFC 9207) y PKCE S256 | Hecho |
| `resource` en autorización y token (RFC 8707) | Hecho: solo el de la propia aplicación, y obligatorio si esta lo exige |
| Registro de clientes | Preregistro. CIMD opcional, `EXPERIMENTAL`, con lista de dominios: es un borrador (`-03`, noviembre de 2026) y descargar documentos ajenos abre SSRF. **Registro dinámico desactivado**: la especificación lo declara obsoleto |
| Metadatos del recurso (RFC 9728) | Los publica **cada servidor MCP**. KronIAM publica los de su propia API, `/api/v1/`, y los anuncia en su 401 |

Un servidor MCP no reenvía a otra API el token que recibe: pide el suyo para esa audiencia.

## A2A 1.0: subconjunto

Entra que la tarjeta declare KronIAM como esquema de seguridad, con `client_credentials` o código; tarjeta pública sin datos sensibles; autorización por tarea, sin revelar si una ajena existe; y una habilidad de lectura. Quedan fuera tarjetas firmadas, mTLS, notificaciones *push*, tareas largas y transmisión.

## Superficie administrativa propia (B)

| Fase | Operaciones | Condición |
|---|---|---|
| E6, MCP | Consultar aplicaciones, roles, estado de capacidades y auditoría permitida | Rol de lectura y alcance específico |
| E7, MCP | Suspender un usuario, revocar una sesión, invitar | Aprobación por operación |
| E7, A2A | Una consulta equivalente | Igual |
| Nunca | Crear propietarios, leer secretos, exportar claves, desactivar la auditoría o el segundo factor de la instancia | — |

## Agnara

Runtime de capacidades para agentes, publicado aparte. Consultado el 2026-12-20, versión 1.0.4: exige Python 3.14, habla MCP `2026-07-28`, su A2A es provisional y deja autenticación, sesiones y transacciones al anfitrión. **No se ha ejecutado junto a KronIAM.**

1. Repositorios y versiones independientes. **Agnara nunca depende de KronIAM**, y KronIAM funciona completo sin ella: será el extra `kroniam[agnara]` ([ADR-13](06-decisiones.md#adr-13)).
2. Solo se usan nombres públicos de la versión instalada, comprobados antes de escribir código; los provisionales, solo dentro de `integrations/agnara` y con versión exacta.
3. Los consumidores de KronIAM usan OIDC y OAuth estándar. Ninguna guía exige Agnara.
4. Su política de alcances es un filtro adicional. **La autorización que cuenta está en los servicios de KronIAM**, los mismos que usa la consola.
5. Si falta algo general, se propone en su repositorio; si es de identidad, se resuelve aquí. Ninguna etapa espera: la alternativa es el SDK oficial de MCP.

Riesgo conocido: KronIAM es síncrono y Agnara, asíncrona; su integración con Django no se ha probado con un servidor real. Las diez mejoras que convendría proponerle, no enviadas, están en el commit `4b675c9`, `docs/10-contrato-agnara.md`.
