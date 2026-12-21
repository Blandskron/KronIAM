# 10. Contrato con Agnara

## Qué es y qué se comprobó

Agnara es un runtime de capacidades para agentes, publicado aparte. Consulta: 2026-12-20, `HEAD` `1c382bb5b14fbe4723d81e3b00d79c458f306530`, Apache-2.0.

| Hecho | Evidencia |
|---|---|
| **La versión publicada es 1.0.4** (2026-11-10), no 1.0.3 como indicaba el encargo | PyPI |
| La API A2A provisional está publicada: el paquete `agnara-a2a` 1.0.4 exporta 8 nombres; el 1.0.3 estaba vacío | Contenido de ambos paquetes |
| README, `llms.txt`, guía de agentes y documentos de madurez siguen hablando de 1.0.3 y de A2A "sin publicar" | Repositorio |
| Exige Python ≥ 3.14 | Metadatos |
| `agnara-mcp` 1.0.4 fija `mcp==2.2.0`; el último `mcp` es 2.4.0. Protocolo: solo `2026-07-28` | Metadatos y código |
| `agnara-a2a` fija `a2a-sdk[http-server]==1.3.0`; el último es 1.4.1 | Metadatos |
| 174 nombres públicos: 166 estables en 1.x y 8 provisionales | `docs/public-api.json` |
| No aporta autenticación, sesiones ni transacciones: son del anfitrión | Documentación |

No se ejecutó Agnara junto a KronIAM: no hay código que integrar.

## Reglas

1. Repositorios, roadmaps y versiones independientes.
2. **Agnara nunca depende de KronIAM.**
3. KronIAM funciona completo sin Agnara. Es el extra `kroniam[agnara]`, desde E6.
4. Solo se usan nombres de `docs/public-api.json`. Los provisionales, únicamente dentro de `integrations/agnara` y con versión exacta.
5. Los consumidores de KronIAM usan OIDC y OAuth estándar. Ninguna guía exige Agnara.
6. No se copia su núcleo ni se inventan sus API.

| Va a Agnara | Va a KronIAM |
|---|---|
| Ciclo de vida del transporte MCP, puente con anfitriones síncronos | Usuarios, organizaciones, roles, credenciales |
| Punto de extensión para que el anfitrión aporte un principal | Emitir y validar tokens |
| Contrato de confirmación duradera | Quién puede aprobar y con qué evidencia |
| Eventos genéricos de ejecución | Auditoría de identidad |

## Encaje previsto

```text
Petición MCP → KronIAM valida token, audiencia y estado
             → principal de Agnara, construido por KronIAM
             → política de alcances de Agnara (primer filtro)
             → servicio de dominio de KronIAM (decisión definitiva)
             → auditoría de KronIAM
```

La política de Agnara es un filtro adicional. **La autorización que cuenta está en los servicios de KronIAM**, los mismos que usa la consola, de modo que un error de integración no abre una puerta distinta.

Nombres públicos que se espera usar: `Agnara`, `App`, `Principal`, `ScopePolicy`, `Confirmation`, `ConfirmationVerifier`, y de `agnara_mcp`: `Mcp`, `McpAuthorization`, `McpPrincipalMapper`, `build_mcp_server`. T6-07 los comprobará contra la versión instalada antes de escribir código.

## Compatibilidad

| Componente | KronIAM | Agnara 1.0.4 | Resultado |
|---|---|---|---|
| Python | 3.14 | ≥ 3.14 | Compatible por metadatos |
| Django | 5.2 LTS | No depende. Su ejemplo usa Django con peticiones simuladas | **Sin prueba con servidor real** |
| Modelo de ejecución | Síncrono | Asíncrono, ligado a un bucle | Riesgo: AGN-02 |
| MCP | 2026-07-28 | 2026-07-28 | Coincide |
| A2A | 1.0 | Perfil parcial: una capacidad por superficie, sin tareas largas ni notificaciones | Parcial |

## Ciclo de validación conjunta

1. KronIAM entrega una capacidad con sus pruebas, sin Agnara.
2. Se integra con una versión **publicada** de Agnara.
3. Corren las pruebas de ambos lados del contrato.
4. Si aparece una carencia general, se abre en Agnara; si es de identidad, se resuelve en KronIAM.
5. Se registran las versiones compatibles en [pruebas](15-pruebas-y-compatibilidad.md#matriz-de-compatibilidad).

Ninguna etapa de KronIAM espera a Agnara. Si una mejora no llega, se usa el SDK oficial de MCP directamente. Las mejoras que convendría proponer están abajo.

## Mejoras que convendría proponer

Son propuestas generales, **no enviadas**: no se modificó ni se abrió nada en su repositorio. Su mantenedor decide. La identidad, los roles y las organizaciones **no** se piden a Agnara.

| ID | Mejora | Problema observado | Criterio de aceptación | Est. | Útil para | Alternativa si no llega |
|---|---|---|---|---|---|---|
| AGN-01 | Actualizar la documentación a 1.0.4 | Varios documentos dicen que A2A no está publicado | Una prueba compara la versión y el estado declarados con los paquetes publicados | 2 | Todos | Leer los paquetes |
| AGN-02 | Anfitrión síncrono real | La integración con Django es una prueba con peticiones simuladas, sin middleware, rutas ni servidor | Ejemplo con servidor real; varios hilos; el cierre libera recursos; prueba de concurrencia | 8 | E6 | Proceso ASGI aparte |
| AGN-03 | Transporte MCP empaquetado | El ciclo de vida HTTP figura como planificado | El anfitrión monta el transporte con una función pública; un cliente MCP oficial lista y llama herramientas; arranque y cierre probados | 8 | E6 | SDK oficial de MCP |
| AGN-04 | Ampliar la versión de `mcp` admitida | Fijada en 2.2.0, con 2.4.0 publicada | CI contra la mínima y la última admitidas; política de actualización escrita | 3 | E6 | Entorno separado |
| AGN-05 | Principal aportado por el anfitrión en HTTP | `agnara-http` trabaja con principal anónimo | Punto de extensión que recibe la petición y devuelve principal o rechazo; si falla, deniega | 5 | E6 | No usar `agnara-http` |
| AGN-06 | Confirmación duradera | El verificador de ejemplo vive en un proceso | Interfaz para guardar y reanudar; sobrevive a un reinicio; la evidencia queda ligada a operación y argumentos | 8 | E7 | Aprobaciones propias de KronIAM antes de invocar |
| AGN-07 | Idempotencia duradera | Solo hay almacén en memoria | Contrato documentado y batería de pruebas reutilizable para almacenes de terceros | 5 | E7 | Clave de idempotencia en KronIAM |
| AGN-08 | Contexto de delegación genérico | No distingue a quien actúa de aquel en cuyo nombre actúa | El contexto transporta ambos de forma opaca, sin interpretar permisos | 5 | E7 | Atributos del principal |
| AGN-09 | Eventos de ejecución | La auditoría está planificada | Eventos de inicio, denegación y fin con correlación, sin argumentos sensibles por defecto | 5 | E6 | Auditar en los servicios |
| AGN-10 | Varias habilidades A2A por superficie | Hoy una | Tarjeta con varias habilidades; cada una con su política; prueba con cliente oficial | 8 | E7 | Una superficie por habilidad |

Orden sugerido: AGN-01, AGN-04, AGN-03, AGN-02, AGN-05, AGN-09, y después AGN-06 a AGN-08 y AGN-10.

**Ninguna bloquea a KronIAM hasta E6**, y todas tienen alternativa.
