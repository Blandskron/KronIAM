# 14. Backlog del primer hito (E1, versión 0.1)

**Demostración del hito:** con la imagen construida, instalar en el puerto 8080, obtener el código, crear el administrador, entrar, eliminar y recrear el contenedor conservando el volumen, entrar otra vez, y restaurar una copia en una instalación vacía.

## Orden y ciclos

| Ciclo | Tareas | Puntos | Qué se puede enseñar al terminar |
|---|---|---|---|
| **C1 Cimientos** | T1-01, T1-02, T1-03, T1-04 | 20 | El servicio arranca en los dos motores, crea sus claves y responde a salud |
| C2 Inicialización | T1-05, T1-06, T1-07, T1-08 | 17 | Una instancia se inicializa por terminal, una sola vez, aunque se intente en paralelo |
| C3 Navegador | T1-09, T1-10, T1-11, T1-17 | 16 | Asistente, acceso, consola y recuperación |
| C4 Contenedor | T1-12, T1-13, T1-14 | 16 | Imagen limpia, copia y restauración |
| C5 Cierre | T1-15, T1-16 | 8 | Recorrido completo medido y documentado |

**Primer ciclo que debe implementarse: C1**, en el orden T1-01 → T1-02 → T1-04 → T1-03. Una tarea por vez, cada una con sus pruebas.

```mermaid
flowchart LR
  T01[T1-01] --> T02[T1-02] --> T03[T1-03] --> T07[T1-07]
  T01 --> T04[T1-04] --> T05[T1-05] --> T07
  T04 --> T07
  T02 --> T06[T1-06] --> T07 --> T08[T1-08]
  T05 --> T09[T1-09]
  T06 --> T09
  T02 --> T10[T1-10] --> T11[T1-11]
  T08 --> T11
  T09 --> T11
  T03 --> T12[T1-12] --> T13[T1-13] --> T15[T1-15]
  T10 --> T12
  T07 --> T14[T1-14]
  T07 --> T17[T1-17]
  T09 --> T17
  T11 --> T16[T1-16]
  T14 --> T16
  T15 --> T16
  T17 --> T16
```

## Tareas

### T1-01 · Esqueleto del proyecto
- **Problema:** no hay producto; las referencias no deben mezclarse con él.
- **Resultado:** paquete instalable con la orden `kroniam`. Desde T1-05, los módulos están en la raíz.
- **Alcance:** `pyproject.toml`, bloqueo con hashes, módulos vacíos de E1, formato, tipos, CI. No incluye modelos.
- **Depende de:** nada.
- **Componentes:** raíz, módulos, `tests`, `.github/workflows`.
- **Criterios de aceptación:**
  - `kroniam check` termina bien con Python 3.14 y Django 5.2.
  - La CI ejecuta la suite en SQLite y PostgreSQL.
  - Una prueba falla si un módulo importa contra el sentido permitido o si algo importa una carpeta de referencia.
  - No se modifica ningún archivo de las siete referencias.
- **Estimación:** 5

### T1-02 · Configuración, registros y salud
- **Problema:** las referencias leen variables sin validar y confían en cualquier proxy.
- **Resultado:** configuración tipada que falla pronto y con mensajes claros.
- **Alcance:** variables y `*_FILE`, perfiles, URL pública, hosts, proxies, registros JSON, `/health/live` y `/health/ready`.
- **Depende de:** T1-01.
- **Componentes:** `core`.
- **Criterios de aceptación:**
  - Valor y archivo a la vez para un mismo dato impiden arrancar.
  - Perfil de producción con HTTP o SQLite impide arrancar.
  - `X-Forwarded-*` desde un origen no fiable se ignora; `Host` desconocido recibe 400.
  - Los registros ocultan contraseñas, códigos, cookies y cabecera `Authorization`.
  - Sin base accesible, `ready` responde 503 y `live` 200.
- **Estimación:** 5

### T1-03 · Claves y cifrado en el volumen
- **Problema:** cada instalación necesita secretos propios y duraderos.
- **Resultado:** clave maestra y `SECRET_KEY` creadas una vez; utilidad de cifrado con identificador de clave.
- **Alcance:** `/data/keys`, permisos, claves montadas, `instance.json`. No incluye claves OIDC.
- **Depende de:** T1-02.
- **Componentes:** `core`.
- **Criterios de aceptación:**
  - Dos procesos simultáneos terminan con la misma clave.
  - Una clave ausente con base inicializada impide arrancar y **no** genera otra.
  - Se puede cifrar con una clave nueva y leer lo cifrado con la anterior.
  - Un valor alterado no se descifra. No hay alternativa en claro.
- **Estimación:** 5

