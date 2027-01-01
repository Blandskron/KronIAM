# Personas y roles

Se gestionan en **Consola → Personas**. Hace falta el rol de propietario; el auditor puede mirar, pero no cambiar nada. Todo cambio queda en la auditoría.

## Dar de alta

1. **Añadir persona**, con su correo.
2. Copia el enlace que aparece: no se vuelve a mostrar. Sirve una vez y caduca en 48 horas.
3. Envíaselo por un canal de confianza. Quien lo abra podrá fijar la contraseña de esa cuenta.

Nadie puede registrarse por su cuenta si no activas el [registro abierto](acceso.md#qué-puedes-activar-después), y una cuenta nueva no tiene ningún rol. Si el enlace caduca o alguien olvida su contraseña, usa **Crear enlace de contraseña** en su ficha.

## Conceder un rol

| Rol | Permite |
|---|---|
| Propietario | Todo en esta instancia, incluido nombrar a otros propietarios |
| Auditor | Ver la consola, sin cambiar nada |
| Propietario o administrador de la organización | Administrar la organización por defecto. En las demás se concede desde su página ([organizaciones](organizaciones.md)) |

Nadie puede conceder ni retirar un rol con permisos que no tiene. El último propietario activo no se puede quedar sin su rol: nombra antes a otro.

Un propietario nuevo ve toda la consola, pero no Django Admin, que queda para quien instaló la instancia o la recuperó desde el servidor.

## Sesiones y contraseña

Cada persona cambia su nombre y su contraseña en **Tu cuenta** (`/account/`), donde también ve y cierra sus sesiones. Otra contraseña cierra las demás sesiones, obliga a entrar de nuevo en las aplicaciones y, si el [correo](acceso.md#correo) está activo, le avisa. Desde su ficha, un propietario puede cerrarlas todas.

La consola vuelve a pedirte la contraseña tras 30 minutos sin usarla, y antes de repartir roles, crear enlaces o dar de baja si hace más de 10 minutos que la escribiste.

## Cambiar el correo

En **Tu cuenta → Cambiar correo**, si el [correo](acceso.md#correo) está activo. Desde la 1.1.0.

1. Escribe el correo nuevo. Si hace más de 10 minutos que entraste, te pide la contraseña.
2. Abre el enlace que llega al correo **nuevo**, en el mismo navegador, y pulsa **Cambiar correo**. Vale 30 minutos y una vez; hasta entonces no cambia nada.

Al confirmarlo se cierran tus otras sesiones y se avisa al correo anterior, que ya no sirve para entrar. Siguen igual tus roles, tus passkeys, tus cuentas vinculadas y los permisos dados a aplicaciones: para ellas eres la misma persona, con el mismo `sub`. Si el correo nuevo ya tiene cuenta, la página no lo dice, pero a ese correo le llega un aviso.

Nadie puede cambiar el de otra persona, tampoco un propietario. Quien ya no lee su correo anterior puede cambiarlo mientras pueda entrar.

## Tus datos

En **Tu cuenta → Tus datos** cada persona puede, sin pedirlo a nadie:

- **Descargar mis datos:** un JSON con su cuenta, organizaciones, grupos, roles, permisos dados a aplicaciones, cuentas vinculadas, passkeys, sesiones y actividad. No lleva contraseñas ni claves, ni dice sobre quién actuó o quién le concedió algo.
- **Borrar mi cuenta:** lo mismo que darla de baja. El último propietario no puede: nombra antes a otro.

Al borrarla quedan los hechos de la auditoría, con un identificador en lugar de su nombre y su correo, hasta que [vence su plazo](auditoria.md). Si la cuenta se [importó](importar.md), queda también su identificador en el sistema de origen. Tampoco cambian las copias ya hechas ni lo que guarde cada aplicación, que se pide en ella.

## Suspender o dar de baja

- **Suspender** cierra sus sesiones y le impide entrar. Es reversible y conserva sus roles.
- **Dar de baja** borra su correo, su nombre, su contraseña, sus roles, sus cuentas vinculadas y los permisos que dio a aplicaciones. **No se puede deshacer.** La auditoría conserva los hechos con un identificador.

Si nadie puede entrar como propietario, sigue [Recuperar el acceso](recuperar.md).
