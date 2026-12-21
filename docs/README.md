# Documentación de KronIAM

Índice único. KronIAM está **en desarrollo**: hay una imagen para probar.

**Para usarlo:** [instalar](guias/instalar.md) · [copiar, restaurar y actualizar](guias/copia.md) · [recuperar el acceso](guias/recuperar.md) · [personas y roles](guias/personas.md) y [auditoría, mantenimiento y API](guias/auditoria.md).

**Para continuar el trabajo:** [ESTADO](ESTADO.md) → [backlog del primer hito](14-backlog-hito-1.md).

| Documento | Responde a |
|---|---|
| [ESTADO](ESTADO.md) | ¿Qué está hecho y qué sigue? |
| [01 Visión y alcance](01-vision-y-alcance.md) | ¿Qué será y qué no? ¿Cómo se mide "rápido"? |
| [02 Inventario de referencias](02-inventario-referencias.md) | ¿Qué había en los siete proyectos de referencia y qué se reutiliza? |
| [03 Comparación de productos](03-comparacion-productos.md) | ¿Qué hacen otros 50 y qué se adopta? |
| [04 Capacidades y configuración](04-capacidades-y-configuracion.md) | ¿Qué es base, qué es opcional y cómo se activa? |
| [05 Arquitectura y dominio](05-arquitectura-y-dominio.md) | ¿Cómo se organiza el código y los datos? |
| [06 Decisiones](06-decisiones.md) | ¿Por qué así y qué se descartó? |
| [07 Arranque inicial](07-arranque-inicial.md) | ¿Cómo se crea y recupera al administrador? |
| [08 Seguridad](08-seguridad.md) | ¿Qué amenazas y límites hay? |
| [09 Imagen y operación](09-imagen-y-operacion.md) | ¿Cómo se despliega, copia y actualiza? |
| [10 Contrato con Agnara](10-contrato-agnara.md) | ¿Cómo se relacionan ambos proyectos? |
| [11 Agentes, MCP y A2A](11-agentes-mcp-a2a.md) | ¿Cómo se da identidad y límites a un agente? |
| [12 Interfaces y documentación](12-interfaces-y-documentacion.md) | ¿Qué ve cada persona? |
| [13 Roadmap](13-roadmap.md) | ¿En qué orden? |
| [14 Backlog del primer hito](14-backlog-hito-1.md) | ¿Qué se construye primero, exactamente? |
| [15 Pruebas y compatibilidad](15-pruebas-y-compatibilidad.md) | ¿Qué evidencia hace falta? |
| [16 Backlog de Agnara](16-backlog-agnara.md) | ¿Qué mejoras generales convendría proponer allí? |
| [17 Prueba de django-oauth-toolkit](17-prueba-dot.md) | ¿Qué hace la biblioteca de OIDC y qué debe añadir KronIAM? |
| [18 Sistemas consumidores](18-sistemas-consumidores.md) | ¿Qué necesita quien se integra y en qué versión llega? |
| [19 Evolución visual](19-evolucion-visual.md) | ¿Cómo se adopta el KronDesignSystem y la identidad? |

## Etiquetas

| Etiqueta | Significa |
|---|---|
| `EXISTENTE EN REFERENCIA` | Estaba en alguno de los siete proyectos, hoy en el historial; no en KronIAM |
| `PROPUESTA` | Diseñada, sin código |
| `EXPERIMENTAL` | Depende de un borrador o de una API provisional |
| `IMPLEMENTADA EN KRONIAM` | Hay código integrado, con enlace |
| `VALIDADA` | Además, hay una prueba enlazada en la imagen real |

Lo implementado y su evidencia están en [ESTADO](ESTADO.md#hecho). Los datos externos son del 2026-12-20.
