# 14. Backlog del primer hito (E1, versión 0.1)

**Demostración del hito:** con la imagen construida, instalar en el puerto 8080, obtener el código, crear el administrador, entrar, eliminar y recrear el contenedor conservando el volumen, entrar otra vez, y restaurar una copia en una instalación vacía.

## Orden y ciclos

| Ciclo | Tareas | Puntos | Qué se puede enseñar al terminar |
|---|---|---|---|
| **C4 Contenedor** | T1-12, T1-13, T1-14 | 16 | Imagen limpia, copia y restauración |
| C5 Cierre | T1-15, T1-16 | 8 | Recorrido completo medido y documentado |

Aquí solo figura lo **pendiente**: 5 tareas, 24 puntos. T1-01 a T1-11 y T1-17 están hechas; su resultado está en el [estado](ESTADO.md#hecho) y sus fichas, en el historial de Git.

```mermaid
flowchart LR
  T12[T1-12] --> T13[T1-13] --> T15[T1-15]
  T14[T1-14] --> T16[T1-16]
  T15 --> T16
```

## Tareas

### T1-12 · Imagen de contenedor
- **Problema:** la persona no debe compilar nada.
- **Resultado:** imagen local reproducible.
- **Alcance:** Dockerfile multietapa, `.dockerignore` de lista permitida, arranque, migración, parada. Elegir servidor web.
- **Depende de:** nada pendiente.
- **Componentes:** `Dockerfile`, `deploy`.
- **Criterios de aceptación:**
  - Arranca sin red, con usuario sin privilegios y raíz de solo lectura.
  - El servidor web no registra rutas: `/recover/…` contiene un secreto. El registro propio ya las omite.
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
- **Depende de:** nada pendiente.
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
- **Depende de:** T1-14, T1-15.
- **Componentes:** `tests/e2e`, `docs`.
- **Criterios de aceptación:**
  - La demostración corre automatizada en ambos motores.
  - M2 y M3 con al menos 20 repeticiones, equipo descrito y p50/p95; M4 con al menos 3 personas, o declarado pendiente.
  - Si no se cumple un objetivo, se publica el dato y se revisa el objetivo; no se oculta.
  - Otra persona completa la guía sin ayuda.
- **Estimación:** 5
