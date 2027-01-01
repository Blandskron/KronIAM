# Servicios y agentes

Para que un programa o un agente de IA llame a tu API **con su propia identidad**, sin el token de una persona ni una clave fija. Desde la 1.1.0.

| | Cuenta de servicio | Agente |
|---|---|---|
| Qué es | Un programa con comportamiento fijo: una tarea, un conector | Un sistema que decide qué herramienta usar |
| Caducidad | Opcional | Obligatoria, 365 días como mucho. Se renueva |
| Responsable | No lleva | Un miembro activo de la organización. Si deja de estarlo, el agente se desactiva |
| `subject_type` | `service` | `agent` |

Ninguno tiene cuenta, sesión, consola ni permisos en KronIAM.

## 1. Regístralo en la aplicación a la que llama

La identidad se crea en la aplicación **dueña de la API**, no en la que llama: quien responde de la API decide quién entra. Esa aplicación necesita su identificador de recurso.

En la consola: **Aplicaciones → la de la API → Añadir cliente → Cuenta de servicio** o **Agente**. El secreto se ve una vez. Después, en su página, dale los roles que necesite; sin ninguno, tu API debería denegarle todo.

Con un manifiesto:

```toml
code = "tareas"
name = "Tareas"
resource = "https://api.tareas.example.org"

[[permissions]]
code = "tareas:leer"
name = "Leer tareas"

[[roles]]
code = "lector"
name = "Lector"
permissions = ["tareas:leer"]

[[clients]]
name = "informes"
kind = "service"
roles = ["lector"]
secret_file = "informes.secret"

[[clients]]
name = "asistente"
kind = "agent"
expires = 2027-06-30
responsible = "ana@example.org"
roles = ["lector"]
secret_file = "asistente.secret"
```

Un servicio que llama a dos APIs tiene dos identidades. Así, lo que se filtre de una no abre la otra.

## 2. Pide un token

```bash
curl -u "$CLIENT_ID:$CLIENT_SECRET" https://id.example.org/oauth/token \
  -d grant_type=client_credentials \
  -d resource=https://api.tareas.example.org
```

`resource` es obligatorio: sin él, o con el de otra aplicación, responde `invalid_target`. No se pide `scope`. El token dura 10 minutos y no hay renovación: se pide otro.

## 3. Compruébalo en la API

Con la misma [introspección](contrato.md#introspección) que el de una persona:

```json
{
  "active": true,
  "sub": "el client_id del servicio",
  "subject_type": "service",
  "aud": ["https://api.tareas.example.org"],
  "organization": "…",
  "roles": ["lector"],
  "permissions": ["tareas:leer"]
}
```

- **Mira `subject_type`** antes de tratar `sub` como una persona: no crees una cuenta para un servicio.
- Decide con `permissions`, o con `roles` si tu aplicación no define permisos. Desde la 1.2.0.
- `organization` es siempre la dueña de la aplicación. No le des datos de otra.
- Otra API recibe `active: false`.

## Cortarle el paso

Todo es inmediato y borra lo que ya tuviera emitido; una API que guarde respuestas lo nota al caducar su copia, 60 segundos como mucho.

| Qué | Cómo |
|---|---|
| Cambiar el secreto porque se ha filtrado | **Crear otro secreto → Crear otro y anular el actual**, o `--renew-secret`. El anterior deja de valer en el acto. Para cambiarlo sin parar nada, [así](integrar.md#cambiar-el-secreto-sin-parar) |
| Desactivarlo | **Desactivar**. Al activarlo de nuevo, los tokens de antes no vuelven |
| Renovar o reasignar | **Vigencia**. Después, si estaba desactivado, **Activar** |

Un agente también se desactiva solo si se suspende o da de baja a su responsable, o si sale de la organización. No vuelve aunque la persona vuelva: alguien tiene que activarlo.

## Un servidor MCP

Regístralo como una aplicación cuyo identificador de recurso es la URL del servidor, y marca **Exigir resource** en su página, o `requires_resource = true` en el manifiesto. Desde entonces nadie obtiene un token suyo sin decir que es para él, tampoco una persona ni con una renovación anterior.

El servidor MCP publica sus propios metadatos ([RFC 9728](https://www.rfc-editor.org/rfc/rfc9728)) con tu issuer en `authorization_servers`. Los de la API de KronIAM están en `<issuer>/.well-known/oauth-protected-resource/api/v1/`.

KronIAM no admite el registro dinámico de clientes: registra cada cliente MCP en la consola, por la API o en el manifiesto. Es lo que la [especificación MCP](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization/client-registration) prefiere si el cliente y el servidor ya se conocen.

## Qué no hace

Lo que está previsto, y en qué orden, en el [roadmap](../13-roadmap.md#agentes).

- Administrar KronIAM: crear un grupo o dar un rol pide hoy la sesión de una persona. La API ya dice de cada operación qué hace, qué riesgo tiene y si se puede repetir, en `x-kroniam` ([esquema](../api/openapi-v1.json)).
- Actuar en nombre de una persona, ni canjear su token.
- Autenticarse sin secreto compartido, ni ligar el token a quien lo usa.
- Implementar MCP o A2A: registrar un agente le da una identidad, nada más.
- Trabajar en una organización que no sea la dueña de la aplicación.
