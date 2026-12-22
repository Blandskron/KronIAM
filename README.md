# KronIAM by BLANDSKRON

[Página del proyecto](https://blandskron.github.io/KronIAM/) · [Registro de cambios](CHANGELOG.md) · [Imagen en Docker Hub](https://hub.docker.com/r/blandskron/kroniam)

KronIAM es una plataforma open source de identidad y gestión de acceso, desarrollada en Django y autohospedable mediante contenedores. Centraliza usuarios, organizaciones, autenticación y acceso a aplicaciones mediante estándares abiertos, con consola administrativa, APIs documentadas y herramientas de integración.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/organizacion-oscuro.webp">
  <img src="docs/images/organizacion.webp" alt="Consola de KronIAM con una organización: miembros, invitaciones, roles y grupos">
</picture>

> **Versión estable: 1.0.0.** Ninguna persona ajena al proyecto ha revisado su seguridad, ni se ha probado con un lector de pantalla. Lee los [límites](SECURITY.md) antes de usarla con personas reales.

## Probarlo

Con Docker en marcha:

```bash
docker run -d --name kroniam -p 8080:8000 -v kroniam-data:/data blandskron/kroniam:1.0.0
docker exec kroniam kroniam setup-code
```

Abre `http://localhost:8080` y escribe el código. Para usarlo con personas reales, sigue la guía de [producción](docs/guias/produccion.md).

## Pantallas

Con personas inventadas. [Todas, en claro y en oscuro](https://blandskron.github.io/KronIAM/#pantallas).

| Acceso | Permiso a una aplicación |
|---|---|
| ![Página de acceso con correo, contraseña y passkey](docs/images/acceso.webp) | ![Página que pide permiso para que una aplicación vea unos datos](docs/images/permiso.webp) |
| **Personas** | **Aplicación registrada** |
| ![Lista de personas con búsqueda y estado](docs/images/personas.webp) | ![Datos para conectar una aplicación, sus clientes y sus roles](docs/images/aplicacion.webp) |
| **Capacidades opcionales** | **Cuenta personal** |
| ![Lista de capacidades que se añaden, se prueban y se activan](docs/images/capacidades.webp) | ![Cuenta con sus datos, contraseña y segundo factor](docs/images/cuenta.webp) |

## Guías

- [Instalar](docs/guias/instalar.md), [copiar y restaurar](docs/guias/copia.md) y [recuperar el acceso](docs/guias/recuperar.md)
- [Personas y roles](docs/guias/personas.md) y [auditoría, mantenimiento y API](docs/guias/auditoria.md)
- [Producción con Compose y TLS](docs/guias/produccion.md) y [organizaciones y grupos](docs/guias/organizaciones.md)
- [Contrato para aplicaciones](docs/guias/contrato.md): qué recibes, cuánto dura y qué no cambiará
- [Integrar una aplicación](docs/guias/integrar.md), con [ejemplos](examples/) en Django, FastAPI, un frontend y Node
- [Pasar de SQLite a PostgreSQL](docs/guias/postgresql.md)
- [Avisar de un fallo de seguridad](SECURITY.md)
- [Documentación y plan](docs/README.md)
- [Estado y siguiente tarea](docs/ESTADO.md)
- [Reglas para colaborar](AGENTS.md)

## Licencia

[Apache-2.0](LICENSE). KronIAM se ofrece tal cual, sin garantías: quien lo instala responde de su uso. Las formas de entrar con Google, GitHub u otros proveedores, y el correo, se activan en cada instalación con las credenciales que su operador obtiene del proveedor; KronIAM no trae ninguna. El nombre y el logotipo de BLANDSKRON quedan fuera de la licencia ([NOTICE](NOTICE)).
