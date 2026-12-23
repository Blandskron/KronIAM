# Cómo se cambia KronIAM

Sigue el estándar Git Flow de Blandskron, BLK-ENG-001 v1.0, con una excepción: la rama `develop` ([ADR-26](docs/06-decisiones.md#adr-26)). Las pruebas y las reglas del código están en [AGENTS.md](AGENTS.md).

**Un fallo de seguridad no va en una incidencia ni en un pull request:** usa el [formulario privado](SECURITY.md).

## El camino de un cambio

```mermaid
flowchart LR
  T["rama de tarea"] -->|"PR, squash"| D[develop]
  D -->|"PR, merge"| M[main]
  M --> L["imagen latest"]
  H["hotfix/…"] -->|"PR urgente"| M
  M -->|"PR, merge"| D
```

| Rama | Qué es | Qué recibe |
|---|---|---|
| `main` | Lo entregable. Rama por defecto; cada cambio publica `latest` | Un PR desde `develop`, o desde `hotfix/` si es urgente |
| `develop` | Donde se integra el trabajo | Un PR desde una rama de tarea, o desde `main` para traer un `hotfix/` |
| De tarea | Un cambio pequeño. Se borra sola al fusionarse | Tus commits |

Nadie sube directamente a `main` ni a `develop`, tampoco el propietario ni un agente.

## Paso a paso

```bash
git switch develop
git pull --ff-only origin develop
git switch -c feature/t6-01-cuentas-servicio
# cambios, con sus pruebas y su línea en CHANGELOG.md si se nota
git push -u origin feature/t6-01-cuentas-servicio
gh pr create --base develop
```

- **Nombre de la rama:** `tipo/id-descripcion`, en minúsculas ASCII y con guiones. El `id` es el de la tarea del [roadmap](docs/13-roadmap.md) o el de la incidencia. Tipos: `feature`, `fix`, `hotfix`, `docs`, `refactor`, `test`, `chore`, `ci`, `perf`, `security` y `spike`.
- **Título del PR y commits:** [Conventional Commits](https://www.conventionalcommits.org/es/v1.0.0/), como `fix(oidc): rechazar un code repetido`. Tipos: `feat`, `fix`, `docs`, `refactor`, `test`, `chore`, `build`, `ci`, `perf`, `style`, `revert` y `security`. Lo incompatible lleva `!`.
- **Tamaño:** que se integre en el día. A los 2 días, divídelo; más de 5 laborables se justifica en el PR.
- **Desde un fork:** igual, contra `develop`. El nombre de tu rama es libre.

## Pasar a `main` y publicar una versión

1. PR de `develop` a `main`, con la CI en verde, y **Merge**, no *squash*: así las dos ramas no divergen.
2. `latest` se publica sola. Una versión estable la autoriza el propietario: número y notas en `develop`, el paso a `main`, el flujo [Publicar la imagen](docs/09-imagen-y-operacion.md#publicar) y una etiqueta anotada `vX.Y.Z` en ese commit.

**Urgente:** la rama `hotfix/` sale de `main` y vuelve a ella por PR. Después, un PR de `main` a `develop` lleva allí la corrección. Si `main` tiene algo que no puede publicarse, sal de la etiqueta de la versión afectada y pide al propietario una rama `release/x.y`.

**Deshacer:** `git revert` en una rama nueva y su PR. Nunca `reset` ni `push --force` en `main` o `develop`.

## Qué lo hace cumplir

| Control | `main` | `develop` |
|---|---|---|
| Solo por PR, sin borrar ni reescribir la rama | Sí | Sí |
| CI completa y [origen, nombre y título](deploy/check_pr.py) del PR correctos | Sí | Sí |
| Conversaciones resueltas | Sí | Sí |
| Rama al día con el destino antes de fusionar | No: la CI prueba el resultado de la fusión | Sí |
| Formas de fusionar | Merge | Squash; Merge solo para traer `main` |
| Aprobaciones | 0 | 0 |

Las etiquetas `v*` no se mueven ni se borran.

**Perfil A, individual:** hay un solo mantenedor, así que nadie independiente puede aprobar y no se finge esa revisión. KronIAM gestiona identidades: el propietario acepta ese riesgo, escrito en [SECURITY.md](SECURITY.md). Con un segundo mantenedor pasa al perfil B, con una aprobación obligatoria y `CODEOWNERS`.

**Agentes:** trabajan en su rama y abren el PR. No cambian estas protecciones, no aprueban y no publican una versión estable sin autorización.
