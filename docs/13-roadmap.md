# 13. Roadmap

La única lista de tareas de KronIAM. Lo hecho está en [ESTADO](ESTADO.md#hecho); lo que se decidió no hacer, en el [ADR-30](06-decisiones.md#adr-30).

## Ahora

La 1.1.0 está publicada. Solo quedan una comprobación y un ajuste, en Docker Hub y GitHub.

| ID | Tarea | Quién | Hecha cuando |
|---|---|---|---|
| R-01 | Confirmar que GitHub vuelve a subir `latest` a Docker Hub. Fallaba con `insufficient_scope` porque Docker buscaba las capas en `library/kroniam`, no por el token; el guion ya quita esa marca, pero solo se comprueba al publicar desde `main` | Mantenimiento | El flujo de publicación termina bien en los dos registros |
| R-02 | Activar las alertas de Dependabot en GitHub, hoy apagadas | Propietario | GitHub avisa de una dependencia vulnerable sin esperar a un cambio |

## Futuro lejano

Nada de esto impide integrar ni usar KronIAM.

| ID | Tarea | Cuándo | Hecha cuando |
|---|---|---|---|
| F-01 | Pasar a Django 6.2 LTS. El código ya funciona con la 6.1 | Desde abril de 2027, cuando sale, y **antes de abril de 2028**, cuando acaba el soporte de la 5.2 | Suite completa en verde y actualización con datos probada |

## Qué puede entrar

Una tarea nueva entra solo si es una de estas tres cosas:

1. Un fallo, sobre todo de seguridad.
2. Mantenimiento: una dependencia o una versión que deja de tener soporte.
3. Algo que una aplicación **ya integrada** necesita, no puede resolver por su lado y cabe en el [contrato](guias/contrato.md) sin romperlo.

Una idea, un estándar nuevo o «por si acaso» no entran. Al terminar una tarea se borra de aquí.
