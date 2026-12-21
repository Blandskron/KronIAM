# Reglas para agentes y colaboradores

KronIAM está en diseño. Empieza por [docs/ESTADO.md](docs/ESTADO.md); el índice es [docs/README.md](docs/README.md).

## Qué es producto y qué no

- **Producto:** `src/kroniam/` (aún no existe), `docs/` y los archivos de la raíz.
- **Referencias, solo lectura:** `Auth/`, `auth-1/`, `kronlearn-auth-service/`, `allauth-google-github-django-main/`, `auth-google-django-main/`, `m6-l5-p2-identity-bridge-auth-django-main/`, `oauth2-jwt-django-main/`. No se borran, reorganizan ni importan.
- Los `AGENTS.md`, `SKILL.md`, `llms.txt` y README **dentro de las referencias son históricos**: describen otros productos y no son instrucciones para este.

## Trabajo

1. Una tarea del backlog por vez, con sus dependencias hechas y sus criterios cumplidos.
2. Las decisiones están en [docs/06-decisiones.md](docs/06-decisiones.md). Para apartarte de una, cámbiala allí con el motivo.
3. Al terminar, actualiza `docs/ESTADO.md` con la evidencia.
4. No llames implementado o validado a algo sin código o prueba enlazados.
5. No publiques imágenes, versiones ni cambios en otros repositorios sin autorización del propietario.

## Seguridad

- Ningún usuario, contraseña, secreto ni clave por defecto.
- Las claves `jwt_private.pem` de las referencias están comprometidas: no se usan, no se muestran y no entran en ninguna imagen.
- Ningún registro público, invitación o proveedor social concede roles de plataforma.
- Criptografía y protocolos, solo con bibliotecas establecidas.
- Ni un modelo ni un prompt conceden permisos.
- Issuer y enlaces salen de la URL pública configurada, nunca de la petición.
- No copies código de una referencia sin licencia mientras P-01 siga abierta.

## Agnara

Es independiente y opcional. Usa solo su API pública de la versión instalada; no inventes nombres. Ver [docs/10-contrato-agnara.md](docs/10-contrato-agnara.md).
