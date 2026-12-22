# Ejemplos de integración

Aplicaciones ajenas a KronIAM que entran con él por OpenID Connect. Cada una fija sus dependencias y no importa nada del producto.

| Carpeta | Qué es |
|---|---|
| [django](django/app.py) | Aplicación web con Authlib; también en un contenedor, por la dirección interna |
| [fastapi](fastapi/api.py) | API que acepta solo tokens de su recurso, por introspección |
| [frontend](frontend/app.js) | Página sin servidor: código con PKCE y canje desde su origen |
| [node](node/server.mjs) | Aplicación Express con openid-client |

Cómo registrarlas y arrancarlas: [guía de integración](../docs/guias/integrar.md). La CI las prueba contra la imagen con [test_examples.py](../tests/test_examples.py).

Son ejemplos: guardan la sesión en memoria o en una cookie, usan servidores de desarrollo y no llevan TLS. En producción, cada aplicación va detrás de HTTPS.
