# 13. Roadmap

La única lista de tareas de KronIAM. Lo hecho está en [ESTADO](ESTADO.md#hecho); el porqué, en las [decisiones](06-decisiones.md), que también dicen [qué queda fuera](06-decisiones.md#adr-30).

**A dónde va:** un IAM que cualquiera descarga y usa con personas y con agentes, con sus páginas o con las propias. Lo primero ya funciona ([ADR-31](06-decisiones.md#adr-31)). Falta que los agentes lo administren con permiso y bajo control, y que Agnara se incorpore por etapas ([ADR-13](06-decisiones.md#adr-13)).

El orden es el de las tablas. Cada tarea dice qué la desbloquea: si no se cumple, no se empieza.

## Ahora

| ID | Tarea | Quién | Hecha cuando |
|---|---|---|---|
| R-03 | Publicar una versión estable con las correcciones de seguridad de [«Sin publicar»](../CHANGELOG.md#sin-publicar). La 1.1.0 no las tiene | Propietario | Está en los dos registros, las guías dejan de decir «hasta que se publique» y [deploy/local](../deploy/local) la usa |
| R-01 | Confirmar que GitHub vuelve a subir `latest` a Docker Hub. El guion ya está corregido, pero solo se comprueba al publicar desde `main` | Mantenimiento | El flujo de publicación termina bien en los dos registros |
| R-02 | Activar en GitHub las alertas de Dependabot, sus actualizaciones de seguridad y el análisis de código, hoy apagados | Propietario | GitHub avisa de una dependencia o de un patrón vulnerable sin esperar a un cambio |
| R-04 | Repetir la [suite de conformidad](ESTADO.md#conformidad-openid-connect) con esa versión. El resultado que hay es de una anterior a la 1.0. Lo pide KronFlow | Mantenimiento | El informe dice la versión publicada |

## Agentes

Hoy un agente tiene identidad, roles, permisos y caducidad en la API de **tu aplicación** ([servicios y agentes](guias/servicios.md)), y puede leer qué hace cada operación de KronIAM antes de llamarla. Lo que falta:

| ID | Tarea | Qué la desbloquea | Hecha cuando |
|---|---|---|---|
| A-01 | Que un servicio o un agente administre KronIAM por la API, con los permisos que le dé cada organización. Hoy eso exige la sesión de una persona | Nada: es la siguiente | Con su token crea un grupo solo en la organización que se lo permitió; sin permiso, 403; la auditoría dice que fue él y quién responde de él; la batería de [cruce entre organizaciones](../tests/test_crossing.py) lo recorre |
| A-02 | Aprobación de una persona para lo que declara `confirmation: required`: el agente lo pide, alguien lo ve y decide, y se ejecuta esa operación y no otra | A-01 | Sin aprobar no cambia nada; aprobado vale una vez, para esos datos y con plazo |
| A-03 | Actuar en nombre de una persona: cambiar su token por otro para otra API, que diga quién actúa y por quién ([RFC 8693](https://www.rfc-editor.org/rfc/rfc8693)). Lo espera KronMCP | Que lo traiga una biblioteca, o una decisión escrita. Hoy no está en DOT ni en oauthlib | El token nuevo nunca permite más que los dos juntos, y retirar el permiso lo corta |
| A-04 | Entrar sin secreto compartido (`private_key_jwt`) y, después, tokens que no sirvan a quien los copie (DPoP) | DOT ya tiene lo primero, sin publicar | Un cliente entra con su clave, y se puede exigir en una aplicación |
| A-05 | Clientes MCP que se presentan con una dirección en vez de registrarse (CIMD), la forma que recomienda MCP | Que el [borrador](https://datatracker.ietf.org/doc/draft-ietf-oauth-client-id-metadata-document/) se apruebe | Un cliente MCP real entra sin registro previo, solo si el propietario lo permite |

## Agnara

| ID | Etapa | Qué la desbloquea | Hecha cuando |
|---|---|---|---|
| G-01 | Servidor MCP de KronIAM hecho con Agnara, en un proceso aparte: ofrece las operaciones de la API, sin permisos propios | A-01 y, en Agnara, comprobar tokens OAuth y servir MCP por HTTP (MCP-01 y MCP-02, previstas entre junio y septiembre de 2027) | Un agente real crea un grupo por MCP, y lo que pide aprobación espera por A-02 |
| G-02 | Las operaciones se declaran como capacidades de Agnara, y de ellas salen la API, la consola y MCP | G-01 en uso; en Agnara, llamadas HTTP identificadas y registro de quién hizo qué (HTTP-02, junio de 2027; AUDIT-01, junio de 2028) | [operations.py](../api/operations.py) sale de las capacidades, con el mismo esquema publicado y la misma suite |
| G-03 | Agnara compone la aplicación y Django sigue con los datos, las migraciones y su administración | G-02, y separación de organizaciones en Agnara (TENANT-01, 2029) | Quitar Agnara no impide entrar, renovar ni auditar |

## Operación

| ID | Tarea | Para quién | Hecha cuando |
|---|---|---|---|
| O-03 | Avisar a las aplicaciones de un cierre de sesión, una suspensión o una baja ([Back-Channel Logout](https://openid.net/specs/openid-connect-backchannel-1_0.html)). Hoy lo notan al preguntar por el token | KronFlow | Una aplicación cierra su sesión sin preguntar, y un aviso perdido se repite |
| O-05 | Revisión de seguridad por alguien ajeno al proyecto | Propietario | Hay informe, y [SECURITY.md](../SECURITY.md) deja de decir que no la ha habido |
| O-06 | Métricas y más de una réplica | Quien mida que una instancia no le basta | Una prueba de carga dice el límite de una y el de dos |

## Mantenimiento

| ID | Tarea | Cuándo | Hecha cuando |
|---|---|---|---|
| F-01 | Pasar a Django 6.2 LTS. El código ya funciona con la 6.1 | Desde abril de 2027, cuando sale, y **antes de abril de 2028**, cuando acaba el soporte de la 5.2 | Suite completa en verde y actualización con datos probada |
| F-02 | Pasar a DOT 4.0, que cambia los ajustes de seguridad por defecto | Al publicarse | Se repite la prueba de [ADR-03](06-decisiones.md#adr-03) |

## Qué puede entrar

Una tarea nueva entra solo si es una de estas cuatro cosas:

1. Un fallo, sobre todo de seguridad. Uno sin corregir no se describe aquí: va por el [canal privado](../SECURITY.md).
2. Mantenimiento: una dependencia o una versión que deja de tener soporte.
3. Algo que una aplicación **ya integrada** necesita, no puede resolver por su lado y cabe en el [contrato](guias/contrato.md) sin romperlo.
4. Un paso hacia «a dónde va», con lo que lo desbloquea y cómo se sabrá que está hecho.

Un estándar nuevo o un «por si acaso» no entran. Al terminar una tarea se borra de aquí.
