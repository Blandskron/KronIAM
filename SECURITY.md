# Seguridad

## Avisar de un fallo

**No abras una incidencia pública.** Usa el formulario privado de GitHub: [avisar de una vulnerabilidad](https://github.com/Blandskron/KronIAM/security/advisories/new).

Cuenta qué versión usas, cómo reproducirlo y qué permitiría hacer. No incluyas datos de personas reales, claves ni contraseñas.

KronIAM lo mantiene una sola persona: no hay un plazo de respuesta garantizado. Se publicará un aviso cuando haya corrección, y se citará a quien lo encontró si lo desea.

## Versiones con soporte

| Versión | Correcciones de seguridad |
|---|---|
| La última estable | Sí |
| Las anteriores | No: hay que actualizar |
| `latest` | Lleva lo último de `main`. Es para probar e integrar, no para producción |

## Pruebas con personas

**No se han hecho.** Nadie ajeno al desarrollo ha medido la instalación, ni se ha recorrido la interfaz con un lector de pantalla. La accesibilidad se comprueba solo con herramientas automáticas y con el teclado: no se declara conformidad con WCAG.

## Revisión externa

**Ninguna persona ajena al proyecto ha revisado su seguridad.** Lo que hay son pruebas propias y la suite de conformidad de OpenID Connect, con [sus resultados y sus fallos](docs/15-pruebas-y-compatibilidad.md#conformidad-openid-connect). Las amenazas consideradas y los límites conocidos están en [seguridad](docs/08-seguridad.md).
