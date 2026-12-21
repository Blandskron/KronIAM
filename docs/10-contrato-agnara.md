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

Ninguna etapa de KronIAM espera a Agnara. Si una mejora no llega, se usa el SDK oficial de MCP directamente. Las mejoras solicitadas están en el [backlog separado](16-backlog-agnara.md).
