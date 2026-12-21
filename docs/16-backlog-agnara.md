# 16. Backlog propuesto para Agnara

Son propuestas generales, **no enviadas**: no se modificó ni se abrió nada en su repositorio. Su mantenedor decide. Se basan en la versión 1.0.4 ([contrato](10-contrato-agnara.md)).

La identidad, los roles y las organizaciones **no** se piden a Agnara.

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
