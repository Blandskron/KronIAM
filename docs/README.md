# Documentación de KronIAM

Índice único. La versión estable es la **1.0.1**; lo que cambia en cada una está en el [registro de cambios](../CHANGELOG.md).

## Para usarlo

| Quiero… | Guía |
|---|---|
| Que un agente de código lo añada a mi proyecto | [Agente](guias/agente.md) |
| Integrar una aplicación | [Integrar, con cuatro ejemplos](guias/integrar.md) · [contrato](guias/contrato.md) |
| Dar identidad a un servicio, un agente o un servidor MCP | [Servicios y agentes](guias/servicios.md) |
| Instalarlo | [En mi equipo](guias/instalar.md) · [desde el código](guias/codigo.md) · [en producción con TLS](guias/produccion.md) |
| Consultar una variable, una orden o el manifiesto | [Referencia](guias/referencia.md) |
| Copiar, restaurar y actualizar | [Copia](guias/copia.md) · [pasar a PostgreSQL](guias/postgresql.md) |
| Volver a entrar como administrador | [Recuperar](guias/recuperar.md) |
| Gestionar personas | [Personas, roles y datos propios](guias/personas.md) · [organizaciones y grupos](guias/organizaciones.md) · [importar](guias/importar.md) |
| Configurar cómo se entra | [Correo](guias/correo.md) · [segundo factor, passkeys y proveedores](guias/acceso.md) |
| Ver qué ha pasado | [Auditoría, mantenimiento y API](guias/auditoria.md) |

## Para cambiarlo

Empieza por [CONTRIBUTING.md](../CONTRIBUTING.md), las ramas y los pull requests, y [AGENTS.md](../AGENTS.md) → [ESTADO](ESTADO.md) → [roadmap](13-roadmap.md).

| Documento | Responde a |
|---|---|
| [ESTADO](ESTADO.md) | ¿Qué está hecho, qué lo prueba y qué sigue? |
| [05 Arquitectura, dominio y capacidades](05-arquitectura-y-dominio.md) | ¿Qué entra en el producto, cómo se organizan el código y los datos y cómo se activa lo opcional? |
| [06 Decisiones](06-decisiones.md) | ¿Por qué así y qué se descartó? |
| [08 Seguridad](08-seguridad.md) | ¿Qué amenazas y límites hay? |
| [09 Imagen y operación](09-imagen-y-operacion.md) | ¿Cómo se construye, arranca, copia y publica? |
| [11 Agentes, MCP, A2A y Agnara](11-agentes-mcp-a2a.md) | ¿Qué hay para agentes y qué es todavía `PROPUESTA`? |
| [12 Interfaces e identidad visual](12-interfaces-y-documentacion.md) | ¿Qué ve cada persona y con qué piezas? |
| [13 Roadmap](13-roadmap.md) | ¿Qué falta y en qué orden? |
| [15 Pruebas y compatibilidad](15-pruebas-y-compatibilidad.md) | ¿Con qué está probado, qué da la suite oficial de OpenID y qué no se ha probado? |

`PROPUESTA` es algo diseñado, sin código; `EXPERIMENTAL`, que depende de un borrador. Lo que no lleva etiqueta está hecho.
