# 13. Roadmap

La única lista de tareas de KronIAM. Lo hecho está en [ESTADO](ESTADO.md#hecho); lo que se decidió no hacer, en el [ADR-30](06-decisiones.md#adr-30).

## Antes de la versión estable

Para publicar la 1.1.0. **Ninguna es código:** son pasos de publicación, y los dos primeros solo puede darlos el propietario.

| ID | Tarea | Quién | Hecha cuando |
|---|---|---|---|
| R-01 | Dar permiso de escritura al token de Docker Hub (`DOCKERHUB_TOKEN`). Con el actual, `latest` se queda atrás y la 1.1.0 no podría salir allí | Propietario | El flujo de publicación termina bien en los dos registros |
| R-02 | Activar las alertas de Dependabot en GitHub, hoy apagadas | Propietario | GitHub avisa de una dependencia vulnerable sin esperar a un cambio |
| R-03 | Pasar `develop` a `main` | Propietario | CI en verde en `main` y `latest` publicada |
| R-04 | Publicar la 1.1.0, su etiqueta y sus notas, y actualizar la versión en [deploy/local](../deploy/local) y en las guías | Con autorización del propietario | `docker pull blandskron/kroniam:1.1.0` funciona y su procedencia se verifica |

## Futuro lejano

Nada de esto impide integrar ni usar KronIAM.

| ID | Tarea | Cuándo | Hecha cuando |
|---|---|---|---|
| F-01 | Pasar a Django 6.2 LTS | **Antes de abril de 2028**, cuando acaba el soporte de la 5.2 | Suite completa en verde y actualización con datos probada |
| F-02 | Cambiar el correo de una cuenta | Cuando la primera persona real lo necesite. Hoy no se puede | Verifica el correo nuevo, avisa al anterior, conserva el `sub` y queda en la auditoría |
| F-03 | Rotar el secreto de un cliente sin corte | Cuando el corte moleste: KronFlow midió 8 segundos | Dos secretos valen a la vez durante un plazo, y uno comprometido se anula en el acto |

## Qué puede entrar

Una tarea nueva entra solo si es una de estas tres cosas:

1. Un fallo, sobre todo de seguridad.
2. Mantenimiento: una dependencia o una versión que deja de tener soporte.
3. Algo que una aplicación **ya integrada** necesita, no puede resolver por su lado y cabe en el [contrato](guias/contrato.md) sin romperlo.

Una idea, un estándar nuevo o «por si acaso» no entran. Al terminar una tarea se borra de aquí.
