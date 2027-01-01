# Organizaciones, grupos y administración delegada

Una instancia de KronIAM puede servir a varias organizaciones, como un servicio para varios clientes. Cada una tiene sus miembros, sus grupos y sus aplicaciones, y quien la administra no ve las demás ([ADR-21](../06-decisiones.md#adr-21)).

## Crear una organización

Solo el propietario de la plataforma. En la consola, **Organizaciones → Crear organización**, con un nombre y un identificador que no cambia. Nace vacía: no se mueve a nadie de otra.

Después, en su página:

1. **Añadir miembro** con su correo. Si no tenía cuenta, verás un enlace de un uso para que fije su contraseña: envíalo por un canal de confianza. Si ya la tenía, solo entra en la organización.
2. En **Roles en la organización**, concédele **Propietario de la organización** o **Administrador de la organización**.

| Rol | Puede |
|---|---|
| Propietario de la organización | Todo lo de su organización, también conceder roles |
| Administrador de la organización | Miembros, grupos y aplicaciones de su organización. No concede roles que no tiene, tampoco metiendo a alguien en un grupo que los da, ni suspende o saca a quien los tiene |

Ninguno alcanza la plataforma, otra organización ni la auditoría de la instancia. El selector de la cabecera muestra solo las organizaciones que cada persona administra.

## Invitar

**Añadir miembro** mete a la persona en el acto. Con una invitación decide ella. Un propietario la activa en **Capacidades → Invitaciones**; después, quien administra una organización ve **Invitaciones pendientes** en su página:

1. **Invitar**, con su correo. Si el [correo](acceso.md#correo) está activo, le llega un enlace. Si no, lo verás una sola vez para entregárselo por un canal de confianza.
2. Si ya tiene cuenta, entra con ella y acepta. Si no, la crea al aceptar, siempre con ese correo.
3. Entra sin ningún rol: concédeselo después.

El enlace sirve una vez y caduca a los 7 días. Reenviado a otra persona con cuenta, no le sirve. Pero **si el invitado aún no tiene cuenta, quien abra el enlace puede crearla**: no lo publiques. Invitar otra vez al mismo correo invalida el anterior, y **Anular** lo retira. KronIAM no te dice si ese correo ya tenía cuenta.

Hay un máximo de 50 invitaciones por hora y organización, y de 5 mensajes por hora a una misma dirección. Desactivar la capacidad invalida las pendientes.

## Grupos

Un grupo reúne miembros de una organización y les da roles: los de la organización, desde la página del grupo, y los de una aplicación, desde la página de la aplicación (**Grupos con roles**). Quien sale del grupo pierde esos roles **en la siguiente petición**: la API ya no los recibe al validar su token.

Un grupo nunca da roles de plataforma.

## Exigir más para entrar

En **Políticas de acceso**, el propietario de una organización puede pedir más que la instancia, nunca menos:

| Política | Efecto |
|---|---|
| Exigir segundo factor | Quien entró sin él lo configura, o entra otra vez con él, antes de seguir |
| Volver a pedir la contraseña | Pasadas 8 horas, 1 día o 7 días desde que se escribió. Quien no tiene contraseña entra otra vez con su proveedor |

Se aplican al administrar esa organización y al entrar por ella en una aplicación. El resto de la cuenta y las demás organizaciones siguen igual. **Alcanzan en el acto a lo que ya estaba abierto**: los tokens de un acceso que no las cumple pasan a inactivos y no se renuevan, y la aplicación tiene que volver a enviar a la persona a iniciar sesión. Si las activas sin segundo factor propio, a ti también te lo pedirá.

## Suspender

| Qué | Efecto inmediato | Se deshace con |
|---|---|---|
| Un miembro | Pierde los roles, los grupos y las aplicaciones de esa organización | Reactivar |
| Sacar a un miembro | Además, se borran sus roles y grupos en ella. Su cuenta sigue | Añadirlo o invitarlo de nuevo |
| La organización | Nadie recibe nada de ella: ni roles ni aplicaciones. Los tokens que dependían de ella pasan a inactivos | Reactivar |

La organización por defecto no se suspende. **El último propietario de una organización está protegido**: no se le puede retirar el rol, sacar ni suspender hasta que haya otro, directo o por un grupo.

## Aplicaciones en varias organizaciones

Una aplicación pertenece a una organización y puede habilitarse para otras ([ADR-19](../06-decisiones.md#adr-19)): en su página, **Otras organizaciones → Dejar que la use**. Hace falta gestionar las aplicaciones de las dos. Los roles de aplicación se conceden por organización: una persona puede ser editora en una y lectora en otra. En la consola, la página **Aplicaciones** muestra las de la organización del selector.

Quien puede usar la aplicación por varias organizaciones elige una al entrar, en la página de permiso; la próxima vez se usa la misma sin preguntar. La aplicación la recibe en `organization`, en el ID Token, en `userinfo` y en la introspección, con los roles de esa organización. Si la persona sale de ella, o se suspende, sus tokens de esa organización dejan de valer en el acto.

### Permisos de una aplicación

Desde la 1.2.0, una aplicación puede definir qué se puede hacer en ella y repartirlo en sus roles. En su página:

1. **Permisos → Crear permiso**, con un código como `facturas:leer`.
2. Abre un rol y añádele los permisos que da. Un cambio alcanza a todos los que ya lo tienen.
3. Concede el rol a una persona o a un grupo.

La aplicación los recibe en `permissions` ([contrato](contrato.md#introspección)) y decide con ellos; en KronIAM no permiten nada. También se definen en el [manifiesto](referencia.md#manifiesto-de-una-aplicación) y desde [tu propio front](front.md).

### Directorio de miembros para una aplicación

Una aplicación con un cliente **API** puede leer los miembros de una organización que la usa, si esa organización se lo da. En la página de la organización, **Aplicaciones que usa**, **Dar directorio**; lo puede hacer quien gestiona sus aplicaciones y ve sus miembros, y pide la contraseña.

```bash
# El servicio pide su token, sin alcances, con su client_id y su secreto.
curl -u "$CLIENT_ID:$CLIENT_SECRET" -d grant_type=client_credentials https://id.example.org/oauth/token
curl -H "Authorization: Bearer $TOKEN" https://id.example.org/api/v1/organizations/<id>/members/
```

Devuelve `sub`, nombre, correo y estado (`active`, `invited` o `suspended`) de cada miembro, por orden de alta y paginado. El token vale 10 minutos y solo para la API de KronIAM; no sirve en `userinfo`. Desde otro contenedor, también por la [dirección interna](integrar.md#en-un-contenedor).
