# Documentación de KronIAM

Índice único. La versión estable es la **1.0.0**; lo que cambia en cada una está en el [registro de cambios](../CHANGELOG.md).

**Para usarlo:** [instalar](guias/instalar.md) · [producción con TLS](guias/produccion.md) · [copiar, restaurar y actualizar](guias/copia.md) · [pasar a PostgreSQL](guias/postgresql.md) · [recuperar el acceso](guias/recuperar.md) · [correo](guias/correo.md) · [segundo factor, passkeys y proveedores](guias/acceso.md) · [personas, roles y datos propios](guias/personas.md) · [importar personas](guias/importar.md) · [organizaciones y grupos](guias/organizaciones.md) · [auditoría, mantenimiento y API](guias/auditoria.md).

**Para integrar una aplicación:** [guía y cuatro ejemplos](guias/integrar.md) · [contrato: qué recibe, cuánto dura y qué no cambia](guias/contrato.md).

**Para continuar el trabajo:** [ESTADO](ESTADO.md) → [roadmap](13-roadmap.md#paquetes-hasta-la-versión-10).

| Documento | Responde a |
|---|---|
| [ESTADO](ESTADO.md) | ¿Qué está hecho y qué sigue? |
| [01 Visión y alcance](01-vision-y-alcance.md) | ¿Qué será y qué no? ¿Cómo se mide "rápido"? |
| [04 Capacidades y configuración](04-capacidades-y-configuracion.md) | ¿Qué es base, qué es opcional y cómo se activa? |
| [05 Arquitectura y dominio](05-arquitectura-y-dominio.md) | ¿Cómo se organiza el código y los datos? |
| [06 Decisiones](06-decisiones.md) | ¿Por qué así y qué se descartó? |
| [07 Arranque inicial](07-arranque-inicial.md) | ¿Cómo se crea y recupera al administrador? |
| [08 Seguridad](08-seguridad.md) | ¿Qué amenazas y límites hay? |
| [09 Imagen y operación](09-imagen-y-operacion.md) | ¿Cómo se despliega, copia y actualiza? |
| [10 Contrato con Agnara](10-contrato-agnara.md) | ¿Cómo se relacionan ambos proyectos? |
| [11 Agentes, MCP y A2A](11-agentes-mcp-a2a.md) | ¿Cómo se da identidad y límites a un agente? |
| [12 Interfaces, identidad visual y documentación](12-interfaces-y-documentacion.md) | ¿Qué ve cada persona, con qué piezas y qué recibe una aplicación? |
| [13 Roadmap](13-roadmap.md) | ¿En qué orden y en qué versión? |
| [15 Pruebas y compatibilidad](15-pruebas-y-compatibilidad.md) | ¿Qué evidencia hace falta? |
| [Conformidad OIDC](conformidad/README.md) | ¿Qué resultado da la suite oficial? |

## Etiquetas

| Etiqueta | Significa |
|---|---|
| `PROPUESTA` | Diseñada, sin código |
| `EXPERIMENTAL` | Depende de un borrador o de una API provisional |

Lo que no lleva etiqueta está hecho. Lo implementado y su evidencia están en [ESTADO](ESTADO.md#hecho). Los datos externos son del 2026-12-20.
