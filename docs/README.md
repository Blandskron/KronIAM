# Documentación de KronIAM

Índice único. La versión estable es la **1.1.0**; lo que cambia en cada una está en el [registro de cambios](../CHANGELOG.md).

## Para usarlo

| Quiero… | Guía |
|---|---|
| Que un agente de código lo añada a mi proyecto | [Agente](guias/agente.md) |
| Integrar una aplicación | [Integrar, con cinco ejemplos](guias/integrar.md) · [contrato](guias/contrato.md) |
| Hacer yo las pantallas, con KronIAM en una red privada | [Tu propio front](guias/front.md) |
| Dar identidad a un servicio, un agente o un servidor MCP | [Servicios y agentes](guias/servicios.md) |
| Instalarlo | [En mi equipo](guias/instalar.md) · [desde el código](guias/instalar.md#desde-el-código) · [en producción con TLS](guias/produccion.md) |
| Consultar una variable, una orden o el manifiesto | [Referencia](guias/referencia.md) |
| Copiar, restaurar, actualizar o pasar a PostgreSQL | [Copia](guias/copia.md) |
| Volver a entrar como administrador | [Recuperar](guias/recuperar.md) |
| Gestionar personas | [Personas, roles y datos propios](guias/personas.md) · [organizaciones y grupos](guias/organizaciones.md) · [importar](guias/importar.md) |
| Configurar cómo se entra | [Correo, segundo factor, passkeys y proveedores](guias/acceso.md) |
| Ver qué ha pasado | [Auditoría y mantenimiento](guias/auditoria.md) |
| Ver cada operación de la API | `/api/docs/` y `/api/redoc/` en tu instancia · [OpenAPI](api/openapi-v1.json) |

## Para cambiarlo

Empieza por [CONTRIBUTING.md](../CONTRIBUTING.md), las ramas y los pull requests, y [AGENTS.md](../AGENTS.md) → [ESTADO](ESTADO.md) → [roadmap](13-roadmap.md).

| Documento | Responde a |
|---|---|
| [ESTADO](ESTADO.md) | ¿Qué está hecho, qué lo prueba, con qué es compatible y qué no se ha probado? |
| [05 Arquitectura, dominio y capacidades](05-arquitectura-y-dominio.md) | ¿Qué entra en el producto, cómo se organizan el código y los datos y cómo se activa lo opcional? |
| [06 Decisiones](06-decisiones.md) | ¿Por qué así y qué se descartó? |
| [08 Seguridad](08-seguridad.md) | ¿Qué amenazas y límites hay? |
| [09 Imagen y operación](09-imagen-y-operacion.md) | ¿Cómo se construye, arranca, copia y publica? |
| [12 Interfaces e identidad visual](12-interfaces-y-documentacion.md) | ¿Qué ve cada persona y con qué piezas? |
| [13 Roadmap](13-roadmap.md) | ¿Qué falta? Es la única lista de tareas |

Todo lo que describen está hecho; lo que falta solo está en el roadmap.

[test_guides.py](../tests/test_guides.py) ejecuta las órdenes de las guías tal como están escritas y [test_docs.py](../tests/test_docs.py) comprueba cada enlace: una guía cuya prueba falla no se publica. `AGENTS.md` es la única fuente de reglas para quien cambia KronIAM; para quien lo usa, [llms.txt](../llms.txt) es un índice sin reglas propias.
