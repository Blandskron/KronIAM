# Recuperar el acceso de administrador

Se hace desde el servidor: quien puede ejecutar órdenes en él ya controla la instancia. Todo queda en la auditoría.

## Olvidaste la contraseña

Si la [recuperación por correo](correo.md#qué-puedes-activar-después) está activa, usa «He olvidado la contraseña» en la página de acceso. Si no, desde el servidor:

```bash
docker exec kroniam kroniam recover owner --email ana@example.org
```

Cambia el correo por el tuyo y abre el enlace que aparece. Sirve una vez, caduca en 15 minutos y cierra tus otras sesiones.

## Un propietario no puede entrar

Si además perdió el segundo factor, o solo entraba con una passkey u otro proveedor:

```bash
docker exec kroniam kroniam auth restore-local --email ana@example.org
```

Retira su segundo factor y sus passkeys, cierra sus sesiones y da un enlace para fijar contraseña, que caduca en 15 minutos. Si el segundo factor es obligatorio, lo configurará de nuevo al entrar.

## No queda ningún propietario activo

`kroniam recover grant-owner --email …` hace propietario a un usuario activo que ya exista. Se niega si queda algún propietario.

## "La instalación está bloqueada"

El volumen pertenece a una instancia ya instalada, pero la base está vacía o es de otra.

1. Comprueba que KronIAM usa la base correcta, sobre todo `KRONIAM_DATABASE_URL`.
2. Si la base se perdió, [restaura una copia](copia.md).
3. Solo si no tienes copia y la base está vacía: `docker exec -it kroniam kroniam recover reset-installation` olvida la instancia anterior y permite instalar de nuevo. **Los datos anteriores no se recuperan.**

## Falta una clave

Si los registros dicen que falta alguna clave, no se puede generar otra: lo cifrado quedaría ilegible. Restaura la carpeta `keys` desde la copia.
