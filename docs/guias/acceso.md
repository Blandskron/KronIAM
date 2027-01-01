# Configurar cómo se entra

Con contraseña se entra siempre. Lo demás son **capacidades**: nacen apagadas y las enciende un propietario de la instancia, en **Consola → Capacidades** o, desde un [front propio](front.md), con la API. Lo que lleva datos se guarda, se prueba y se activa; hasta entonces se sigue usando lo anterior.

## Correo

Hace falta un servidor SMTP propio o de tu proveedor. Los enlaces usan la dirección pública: confírmala al instalar o define `KRONIAM_PUBLIC_URL`.

1. En **Capacidades**, pulsa **Añadir** junto a «Correo SMTP».
2. Escribe servidor, puerto, cifrado, usuario, contraseña y remitente. Guardar todavía no cambia nada.
3. Pulsa **Probar**: llega un mensaje a tu propia dirección. Si falla, la página dice por qué.
4. Pulsa **Activar**.

Para cambiar algo, repite los pasos: hasta que actives lo nuevo se sigue usando lo anterior. Si cambias el servidor, el puerto, el cifrado o el usuario, escribe otra vez la contraseña.

## Qué puedes activar después

Con el correo activo, cada persona puede verificar el suyo y [cambiarlo](personas.md#cambiar-el-correo) en **Tu cuenta**. Lo demás se activa sin configurar nada:

| Capacidad | Qué permite | Antes de activarla |
|---|---|---|
| Recuperación por correo | «He olvidado la contraseña» en la página de acceso. El enlace vale 30 minutos | Quien lea el correo de una persona podrá entrar como ella |
| Código por correo | Entrar con un código de 8 cifras en vez de la contraseña | No es un [segundo factor](#segundo-factor): a quien lo tiene también se le pide. La consola pide la contraseña para lo sensible. Quien no haya verificado su correo fija una contraseña nueva la primera vez, y vuelve a crear sus passkeys y a vincular sus proveedores |
| Registro abierto | «Crear una cuenta», para cualquiera que reciba el correo. Una aplicación puede [enviar directamente](contrato.md#enviar-a-crear-una-cuenta) a ella | Entra sin roles en la organización inicial. **Revisa antes qué aplicaciones usa**: podrá entrar en todas. KronIAM les dice que no tiene roles, y cada una decide qué le deja hacer |

A una misma dirección se envían como mucho 5 mensajes por hora. Si alguien no recibe nada, comprueba que su cuenta existe y no está suspendida: la página no lo dice.

### Fijar el correo en el despliegue

Define `KRONIAM_SMTP_HOST` y las demás [variables](referencia.md#variables), con la contraseña en un archivo montado (`KRONIAM_SMTP_PASSWORD_FILE`). La consola las muestra sin dejar cambiarlas. Después se añade, prueba y activa igual.

### Activarlo con una orden

Para repetir una instalación sin pasar por la consola, escribe el correo y lo que depende de él en un [archivo](referencia.md#archivo-de-capacidades) y aplícalo. Envía el mensaje de prueba y, si llega, lo activa todo; si no, no cambia nada.

```bash
docker exec kroniam kroniam config apply /data/capacidades.toml
```

### Si deja de funcionar

El estado pasa a «Error de conexión» cuando falla una prueba o un envío, y se corrige solo en cuanto un envío funciona. **Volver a la que funcionaba** recupera la última configuración que pasó la prueba. También desde el servidor:

```bash
docker exec kroniam kroniam config list
docker exec kroniam kroniam config rollback email
```

## Segundo factor

Cada persona lo activa en **Tu cuenta**, con cualquier aplicación que genere códigos (TOTP): escanea la imagen, escribe el código y guarda los diez códigos de recuperación. Desde entonces se le pide al entrar, también con Google, con otro proveedor o con un código por correo, y antes de cada operación sensible.

**Exigirlo a todos:** en **Capacidades**, **Añadir** y **Activar** «Segundo factor obligatorio». Quien no lo tenga lo configura en su siguiente página, sin quedarse fuera. Desactivarlo no retira el de nadie.

**Si alguien pierde el teléfono,** entra con un código de recuperación. Si tampoco los tiene, un propietario pulsa **Retirar su segundo factor** en su ficha, que quita también sus passkeys. Comprueba antes, por otro medio, que lo pide esa persona. Se cierra todo lo que tuviera abierto. Si es el propietario quien lo pierde, [desde el servidor](recuperar.md#un-propietario-no-puede-entrar).

## Passkeys

Entrar con la huella, la cara o el PIN del dispositivo, o con una llave de seguridad. Valen por los dos factores: no se pide contraseña ni código.

1. La [dirección pública](referencia.md#variables) debe usar un nombre de dominio con `https`, o `localhost`. Con una IP, los navegadores no las admiten y la consola lo dice.
2. En **Capacidades**, **Añadir** y **Activar** «Passkeys».
3. Cada persona crea las suyas en **Tu cuenta**, hasta diez.

**Quedan ligadas al dominio.** Si cambias la dirección pública a otro nombre, dejan de servir y cada persona crea otras: conviene que conserven la contraseña.

## Google

Necesitas la [dirección pública](referencia.md#variables) confirmada y con `https`, y un proyecto en Google Cloud.

1. En **Capacidades**, pulsa **Añadir** junto a «Google» y copia la **Dirección de vuelta**.
2. En la consola de Google Cloud, crea un cliente OAuth de tipo «Aplicación web» con esa dirección exacta.
3. Copia en KronIAM el ID y el secreto de cliente, y guarda.
4. Pulsa **Probar** y entra con tu cuenta de Google. No crea usuarios, no vincula nada ni abre sesión.
5. Pulsa **Activar**.

**Quién puede entrar:** quien haya vinculado su cuenta de Google en **Tu cuenta**. Que el correo coincida no basta: KronIAM nunca vincula solo.

**Cuentas nuevas:** solo con el [registro abierto](#qué-puedes-activar-después) activo, y si Google responde de ese correo (Gmail, o un dominio de Google Workspace). Nacen sin roles y sin contraseña. Para administrar algo hace falta contraseña: se fija con «He olvidado la contraseña» o con el enlace que crea un propietario.

## Microsoft, GitHub y otros

Los pasos son los mismos: añadir, copiar la dirección de vuelta, registrarla en el proveedor, probar y activar. Cambia dónde se registra y si sirve para crear cuentas nuevas con el registro abierto:

| Proveedor | Dónde se registra | ¿Crea cuentas? |
|---|---|---|
| Microsoft | Microsoft Entra, **Registros de aplicaciones**, plataforma «Web». En «Directorio», pon el identificador del tuyo para admitir solo a tu organización | Solo si añades el claim opcional `xms_edov` al ID Token, que dice si el dueño del dominio está verificado |
| GitHub | **Settings → Developer settings → OAuth Apps** | No: no se le pide el correo |
| OpenID Connect | En tu proveedor (Keycloak, Authentik…), un cliente confidencial con flujo de código | Solo los correos verificados de los dominios que escribas |

En «OpenID Connect», el **emisor** se copia tal cual, con o sin barra final. Si está en tu red privada, KronIAM no se conecta hasta que añadas su nombre a [`KRONIAM_PRIVATE_PROVIDERS`](referencia.md#variables).

## Antes de desactivar una forma de entrar

Quien solo use esa necesitará una contraseña. Si ningún propietario pudiera entrar, KronIAM no deja desactivarlo.
