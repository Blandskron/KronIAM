# 19. Evolución visual

Estado: `PROPUESTA`. Planifica cómo todas las interfaces pasan a verse como un solo producto, **KronIAM by BLANDSKRON**, sobre el [KronDesignSystem](https://github.com/Blandskron/KronDesignSystem) oficial (KDS). Las tareas y sus criterios están en el [roadmap](13-roadmap.md#e9-evolución-visual); la decisión, en [ADR-18](06-decisiones.md#adr-18).

## De dónde se parte

Contrastado el 2026-12-21 con el código, el repositorio de KDS y npm. KDS no ha cambiado desde que se incorporó: `HEAD` `980c122`, versión `0.1.0-alpha.1`. No hay nada que actualizar hoy.

| Lo pedido | Ya hecho | Falta | Tarea |
|---|---|---|---|
| Tokens | Hoja de KDS, marca `kroniam` y tipografías en [core/static/kds](../core/static/kds/origin.json), con su hash comprobado. La disposición propia solo usa sus variables | Un procedimiento para cambiar de versión: hoy se copia a mano | T9-02 |
| Componentes | Botón, campo, tarjeta, tabla, aviso, navegación y barra | Las plantillas repiten sus clases. No se usan los iconos, las insignias de estado, el diálogo ni la estructura con navegación lateral | T9-02, T9-05 |
| Claro y oscuro | Detección del sistema, elección manual y cookie de un año, también sin sesión ([theme.py](../core/theme.py)) | Son tres botones al pie. Django Admin tiene su propio selector, que no comparte la elección. Swagger UI y ReDoc no siguen el tema | T9-03 |
| Responsive y accesible | axe en ambos temas y 320 y 1280 px, solo con teclado, en Chrome | Firefox, WebKit, zoom al 400 %, contraste forzado y lector de pantalla | T9-06 |
| Consistencia | Una plantilla base para consola, cuenta, acceso, asistente, permiso y errores | Tres superficies fuera de ella: Django Admin, Swagger UI y ReDoc | T9-03 |
| Identidad | El nombre en texto y sin icono de pestaña | Logotipo, firma e icono | T9-01 |

## Identidad

- **Nombre:** `KronIAM`, protagonista. **Firma:** `by` y el logotipo de BLANDSKRON. No se inventa un logotipo de KronIAM.
- **Suposición:** firma completa en el acceso, el asistente y el pie; en la cabecera, solo el nombre. Consecuencia: en el permiso, quien destaca es la aplicación que lo pide, y KronIAM solo dice quién pregunta.
- **Color:** el acento sigue siendo el de KDS para `kroniam`, `#0891B2`, provisional allí. El logotipo es de un solo color y no se tiñe con él.

### Logotipo recibido

El propietario entregó dos archivos el 2026-12-21. **No se han añadido al repositorio**; entran con T9-01.

| Variante | Para | Formato | SHA-256 (inicio) |
|---|---|---|---|
| Oscura: círculo relleno con el símbolo calado y el nombre | Tema claro | WebP con transparencia, 2000 × 414 | `b109604e7cdcd893` |
| Blanca, pensada para fondo oscuro | Tema oscuro | WebP con transparencia, 2000 × 414 | `94b00457bec6ed51` |

- **Falta el original vectorial (SVG).** Sin él se pueden usar estos archivos reducidos, pero no un icono de pestaña nítido. No se redibuja ni se vectoriza por cuenta propia. Está en [P-04](06-decisiones.md#pendientes-del-propietario).
- KDS deja las marcas fuera de su licencia. KronIAM hará lo mismo: su licencia (P-01) no cubrirá el logotipo, y un aviso junto a los archivos lo dirá.
- Todo lo de marca queda en una carpeta y una plantilla, para que un derivado pueda sustituirlo sin tocar pantallas.

## Independencia

KronIAM adopta KDS sin depender de él para funcionar, construirse ni evolucionar.

1. **Copia local, versión exacta y hash.** Ni CDN, ni Node, ni npm en la imagen o en el servidor. Si KDS desapareciera, nada dejaría de funcionar.
2. **No se edita la copia.** Lo que falte se resuelve en la capa propia y, si es general, se propone a KDS. Publicar allí exige autorización.
3. **Una sola capa conoce las clases `k-*`.** Las pantallas usan piezas de KronIAM; cambiar de versión, o de sistema, afecta a esa capa.
4. **Solo presentación.** Ningún módulo de dominio, permiso, API ni protocolo cambia. Los datos que la interfaz muestra no se amplían por estética.
5. **La CSP no se relaja**, y todo formulario funciona sin JavaScript. Lo que KDS ofrece con guion es una mejora opcional.
6. **Las aplicaciones conectadas no tienen que usar KDS** ni mostrar la marca.

KDS incluye 12 *skills* para agentes. Sirven de guía de revisión al trabajar en E9; no se copian aquí. KronIAM no tiene *skills* propias: sus reglas son [AGENTS.md](../AGENTS.md).

## Pautas

Tomadas de las guías de KDS; se revisan en cada pantalla.

- Una acción principal por tarea. Título, contexto y acción, en ese orden.
- Cada estado lleva texto, o icono con texto; nunca solo color.
- Lista vacía: explica qué es y ofrece la primera acción. Error: conserva lo escrito y señala el campo.
- El acento, con moderación; éxito, aviso y error usan sus colores semánticos.
- Controles de 44 px por defecto. Sin desplazamiento horizontal a 320 px, salvo dentro de una tabla.
- Movimiento solo si ayuda, y ninguno si la persona lo ha reducido.

## Orden y coste

| Entrega | Cuándo | Por qué ahí |
|---|---|---|
| Base: identidad y piezas (bloque 22) | Tras `0.3.0`, antes de organizaciones | No retrasa a quien se integra, y las pantallas de E5 ya nacen con las piezas |
| Pantallas y tema (bloque 23) | Tras `0.4.0`, antes de E4 | La navegación ya conoce Aplicaciones y Organizaciones, y E4 añade muchas pantallas |
| Verificación (bloque 24) | Tras E4, antes de 1.0 | Comprobarlo antes obligaría a repetirlo |

- **Coste:** 28 puntos. `0.4.0` espera 8 más y `0.5.0`, otros 15. La 0.3 no se mueve.
- **Hasta el bloque 22** las pantallas nuevas, como Aplicaciones (T3-07, ya hecha), usan la base actual y se pasan después. Es poco trabajo: comparten plantilla.
- Si el logotipo vectorial o su permiso se retrasan, T9-02 puede avanzar sola.

## Fuera de alcance

- Marca, colores o logotipo por organización o por aplicación. Nadie lo ha pedido y mostrar logotipos ajenos en el acceso facilita la suplantación; se reabre con un caso real.
- Rehacer la interfaz como SPA ([ADR-11](06-decisiones.md#adr-11)).
- Guardar el tema en la cuenta. **Suposición:** basta con recordarlo en cada navegador; así vale también antes de entrar y no añade un dato personal. Consecuencia: se elige una vez por dispositivo.
- Rediseñar las pantallas de Django Admin, Swagger UI o ReDoc. Son herramientas de terceros: siguen el tema y muestran el nombre.
- Declarar conformidad WCAG. Las pruebas no la certifican, tampoco las de KDS.

## Riesgos

| Riesgo | Respuesta |
|---|---|
| KDS es alfa y puede cambiar sin compatibilidad | Versión exacta, capa propia y capturas que muestran la diferencia antes de aceptarla |
| Un cambio visual oculta una acción o un aviso de seguridad | Las pruebas de recorrido existentes no se relajan; permiso, confirmación y borrado se revisan una a una |
| Las capturas varían entre equipos | Se comparan solo en un entorno fijo de la CI |
| Crece la imagen | Se incluyen solo los archivos usados y se anota la diferencia |
