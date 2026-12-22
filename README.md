# KronIAM
KronIAM es una plataforma open source de identidad y gestión de acceso, desarrollada en Django y autohospedable mediante contenedores. Centraliza usuarios, organizaciones, autenticación y acceso a aplicaciones mediante estándares abiertos, con consola administrativa, APIs documentadas y herramientas de integración.

> **Estado: en desarrollo.** Hay una imagen para probar en tu equipo, no para usuarios reales. Gestiona personas, organizaciones y roles, y sirve de inicio de sesión a otras aplicaciones con OpenID Connect.

Con Docker en marcha:

```bash
docker run -d --name kroniam -p 8080:8000 -v kroniam-data:/data blandskron/kroniam:0.6.0.dev1
docker exec kroniam kroniam setup-code
```

Abre `http://localhost:8080` y escribe el código.

- [Instalar](docs/guias/instalar.md), [copiar y restaurar](docs/guias/copia.md) y [recuperar el acceso](docs/guias/recuperar.md)
- [Personas y roles](docs/guias/personas.md) y [auditoría, mantenimiento y API](docs/guias/auditoria.md)
- [Producción con Compose y TLS](docs/guias/produccion.md) y [organizaciones y grupos](docs/guias/organizaciones.md)
- [Integrar una aplicación](docs/guias/integrar.md), con [ejemplos](examples/) en Django, FastAPI, un frontend y Node
- [Pasar de SQLite a PostgreSQL](docs/guias/postgresql.md)
- [Avisar de un fallo de seguridad](SECURITY.md)
- [Documentación y plan](docs/README.md)
- [Estado y siguiente tarea](docs/ESTADO.md)
- [Reglas para colaborar](AGENTS.md)

## Licencia

[Apache-2.0](LICENSE). KronIAM se ofrece tal cual, sin garantías: quien lo instala responde de su uso. Las formas de entrar con Google, GitHub u otros proveedores, y el correo, se activan en cada instalación con las credenciales que su operador obtiene del proveedor; KronIAM no trae ninguna. El nombre y el logotipo de BLANDSKRON quedan fuera de la licencia ([NOTICE](NOTICE)).
