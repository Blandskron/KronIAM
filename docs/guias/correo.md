# Configurar el correo

Hace falta un servidor SMTP propio o de tu proveedor, y ser propietario de la instancia. Los enlaces usan la dirección pública: confírmala al instalar o define `KRONIAM_PUBLIC_URL`.

## Desde la consola

1. En **Capacidades**, pulsa **Añadir** junto a «Correo SMTP».
2. Escribe servidor, puerto, cifrado, usuario, contraseña y remitente. Guardar todavía no cambia nada.
3. Pulsa **Probar**: llega un mensaje a tu propia dirección. Si falla, la página dice por qué.
4. Pulsa **Activar**.

Para cambiar algo, repite los pasos: hasta que actives lo nuevo se sigue usando lo anterior. Si cambias el servidor, el puerto, el cifrado o el usuario, escribe otra vez la contraseña.

## Qué puedes activar después

Con el correo activo, cada persona puede verificar el suyo y [cambiarlo](personas.md#cambiar-el-correo) en **Tu cuenta**. Lo demás está en **Capacidades**: **Añadir** y **Activar**, sin nada que configurar.

| Capacidad | Qué permite | Antes de activarla |
|---|---|---|
| Recuperación por correo | «He olvidado la contraseña» en la página de acceso. El enlace vale 30 minutos | Quien lea el correo de una persona podrá entrar como ella |
| Código por correo | Entrar con un código de 8 cifras en vez de la contraseña | No es un [segundo factor](acceso.md): a quien lo tiene también se le pide. La consola pide la contraseña para lo sensible. Quien no haya verificado su correo fija una contraseña nueva la primera vez, y vuelve a crear sus passkeys y a vincular sus proveedores |
| Registro abierto | «Crear una cuenta», para cualquiera que reciba el correo. Una aplicación puede [enviar directamente](contrato.md#enviar-a-crear-una-cuenta) a ella | Entra sin roles en la organización inicial. **Revisa antes qué aplicaciones usa**: podrá entrar en todas. KronIAM les dice que no tiene roles, y cada una decide qué le deja hacer |

A una misma dirección se envían como mucho 5 mensajes por hora. Si alguien no recibe nada, comprueba que su cuenta existe y no está suspendida: la página no lo dice.

## Desde el despliegue

Define `KRONIAM_SMTP_HOST` y las demás [variables](referencia.md#variables), con la contraseña en un archivo montado (`KRONIAM_SMTP_PASSWORD_FILE`). La consola las muestra sin dejar cambiarlas. Después se añade, prueba y activa igual.

## Con una orden

Para repetir una instalación sin pasar por la consola, escribe el correo y lo que depende de él en un [archivo](referencia.md#archivo-de-capacidades) y aplícalo. Envía el mensaje de prueba y, si llega, lo activa todo; si no, no cambia nada.

```bash
docker exec kroniam kroniam config apply /data/capacidades.toml
```

## Si deja de funcionar

El estado pasa a «Error de conexión» cuando falla una prueba o un envío, y se corrige solo en cuanto un envío funciona. **Volver a la que funcionaba** recupera la última configuración que pasó la prueba. También desde el servidor:

```bash
docker exec kroniam kroniam config list
docker exec kroniam kroniam config rollback email
```
