# 12. Interfaces, identidad visual y documentación

## Tres superficies

| | Consola | Cuenta personal | Django Admin |
|---|---|---|---|
| Ruta | `/console/` | `/account/` | `/django-admin/` |
| Para | Administradores según rol | Cualquier usuario activo | Propietario, como herramienta técnica |
| Contiene | Aplicaciones, personas, organizaciones, auditoría y sistema | Nombre, contraseña, sesiones y permisos dados a aplicaciones. Segundo factor, passkeys y cuentas vinculadas | Diagnóstico: los campos listados en [admin.py](../console/admin.py) |
| Escritura | Por servicios de dominio | Por servicios de dominio | **Ninguna**, para no saltarse reglas ni auditoría |

Un usuario normal que abre `/console/` recibe 404. Cada vista declara su acceso con el mismo decorador que lo comprueba: `public`, `session_required` ([core/access.py](../core/access.py)) o `permission_required` ([authorization/access.py](../authorization/access.py)).

### Mapa de la consola

- **Inicio:** estado real de la instancia y siguiente paso recomendado.
- **Aplicaciones** ([código](../console/applications.py)): las de la organización del selector. Registrar de tipo web, frontend o API; issuer y descubrimiento con botón de copia; el secreto se ve una vez y pide la contraseña reciente; retornos, activar y desactivar; roles y a quién se conceden, a personas con caducidad o a grupos. La guía es [integrar](guias/integrar.md).
- **Personas:** alta, suspensión, baja, roles y cierre de sesiones ([guía](guias/personas.md)).
- **Organizaciones** ([código](../console/organizations.py)): la plataforma las crea y suspende; quien administra una ve solo las suyas, con sus miembros, roles y grupos. El selector de la cabecera aparece si la persona administra más de una. La navegación, lateral, muestra solo los apartados permitidos; uno nuevo es una línea en [context.py](../console/context.py).
- **Auditoría** y **Sistema:** versión, base, URL pública, copia y mantenimiento.
- **Capacidades:** las añadidas arriba, con su estado; el resto tras "Añadir capacidad".

### Lo irreversible

Sacar a un miembro, eliminar un grupo, crear otro secreto y dar de baja a una persona llevan un color propio y una página que dice qué pasará. La confirmación se exige en el servidor ([confirm.py](../console/confirm.py)): sin ella no cambia nada. Suspender, desactivar o retirar un rol se deshace con la acción contraria y no la pide.

### Tecnología

Plantillas Django con piezas reutilizables y poco JavaScript, servido localmente: seguir el tema del sistema y copiar al portapapeles. Todo formulario funciona sin JavaScript. No hay SPA: ninguna pantalla prevista la necesita.

## Identidad visual

