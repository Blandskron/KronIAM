# 14. Backlog del primer hito (E1, versión 0.1)

**Demostración del hito:** con la imagen construida, instalar en el puerto 8080, obtener el código, crear el administrador, entrar, eliminar y recrear el contenedor conservando el volumen, entrar otra vez, y restaurar una copia en una instalación vacía.

## Orden y ciclos

| Ciclo | Tareas | Puntos | Qué se puede enseñar al terminar |
|---|---|---|---|
| **C5 Cierre** | T1-16 | 5 | Recorrido completo medido y documentado |

Aquí solo figura lo **pendiente**: 1 tarea, 5 puntos. El resto de T1-01 a T1-17 está hecho; su resultado está en el [estado](ESTADO.md#hecho) y sus fichas, en el historial de Git.

## Tareas

### T1-16 · Recorrido completo, medición y guías
- **Problema:** las promesas de tiempo necesitan datos.
- **Resultado:** prueba de navegador contra la imagen, informe M1-M4 y guías de E1.
- **Alcance:** demostración del hito; guías de instalación, copia y recuperación.
- **Depende de:** nada pendiente.
- **Componentes:** `tests/e2e`, `docs`.
- **Criterios de aceptación:**
  - La demostración corre automatizada en ambos motores.
  - M2 y M3 con al menos 20 repeticiones, equipo descrito y p50/p95; M4 con al menos 3 personas, o declarado pendiente.
  - Si no se cumple un objetivo, se publica el dato y se revisa el objetivo; no se oculta.
  - Otra persona completa la guía sin ayuda.
- **Estimación:** 5
