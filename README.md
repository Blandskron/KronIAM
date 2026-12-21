# KronIAM
KronIAM es una plataforma open source de identidad y gestión de acceso, desarrollada en Django y autohospedable mediante contenedores. Centraliza usuarios, organizaciones, autenticación y acceso a aplicaciones mediante estándares abiertos, con consola administrativa, APIs documentadas y herramientas de integración.

> **Estado: en desarrollo.** Hay una imagen para probar en tu equipo, no para usuarios reales. Gestiona personas y roles; el inicio de sesión en otras aplicaciones está en construcción.

Con Docker en marcha:

```bash
docker run -d --name kroniam -p 8080:8000 -v kroniam-data:/data blandskron/kroniam:0.1.0.dev1
docker exec kroniam kroniam setup-code
```

Abre `http://localhost:8080` y escribe el código.

- [Instalar](docs/guias/instalar.md), [copiar y restaurar](docs/guias/copia.md) y [recuperar el acceso](docs/guias/recuperar.md)
- [Personas y roles](docs/guias/personas.md) y [auditoría, mantenimiento y API](docs/guias/auditoria.md)

- [Documentación y plan](docs/README.md)
- [Estado y siguiente tarea](docs/ESTADO.md)
- [Reglas para colaborar](AGENTS.md)