### T1-04 · Usuario y organización mínimos
- **Problema:** cambiar el modelo de usuario o añadir organización después es destructivo.
- **Resultado:** primera migración con las tablas estructurales.
- **Alcance:** usuario con UUID, correo normalizado, Argon2id y validadores; organización, membresía, rol y asignación mínimos. Sin interfaz.
- **Depende de:** T1-01.
- **Componentes:** `accounts`, `organizations`, `authorization`.
- **Criterios de aceptación:**
  - `Ana@X.org` y `ana@x.org` no pueden coexistir en ninguno de los dos motores.
  - Contraseña de 14 caracteres rechazada, frase de 64 aceptada, comunes rechazadas.
  - Migrar desde cero y comprobar migraciones pendientes no deja cambios.
  - No se crea ningún usuario, contraseña ni dato de demostración.
- **Estimación:** 5

### T1-05 · Auditoría esencial
- **Problema:** la inicialización ya debe dejar rastro.
- **Resultado:** servicio de auditoría de solo inserción.
- **Alcance:** modelo, servicio, limpieza de metadatos, correlación. Sin pantalla.
- **Depende de:** T1-04.
- **Componentes:** `audit`.
- **Criterios de aceptación:**
  - Si la operación se revierte, su evento también.
  - Actualizar o borrar un evento desde el modelo falla.
  - Un metadato con nombre sensible se oculta aunque esté anidado.
- **Estimación:** 3

### T1-06 · Límite de intentos en base de datos
- **Problema:** la memoria del proceso no se comparte y Redis no es obligatorio.
- **Resultado:** contador atómico por ventana.
- **Alcance:** servicio y limpieza; claves protegidas con HMAC.
- **Depende de:** T1-02.
- **Componentes:** `core`.
- **Criterios de aceptación:**
  - Con límite 10 y 50 intentos simultáneos pasan exactamente 10, en ambos motores.
  - La tabla no contiene correos ni direcciones IP en claro.
- **Estimación:** 3

### T1-07 · Inicialización atómica
- **Problema:** `Auth` convierte en superusuario al primer visitante.
- **Resultado:** servicio único que inicializa la instancia.
- **Alcance:** estado, código con hash, transacción, marcador y estado bloqueado. Diseño en [07](07-arranque-inicial.md).
- **Depende de:** T1-03, T1-04, T1-05, T1-06.
- **Componentes:** `installation`.
- **Criterios de aceptación:**
  - Con 20 intentos simultáneos y código válido se crea un solo administrador, en ambos motores y con procesos distintos.
  - Un fallo provocado en cada paso no deja usuario, organización ni estado parcial.
  - Código caducado, usado, sustituido o erróneo: rechazado con el mismo mensaje.
  - Un intento fallido cuenta aunque la transacción se revierta.
  - Base vacía con marcador: estado bloqueado, sin asistente.
  - Crear usuarios por cualquier otro camino no concede roles de plataforma.
- **Estimación:** 8

### T1-08 · Órdenes `setup-code` y `create-owner`
- **Problema:** hay que probar el control del servidor sin escribir secretos en registros.
- **Resultado:** emisión del código y alternativa sin navegador.
- **Alcance:** ambas órdenes y `KRONIAM_SETUP_CODE_FILE`.
- **Depende de:** T1-07.
- **Componentes:** `installation`.
- **Criterios de aceptación:**
  - El código aparece solo en esa terminal; ni registros ni base lo contienen.
  - No existe opción para pasar la contraseña como argumento.
  - En una instancia inicializada ambas fallan sin cambiar nada.
- **Estimación:** 3

### T1-09 · Acceso, sesión y cabeceras
- **Problema:** la consola necesita una sesión segura.
- **Resultado:** entrar y salir con contraseña.
- **Alcance:** vistas de acceso, cookies, CSRF, CSP, límites. Sin recuperación por correo.
- **Depende de:** T1-05, T1-06.
- **Componentes:** `accounts`.
- **Criterios de aceptación:**
  - El identificador de sesión cambia al entrar; salir exige POST e invalida la sesión en servidor.
  - Cuenta inexistente, contraseña errónea y cuenta suspendida dan la misma respuesta, con trabajo de hash equivalente.
  - `next` externo se ignora. Petición sin CSRF, rechazada.
  - En HTTPS la cookie lleva `Secure` y `__Host-`.
- **Estimación:** 5

### T1-10 · Plantilla base y sistema de diseño
- **Problema:** la interfaz debe ser coherente y funcionar sin Internet.
- **Resultado:** plantilla y componentes con KronDesignSystem 0.1.0-alpha.1.
- **Alcance:** activos fijados con hash, avisos de licencia, claro y oscuro, formulario, aviso y error.
- **Depende de:** T1-02.
- **Componentes:** `console`, estáticos.
- **Criterios de aceptación:**
  - Ninguna petición a otro dominio ni infracción de CSP en la consola del navegador.
  - Solo colores del sistema; identidad `kroniam`.
  - Análisis automático de accesibilidad sin errores y recorrido completo con teclado.
- **Estimación:** 3

