# Configurar el correo

Hace falta un servidor SMTP propio o de tu proveedor, y ser propietario de la instancia. **Por ahora KronIAM solo envía el mensaje de prueba**; la recuperación de la contraseña por correo llegará en otra versión.

## Desde la consola

1. En **Capacidades**, pulsa **Añadir** junto a «Correo SMTP».
2. Escribe servidor, puerto, cifrado, usuario, contraseña y remitente. Guardar todavía no cambia nada.
3. Pulsa **Probar**: llega un mensaje a tu propia dirección. Si falla, la página dice por qué.
4. Pulsa **Activar**.

Para cambiar algo, repite los pasos: hasta que actives lo nuevo se sigue usando lo anterior. Si cambias el servidor, el puerto, el cifrado o el usuario, escribe otra vez la contraseña.

## Desde el despliegue

Define `KRONIAM_SMTP_HOST` y las demás [variables](../09-imagen-y-operacion.md#variables), con la contraseña en un archivo montado (`KRONIAM_SMTP_PASSWORD_FILE`). La consola las muestra sin dejar cambiarlas. Después se añade, prueba y activa igual.

## Si deja de funcionar

El estado pasa a «Error de conexión» cuando una prueba falla. **Volver a la que funcionaba** recupera la última configuración que pasó la prueba. También desde el servidor:

```bash
docker exec kroniam kroniam config list
docker exec kroniam kroniam config rollback email
```
