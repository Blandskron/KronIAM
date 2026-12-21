# Arquitectura y conceptos

## Responsabilidades

`djago_auth/djago_auth/` es la configuración del proyecto: settings, URL raíz y entrypoints WSGI/ASGI. `autentication/` concentra el caso de uso OAuth. Los templates están a nivel de proyecto porque son la interfaz completa de este laboratorio; los estilos viven en `static/`.

No hay modelos propios. Google confirma la identidad y la aplicación crea o reutiliza `django.contrib.auth.models.User` usando el correo como `username`. Django almacena la identidad del usuario en su sesión; Google no reemplaza el sistema de permisos local.

## Recorrido de una petición

1. `djago_auth/urls.py` delega las rutas de la interfaz a `autentication/urls.py`.
2. `dashboard_page` usa `login_required`. Un visitante anónimo es redirigido al login.
3. `login_with_google` construye la URL absoluta del callback y Authlib inicia OAuth.
4. Google devuelve al navegador al callback junto con un código temporal.
5. Authlib valida el estado, intercambia el código y expone `userinfo`.
6. La vista exige un correo marcado como verificado, crea o reutiliza el usuario y llama a `django_login`.
7. Django envía el dashboard renderizado y mantiene la sesión mediante una cookie.

Los tests sustituyen el cliente de Authlib con mocks. Así prueban nuestra lógica de manera rápida y determinista sin probar nuevamente el servicio de Google.

## Decisiones deliberadas

- **Function-Based Views:** el flujo corto queda visible en orden, ideal para una introducción.
- **SQLite:** no hace falta administrar otro servicio para estudiar autenticación.
- **URLs con namespace:** evita colisiones al agregar futuras apps.
- **Logout por POST:** una acción que cambia estado incluye CSRF y no se dispara al precargar un enlace.
- **Sin modelo de usuario personalizado:** el proyecto no necesita datos adicionales; agregarlo ocultaría la lección principal.
- **Nombre `autentication`:** contiene un error ortográfico histórico, pero renombrarlo rompería imports y aportaría poco valor educativo.

## Límites y seguridad

Las credenciales nunca deben entrar al repositorio. `OAUTH_ALLOW_INSECURE_HTTP` existe únicamente para localhost. Las excepciones del proveedor se registran en el servidor y el navegador recibe un mensaje comprensible sin detalles sensibles.

Para producción se requiere una revisión específica: HTTPS, cookies seguras, proxy confiable, base de datos administrada, servidor WSGI/ASGI y gestión de secretos. El Dockerfile de este laboratorio ejecuta `runserver` intencionalmente y no pretende representar ese despliegue.