### T1-11 · Asistente y consola inicial
- **Problema:** la persona debe poder terminar la instalación desde el navegador.
- **Resultado:** `/setup/`, inicio de consola, página Sistema y Django Admin restringido.
- **Alcance:** flujo de [07](07-arranque-inicial.md); sin gestión de personas.
- **Depende de:** T1-08, T1-09, T1-10.
- **Componentes:** `installation`, `console`.
- **Criterios de aceptación:**
  - Antes de inicializar, las demás rutas no funcionan; después, `/setup/` da 404.
  - Funciona sin JavaScript; los errores conservan lo escrito salvo contraseña y código.
  - La URL pública se confirma expresamente y se valida.
  - La página Sistema muestra perfil, base y ausencia de correo reales.
  - Django Admin: solo propietario y sin escritura en modelos de seguridad.
- **Estimación:** 5

### T1-12 · Imagen de contenedor
- **Problema:** la persona no debe compilar nada.
- **Resultado:** imagen local reproducible.
- **Alcance:** Dockerfile multietapa, `.dockerignore` de lista permitida, arranque, migración, parada. Elegir servidor web.
- **Depende de:** T1-03, T1-10.
- **Componentes:** `Dockerfile`, `deploy`.
- **Criterios de aceptación:**
  - Arranca sin red, con usuario sin privilegios y raíz de solo lectura.
  - Dos contenedores a la vez sobre PostgreSQL migran una sola vez.
  - SIGTERM termina la petición en curso y sale en 30 s.
  - El servidor elegido pasa la suite de humo en Python 3.14; si Gunicorn falla, se usa la alternativa y se registra.
- **Estimación:** 5

### T1-13 · Contenido y cadena de suministro
- **Problema:** hay claves de ejemplo y bases locales junto al producto.
- **Resultado:** control automático de la imagen.
- **Alcance:** inspección, SBOM, análisis de dependencias.
- **Depende de:** T1-12.
- **Componentes:** CI.
- **Criterios de aceptación:**
  - Falla si hay claves privadas, `.env`, bases SQLite o carpetas de referencia en cualquier capa. Se demuestra con un caso positivo de clave generada para la prueba.
  - El SBOM corresponde a los paquetes instalados.
  - Hallazgos críticos bloquean, salvo excepción escrita con caducidad.
- **Estimación:** 3

### T1-14 · Copia, verificación y restauración
- **Problema:** perder la clave maestra hace irrecuperable la instalación.
- **Resultado:** órdenes `backup create`, `verify` y `restore` para el perfil local.
- **Alcance:** SQLite y claves; guía con `pg_dump` para PostgreSQL.
- **Depende de:** T1-07.
- **Componentes:** `installation`, `core`.
- **Criterios de aceptación:**
  - Copiar durante escrituras produce una base íntegra.
  - Restaurar en vacío permite entrar con la misma contraseña; las sesiones antiguas no valen; `/setup/` sigue cerrado.
  - Restaurar sobre una instalación con datos se rechaza.
  - Copia alterada o contraseña errónea: rechazada sin escribir nada.
  - La guía de PostgreSQL se ha seguido de principio a fin una vez, con registro.
- **Estimación:** 8

### T1-15 · Puertos, etiquetas y arquitecturas
- **Problema:** hay que demostrar que la imagen no depende del puerto.
- **Resultado:** construcción etiquetada y pruebas de humo en CI.
- **Alcance:** construir y probar. **No publicar** sin autorización.
- **Depende de:** T1-13.
- **Componentes:** CI.
- **Criterios de aceptación:**
  - El mismo artefacto funciona publicado en 8000, 8080 y 9123.
  - La versión de la etiqueta, el paquete y la página Sistema coinciden.
  - `arm64` figura como soportada solo con su prueba verde.
- **Estimación:** 3

### T1-16 · Recorrido completo, medición y guías
- **Problema:** las promesas de tiempo necesitan datos.
- **Resultado:** prueba de navegador contra la imagen, informe M1-M4 y guías de E1.
- **Alcance:** demostración del hito; guías de instalación, copia y recuperación.
- **Depende de:** T1-11, T1-14, T1-15, T1-17.
- **Componentes:** `tests/e2e`, `docs`.
- **Criterios de aceptación:**
  - La demostración corre automatizada en ambos motores.
  - M2 y M3 con al menos 20 repeticiones, equipo descrito y p50/p95; M4 con al menos 3 personas, o declarado pendiente.
  - Si no se cumple un objetivo, se publica el dato y se revisa el objetivo; no se oculta.
  - Otra persona completa la guía sin ayuda.
- **Estimación:** 5

### T1-17 · Recuperar al administrador
- **Problema:** olvidar la contraseña no puede obligar a reinstalar.
- **Resultado:** `recover owner`, `recover grant-owner` y `recover reset-installation`.
- **Alcance:** lo descrito en [07](07-arranque-inicial.md#recuperar-al-administrador) para E1.
- **Depende de:** T1-07, T1-09.
- **Componentes:** `installation`, `accounts`.
- **Criterios de aceptación:**
  - El enlace sirve una vez, caduca y cierra las sesiones previas.
  - `grant-owner` se niega si hay un propietario activo.
  - `reset-installation` solo actúa en estado bloqueado y con confirmación escrita.
  - Ninguna orden reabre `/setup/` en una instancia inicializada; todas quedan auditadas.
- **Estimación:** 3