La interfaz es **KronIAM by BLANDSKRON** sobre el [KronDesignSystem](https://github.com/Blandskron/KronDesignSystem) (KDS). El porqué está en [ADR-18](06-decisiones.md#adr-18).

- **Cabecera:** el logotipo de KronIAM, protagonista. **Firma:** los logotipos de KronIAM y BLANDSKRON unidos por `by`, en el pie de toda pantalla que lo tiene, también el acceso y el asistente. En el permiso destaca la aplicación que lo pide. Django Admin, Swagger UI y ReDoc muestran solo el nombre.
- **Color:** el acento de KDS para `kroniam`, `#0891B2`, el que le asigna su [registro de marcas](https://github.com/Blandskron/KronDesignSystem/blob/main/tokens/brands/registry.json), provisional allí. Los logotipos son de un solo color y no se tiñen con él.

### KronDesignSystem

Consultado el 2026-12-22: `HEAD` `980c122`, licencia MIT. `@blandskron/design-system` **0.1.0-alpha.1** es su única versión útil en npm: `EXPERIMENTAL`.

- La copia de [core/static/kds](../core/static/kds/origin.json) lleva la integridad de npm y el hash de cada archivo, que una prueba compara. Incluye los avisos de sus tipografías (OFL) e iconos (ISC/MIT). No se edita: [update_kds.py](../deploy/update_kds.py) la rehace desde una versión exacta, sin Node.
- Se activa en la plantilla base con `.kron`, `data-brand="kroniam"`, `data-theme` y `data-density`.
- WCAG 2.2 AA es su objetivo, no una certificación: KronIAM hace sus propias pruebas.

KronIAM no depende de KDS para funcionar, construirse ni evolucionar:

1. Ni CDN, ni Node, ni npm en la imagen o en el servidor.
2. Lo que falte se resuelve en la capa propia y, si es general, se propone a KDS. Publicar allí exige autorización.
3. Una sola capa, las [piezas](#piezas), conoce las clases `k-*`: cambiar de versión, o de sistema, la afecta solo a ella.
4. Solo presentación: ningún módulo de dominio, permiso, API ni protocolo cambia, y los datos mostrados no se amplían por estética.
5. La CSP no se relaja.
6. Las aplicaciones conectadas no tienen que usar KDS ni mostrar la marca.

### Logotipos recibidos

El propietario entregó los dos de BLANDSKRON el 2026-12-21 y los dos de KronIAM el 2026-12-22. Están, tal cual y con su hash, en [core/static/brand](../core/static/brand/NOTICE), junto al aviso de marca; las únicas plantillas que los usan son [logo.html y signature.html](../core/templates/brand), así que un derivado puede sustituirlos sin tocar pantallas.

| Variante | Para | Formato |
|---|---|---|
| Oscura: círculo relleno con el símbolo calado y el nombre | Tema claro | WebP con transparencia: 2000 × 414 el de BLANDSKRON, 2000 × 500 el de KronIAM |
| Blanca, pensada para fondo oscuro | Tema oscuro | Igual |

**Falta el original vectorial (SVG)**, sin el que no hay icono de pestaña nítido. No se redibuja ni se vectoriza por cuenta propia ([P-04](06-decisiones.md#pendientes-del-propietario)). La marca queda fuera de la licencia del código ([NOTICE](../NOTICE)).

### Piezas

Las pantallas no escriben clases de KDS: usan `{% ui "pieza" … %}`, disponible en toda plantilla ([ui.py](../core/templatetags/ui.py)). Cada pieza es una plantilla de [core/templates/ui](../core/templates/ui/) y solo recibe los valores que se le dan.

| Pieza | Uso |
|---|---|
| `button` | `label`, `variant` (`secondary`, `quiet`, `danger`), `href` para un enlace, `name`, `value`, `pressed`, `form`; `aria` si el texto no basta para distinguirlo |
| `post` … `endui` | Un formulario con su token: `action`, `layout` (`card`, `stack`, `row`), `native` para la validación del navegador |
| `field`, `form` | Un campo con su etiqueta, ayuda y errores; el formulario entero ya sale así con `{{ form }}` |
| `alert` … `endui` | `tone` (`error`, `success`, `warning`); los errores se anuncian al momento |
| `status` | `label` y `tone`, o `state` con el estado del modelo: una insignia que siempre lleva texto |
| `table` … `endui` | `labelledby`, `label` o `caption`; la única que se desplaza en horizontal |
| `empty` … `endui` | `title`, el texto dentro y, si hay, `action` con `href` |
| `pagination` | `page`, o `newer` y `older` por posición; conserva la búsqueda |
| `search`; `filters` … `endui` | Buscar en una lista; filtros plegados, con `open` y `reset` |
| `copy` | `id`, `value`, `note`, `inline`: un valor con su botón, que sin JavaScript no aparece |
| `row`, `grid`, `fieldset`, `select` … `endui` | Disposición y agrupación |
| `header` … `endui` | `title`, `id`, `lead`; dentro, las acciones |
| `card` … `endui` | `title`, `id` y `level`, opcionales |
| `confirm` … `endui` | `label`, `cancel`, `hidden`, `name`, `value`; dentro, qué pasará |

Una pantalla con navegación extiende [ui/shell.html](../core/templates/ui/shell.html). Ninguna pantalla usa clases `k-*`, y [test_pieces.py](../tests/test_pieces.py) falla si aparece una.

### Tema

Sistema, claro u oscuro, en el pie de cada pantalla. Son botones de un formulario: funcionan con teclado y sin JavaScript. La elección va en una cookie de un año del navegador ([theme.py](../core/theme.py)), así que sobrevive a salir y a reiniciarlo. Seguir al sistema sí necesita [theme.js](../core/static/kroniam/theme.js); sin él, la opción Sistema se ve clara.

| Herramienta | Tema |
|---|---|
| Django Admin y Swagger UI | El elegido, sin selector propio |
| ReDoc | Siempre claro: no trae un tema oscuro y sus colores van en estilos que genera él mismo |

### Pautas

- Una acción principal por tarea. Título, contexto y acción, en ese orden.
- Cada estado lleva texto, o icono con texto; nunca solo color.
- Lista vacía: explica qué es y ofrece la primera acción. Error: conserva lo escrito y señala el campo.
- El acento, con moderación; éxito, aviso y error usan sus colores semánticos.
- Controles de 44 px por defecto. Sin desplazamiento horizontal a 320 px, salvo dentro de una tabla.
- Movimiento solo si ayuda, y ninguno si la persona lo ha reducido.

### Accesibilidad

Teclado completo, foco visible, errores asociados a su campo, contraste AA, respeto a movimiento reducido, claro y oscuro según el sistema con selección manual. [test_browser.py](../tests/test_browser.py) recorre la instalación, la consola, las personas y la recuperación solo con teclado, pasa axe en ambos temas y comprueba 320 y 1280 px, en Chrome, Firefox y WebKit. [test_screens.py](../tests/test_screens.py) comprueba en cada pantalla el zoom al 400 %, el contraste forzado y el movimiento reducido. No se declara conformidad WCAG: las pruebas no la certifican.

### Capturas de referencia

[tests/screens](../tests/screens) guarda cada pantalla en ambos temas, en móvil (375 px) y escritorio (1280 px). La CI las compara y falla si algo cambia. Una pantalla enlazada que no esté en la lista también la rompe. Las hace siempre el Chromium de la imagen de Playwright, para que el sistema no influya; hace falta Docker:

```bash
KRONIAM_TEST_SCREENS=1 uv run pytest tests/test_screens.py       # comparar
KRONIAM_TEST_SCREENS=accept uv run pytest tests/test_screens.py  # aceptar lo nuevo y revisar el diff
```

**Fuera de alcance:** logotipos de organizaciones o aplicaciones, porque mostrarlos en el acceso facilita la suplantación; de una aplicación [propia](06-decisiones.md#adr-25) se muestra solo el nombre; guardar el tema en la cuenta, que se recuerda por navegador; rediseñar Django Admin, Swagger UI o ReDoc, que solo seguirán el tema y mostrarán el nombre.

## API

- OpenAPI 3.1 con `drf-spectacular`, versión en ruta: `/api/v1/`. Ofrece la cuenta propia, las personas con sus roles y la auditoría, y el directorio de miembros para aplicaciones ([ADR-23](06-decisiones.md#adr-23)).
- **Solo lectura.** Con la sola sesión, un cambio sensible se saltaría la confirmación de la contraseña. Los cambios se hacen en la consola, y añadirlos después no rompe v1.
- Usa la sesión de la consola, salvo el directorio, que solo acepta el token de un cliente API. Sin ellos responde 401 y sin permiso, 403, a diferencia de las páginas, que dan 404: el contrato es público y un programa necesita distinguirlos.
- Todo error lleva `code`, estable, y `detail`, para personas. Un parámetro desconocido se rechaza. Las listas se paginan por cursor.
- Swagger UI (`/api/docs/`) y ReDoc (`/api/redoc/`) con activos locales, tras iniciar sesión con rol. ReDoc inserta estilos: solo en su página, la política los admite con un valor de un solo uso.
- La suite valida el esquema, compara cada respuesta con él y falla si cambia sin actualizar [la copia versionada](api/openapi-v1.json): `uv run python tests/openapi.py`. Un endpoint sin acceso declarado también la rompe.
- **OAuth/OIDC se documenta aparte**: son protocolos estándar, no parte del CRUD, y Swagger no los explica bien.

## Documentación

Las guías están en el [índice](README.md) y la introspección, en el [contrato](guias/contrato.md#introspección). [test_guides.py](../tests/test_guides.py) ejecuta las órdenes de las guías de instalación, copia, recuperación y mantenimiento tal como están escritas; [test_examples.py](../tests/test_examples.py), los proyectos de [examples/](../examples) contra la imagen en Chrome; [test_production.py](../tests/test_production.py), el Compose con TLS; [test_local_kit.py](../tests/test_local_kit.py), los archivos de la [guía para agentes](guias/agente.md); y [test_docs.py](../tests/test_docs.py) comprueba cada enlace. Una guía cuya prueba falla no se publica.

`AGENTS.md` es la única fuente de reglas para quien cambia KronIAM. Para quien lo **usa**, [llms.txt](../llms.txt) es un índice sin reglas propias.
