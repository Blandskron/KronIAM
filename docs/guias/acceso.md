# Segundo factor, passkeys y otros proveedores

## Segundo factor

Cada persona lo activa en **Tu cuenta**, con cualquier aplicación que genere códigos (TOTP): escanea la imagen, escribe el código y guarda los diez códigos de recuperación. Desde entonces se le pide al entrar, también con Google, con otro proveedor o con un código por correo, y antes de cada operación sensible.

**Exigirlo a todos:** en **Capacidades**, **Añadir** y **Activar** «Segundo factor obligatorio». Quien no lo tenga lo configura en su siguiente página, sin quedarse fuera. Desactivarlo no retira el de nadie.

**Si alguien pierde el teléfono,** entra con un código de recuperación. Si tampoco los tiene, un propietario pulsa **Retirar su segundo factor** en su ficha, que quita también sus passkeys. Comprueba antes, por otro medio, que lo pide esa persona. Se cierra todo lo que tuviera abierto. Si es el propietario quien lo pierde, [desde el servidor](recuperar.md#un-propietario-no-puede-entrar).

## Passkeys

Entrar con la huella, la cara o el PIN del dispositivo, o con una llave de seguridad. Valen por los dos factores: no se pide contraseña ni código.

1. La [dirección pública](../09-imagen-y-operacion.md#variables) debe usar un nombre de dominio con `https`, o `localhost`. Con una IP, los navegadores no las admiten y la consola lo dice.
2. En **Capacidades**, **Añadir** y **Activar** «Passkeys».
3. Cada persona crea las suyas en **Tu cuenta**, hasta diez.

**Quedan ligadas al dominio.** Si cambias la dirección pública a otro nombre, dejan de servir y cada persona crea otras: conviene que conserven la contraseña.

## Google

Necesitas ser propietario, la [dirección pública](../09-imagen-y-operacion.md#variables) confirmada y con `https`, y un proyecto en Google Cloud.

1. En **Capacidades**, pulsa **Añadir** junto a «Google» y copia la **Dirección de vuelta**.
2. En la consola de Google Cloud, crea un cliente OAuth de tipo «Aplicación web» con esa dirección exacta.
3. Copia en KronIAM el ID y el secreto de cliente, y guarda.
4. Pulsa **Probar** y entra con tu cuenta de Google. No crea usuarios, no vincula nada ni abre sesión.
5. Pulsa **Activar**.

**Quién puede entrar:** quien haya vinculado su cuenta de Google en **Tu cuenta**. Que el correo coincida no basta: KronIAM nunca vincula solo.

**Cuentas nuevas:** solo con el [registro abierto](correo.md#qué-puedes-activar-después) activo, y si Google responde de ese correo (Gmail, o un dominio de Google Workspace). Nacen sin roles y sin contraseña. Para administrar algo hace falta contraseña: se fija con «He olvidado la contraseña» o con el enlace que crea un propietario.

## Microsoft, GitHub y otros

Los pasos son los mismos: añadir, copiar la dirección de vuelta, registrarla en el proveedor, probar y activar. Cambia dónde se registra y si sirve para crear cuentas nuevas con el registro abierto:

| Proveedor | Dónde se registra | ¿Crea cuentas? |
|---|---|---|
| Microsoft | Microsoft Entra, **Registros de aplicaciones**, plataforma «Web». En «Directorio», pon el identificador del tuyo para admitir solo a tu organización | Solo si añades el claim opcional `xms_edov` al ID Token, que dice si el dueño del dominio está verificado |
| GitHub | **Settings → Developer settings → OAuth Apps** | No: no se le pide el correo |
| OpenID Connect | En tu proveedor (Keycloak, Authentik…), un cliente confidencial con flujo de código | Solo los correos verificados de los dominios que escribas |

En «OpenID Connect», el **emisor** se copia tal cual, con o sin barra final. Si está en tu red privada, KronIAM no se conecta hasta que añadas su nombre a [`KRONIAM_PRIVATE_PROVIDERS`](../09-imagen-y-operacion.md#variables).

## Antes de desactivar una forma de entrar

T en cuenta que quien solo use esa necesitará una contraseña. Si ningún propietario pudiera entrar, KronIAM no deja desactivarlo.
