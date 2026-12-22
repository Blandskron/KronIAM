# Documentación de KronIAM

Índice único. La versión estable es la **1.0.0**; lo que cambia en cada una está en el [registro de cambios](../CHANGELOG.md).

## Para usarlo

| Quiero… | Guía |
|---|---|
| Que un agente de código lo añada a mi proyecto | [Agente](guias/agente.md) |
| Integrar una aplicación | [Integrar, con cuatro ejemplos](guias/integrar.md) · [contrato](guias/contrato.md) |
| Instalarlo | [En mi equipo](guias/instalar.md) · [en producción con TLS](guias/produccion.md) |
| Consultar una variable, una orden o el manifiesto | [Referencia](guias/referencia.md) |
| Copiar, restaurar y actualizar | [Copia](guias/copia.md) · [pasar a PostgreSQL](guias/postgresql.md) |
| Volver a entrar como administrador | [Recuperar](guias/recuperar.md) |
| Gestionar personas | [Personas, roles y datos propios](guias/personas.md) · [organizaciones y grupos](guias/organizaciones.md) · [importar](guias/importar.md) |
| Configurar cómo se entra | [Correo](guias/correo.md) · [segundo factor, passkeys y proveedores](guias/acceso.md) |
| Ver qué ha pasado | [Auditoría, mantenimiento y API](guias/auditoria.md) |

## Para cambiarlo

Empieza por [AGENTS.md](../AGENTS.md) → [ESTADO](ESTADO.md) → [roadmap](13-roadmap.md).

| Documento | Responde a |
|---|---|
| [ESTADO](ESTADO.md) | ¿Qué está hecho, qué lo prueba y qué sigue? |
| [04 Capacidades y configuración](04-capacidades-y-configuracion.md) | ¿Qué es base, qué es opcional y cómo se activa? |
| [05 Arquitectura y dominio](05-arquitectura-y-dominio.md) | ¿Qué entra en el producto y cómo se organizan el código y los datos? |
| [06 Decisiones](06-decisiones.md) | ¿Por qué así y qué se descartó? |
| [08 Seguridad](08-seguridad.md) | ¿Qué amenazas y límites hay? |
| [09 Imagen y operación](09-imagen-y-operacion.md) | ¿Cómo se construye, arranca, copia y publica? |
| [10 Contrato con Agnara](10-contrato-agnara.md) | ¿Cómo se relacionan ambos proyectos? |
| [11 Agentes, MCP y A2A](11-agentes-mcp-a2a.md) | ¿Cómo se dará identidad a un agente? (`PROPUESTA`) |
| [12 Interfaces e identidad visual](12-interfaces-y-documentacion.md) | ¿Qué ve cada persona y con qué piezas? |
| [13 Roadmap](13-roadmap.md) | ¿Qué falta y en qué orden? |
| [15 Pruebas y compatibilidad](15-pruebas-y-compatibilidad.md) | ¿Qué evidencia hace falta? |
| [Conformidad OIDC](conformidad/README.md) | ¿Qué resultado da la suite oficial? |

Los números que faltan son de documentos fusionados en otros. `PROPUESTA` es algo diseñado, sin código; `EXPERIMENTAL`, que depende de un borrador. Lo que no lleva etiqueta está hecho. Los datos externos son del 2026-12-20.
