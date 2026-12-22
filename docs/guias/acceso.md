# Segundo factor y Google

## Segundo factor

Cada persona lo activa en **Tu cuenta**, con cualquier aplicación que genere códigos (TOTP): escanea la imagen, escribe el código y guarda los diez códigos de recuperación. Desde entonces se le pide al entrar, también con Google o con un código por correo, y antes de cada operación sensible.

**Exigirlo a todos:** en **Capacidades**, **Añadir** y **Activar** «Segundo factor obligatorio». Quien no lo tenga lo configura en su siguiente página, sin quedarse fuera. Desactivarlo no retira el de nadie.

**Si alguien pierde el teléfono,** entra con un código de recuperación. Si tampoco los tiene, un propietario pulsa **Retirar su segundo factor** en su ficha. Comprueba antes, por otro medio, que lo pide esa persona. Se cierra todo lo que tuviera abierto. Si es el propietario quien lo pierde, [desde el servidor](recuperar.md#un-propietario-no-puede-entrar).

## Google

Necesitas ser propietario, la [dirección pública](../09-imagen-y-operacion.md#variables) confirmada y con `https`, y un proyecto en Google Cloud.

1. En **Capacidades**, pulsa **Añadir** junto a «Google» y copia la **URI de redirección autorizada**.
2. En la consola de Google Cloud, crea un cliente OAuth de tipo «Aplicación web» con esa dirección exacta.
3. Copia en KronIAM el ID y el secreto de cliente, y guarda.
4. Pulsa **Probar** y entra con tu cuenta de Google. No crea usuarios, no vincula nada ni abre sesión.
5. Pulsa **Activar**.

**Quién puede entrar:** quien haya vinculado su cuenta de Google en **Tu cuenta**. Que el correo coincida no basta: KronIAM nunca vincula solo.

**Cuentas nuevas:** solo con el [registro abierto](correo.md#qué-puedes-activar-después) activo, y si Google responde de ese correo (Gmail, o un dominio de Google Workspace). Nacen sin roles y sin contraseña. Para administrar algo hace falta contraseña: se fija con «He olvidado la contraseña» o con el enlace que crea un propietario.

**Antes de desactivarlo,** ten en cuenta que quien solo use Google necesitará una contraseña. Si ningún propietario pudiera entrar, KronIAM no deja desactivarlo.
