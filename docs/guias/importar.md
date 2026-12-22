# Traer personas de otro sistema

Crea en KronIAM las personas, organizaciones, membresías y cuentas externas de otro sistema. No trae contraseñas: cada persona fija la suya con un enlace.

Haz antes una [copia](copia.md). La instancia debe tener ya su propietario.

## 1. Preparar el archivo

Un objeto JSON por línea, en UTF-8. El orden no importa.

```json
{"type": "organization", "id": "o1", "slug": "acme", "name": "Acme"}
{"type": "person", "id": "u1", "email": "eva@acme.org", "name": "Eva", "organizations": ["o1"], "identities": [{"issuer": "https://accounts.google.com", "sub": "1001"}]}
{"type": "person", "id": "u2", "email": "luis@acme.org", "status": "suspended"}
```

| Registro | Campo | Qué es |
|---|---|---|
| Los dos | `id` | Su identificador en el otro sistema. No debe cambiar |
| `organization` | `slug`, `name` | Nombre corto, en minúsculas, números y guiones; y nombre visible |
| `person` | `email` | Obligatorio |
| | `name` | Opcional |
| | `status` | `invited`, si no se dice, o `suspended` |
| | `organizations` | Los `id` de sus organizaciones, que también van en el archivo. Sin ninguna, entra en la inicial |
| | `identities` | Cuentas externas con las que podrá entrar: emisor y `sub` |

Emisores admitidos: `https://accounts.google.com`, `https://github.com` (el `sub` es el número de la cuenta), `https://login.microsoftonline.com/<directorio>/v2.0` y el de cualquier proveedor OpenID Connect. Google y GitHub dan el mismo identificador a todas las aplicaciones; **Microsoft da uno distinto a cada una**, así que solo sirve si usas aquí la misma aplicación registrada.

Cualquier otro campo se rechaza, sobre todo contraseñas, secretos y roles. También `"status": "active"`: quien estaba activo en el otro sistema se importa como `invited`, sin poner `status`, y se activa con su enlace. Los roles se conceden después, en la consola.

## 2. Ensayar

```bash
docker exec -i kroniam kroniam import-users - --source viejo --dry-run < personas.jsonl
```

`-` lee la entrada; también admite la ruta de un archivo. `--source` nombra el sistema de origen: usa siempre el mismo. El ensayo no escribe nada y enseña todos los conflictos a la vez.

## 3. Importar

Repite la orden sin `--dry-run` y guarda la salida: una línea por registro, con su resultado y el identificador que tiene en KronIAM, que es el `sub` que recibirán las aplicaciones o, en una organización, su `organization`. Guarda esa correspondencia: es la que enlaza tus datos con KronIAM.

```bash
docker exec -i kroniam kroniam import-users - --source viejo < personas.jsonl > resultado.jsonl
```

Si hay un solo conflicto, no se importa nada:

| Conflicto | Qué hacer |
|---|---|
| Ya existe una cuenta con ese correo | KronIAM no las une: podría ser otra persona. Quítala del archivo o cambia el correo de una de las dos |
| Ya existe una organización con ese `slug` | Usa otro |
| La cuenta externa ya es de otra persona | Revisa cuál es la correcta |

## 4. Activar

Nadie importado puede entrar todavía, tampoco con su cuenta externa. En **Personas**, crea el [enlace](personas.md) de cada una. Los correos entran sin verificar.

## Repetir

La misma orden no duplica: añade registros, membresías y cuentas externas nuevas. No cambia el nombre, el correo ni el estado de quien ya vino, y avisa si el correo es otro.

Con `--suspend-missing` se suspende además a quien vino de ese origen y ya no está en el archivo, y se cierran sus sesiones. Nunca toca a los demás, ni deja la instancia sin propietario que pueda entrar. Ensáyalo antes.
