# 07. Arranque inicial y recuperación

Estado: funcionan el asistente, `setup-code`, `create-owner`, `recover` y la inicialización ([services.py](../installation/services.py), [recovery.py](../installation/recovery.py)). Los comandos de E4 siguen siendo `PROPUESTA`.

## Recorrido de la persona

```bash
docker run -d --name kroniam -p 8080:8000 -v kroniam-data:/data blandskron/kroniam:0.6.0.dev1
docker exec kroniam kroniam setup-code
```

1. `http://localhost:8080` redirige a `/setup/`. La página muestra el segundo comando.
2. Se escribe el código.
3. Se crea el administrador: nombre, correo y contraseña dos veces.
4. Se confirma la URL pública. Se sugiere la del navegador y se advierte de que cambiarla después afecta a las integraciones. El asistente solo admite `http://` local: para HTTPS u otro nombre hay que definir `KRONIAM_PUBLIC_URL`, que fija los hosts admitidos y las cookies al arrancar.
5. Todo se crea en una transacción, se inicia sesión y se abre la consola.

Todo va en una sola página. Los errores conservan lo escrito, salvo el código y las contraseñas.

La consola muestra el estado real: "Recuperar el acceso", "Conexión HTTP local", "Base SQLite de un solo nodo".

## Máquina de estados

```mermaid
stateDiagram-v2
  [*] --> SinInicializar
  SinInicializar --> SinInicializar: setup-code sustituye al código anterior
  SinInicializar --> Inicializada: asistente o CLI, una sola vez
  Inicializada --> Inicializada: reinicio, actualización, restauración
  [*] --> Bloqueada: el volumen dice inicializada y la base está vacía
  Bloqueada --> Inicializada: restaurar la base correcta
  Bloqueada --> SinInicializar: recover reset-installation con confirmación escrita
```

Mientras no está inicializada solo responden `/setup/`, los estáticos y `/health/*`. Lo demás, incluido OIDC, devuelve 503. En estado bloqueado tampoco responde `/setup/`.

## El código

| Propiedad | Valor |
|---|---|
| Origen | Generador criptográfico del sistema, 128 bits o más, en grupos legibles |
| Emisión | Solo por CLI o secreto montado (`KRONIAM_SETUP_CODE_FILE`, 20 caracteres o más) |
| Almacenamiento | HMAC; nunca en claro ni en registros |
| Vida | 30 minutos desde su emisión. Un código montado cuenta desde el primer arranque que lo lee; reiniciar no lo renueva |
| Uso | Se consume en la misma transacción que crea al administrador |
| Reemisión | Invalida el anterior |
| Límite | 10 fallos por 15 minutos para **toda** la instancia, no por IP; contador atómico en la base |

Tras inicializar, un código montado se ignora y se avisa de que puede retirarse. Si se agotan los intentos, `setup-code` emite uno nuevo y reinicia el contador: quien lo ejecuta ya controla el servidor.

## Creación atómica

Dentro de una transacción:

1. `UPDATE … SET state='initialized', code_hash='' WHERE state='uninitialized'` y, desde el navegador, también con el código vigente. Una sola sentencia comprueba el código, lo consume y decide quién gana. Si no cambia una fila, se aborta.
2. Crear usuario, organización por defecto, membresía, rol `platform.owner` y evento de auditoría.

Después de confirmar se escribe el marcador en el volumen.

La condición del paso 1 funciona igual en SQLite y PostgreSQL y con varios procesos, sin bloqueos propios de un motor. Si falla cualquier paso, no queda usuario ni estado cambiado. Si el proceso cae antes de escribir el marcador, el siguiente arranque lo reconstruye desde la base.

El intento se cuenta antes y en una transacción aparte, para que el aborto no lo borre. El correo y la contraseña se validan antes de gastarlo. Un código erróneo, caducado, sustituido o usado da el mismo mensaje y deja un evento de auditoría.

## Qué ocurre después

| Situación | Comportamiento |
|---|---|
| Reinicio | Sigue inicializada; `/setup/` devuelve 404 |
| Actualización | Igual; las migraciones no tocan el estado |
| Restauración completa | Vuelve inicializada, con sus usuarios y claves |
| Base vacía con volumen antiguo | **Bloqueada**: no reabre el asistente |
| Base de una instancia con el volumen de otra | **Bloqueada**; `reset-installation` también se niega |
| Base antigua sin claves | No arranca. No genera otras en silencio |
| Base inaccesible | 503; nunca se interpreta como "sin inicializar" |
| Base y volumen nuevos | Es una instalación nueva: pide código |

Crear usuarios por registro, invitación o proveedor social **nunca** concede roles de plataforma, tampoco al primero. Lo comprueba [test_people.py](../tests/test_people.py). Solo otro propietario lo concede, desde la ficha de la persona.

## Alternativa por línea de comandos

```bash
docker exec -it kroniam kroniam create-owner --email ana@example.org --name Ana
```

Pide la contraseña sin mostrarla, o la lee de `--password-file`. No existe `--password`, porque quedaría en el historial. Usa el mismo servicio y la misma condición atómica. Si ya está inicializada, falla y no modifica nada.

## Recuperar al administrador

Quien accede al servidor controla la instancia; los comandos parten de ese hecho.

| Comando | Efecto |
|---|---|
| `kroniam recover owner --email …` | Enlace de un uso, 15 minutos, para que un propietario **existente** fije contraseña. Al usarlo se cierran sus sesiones y se desbloquea el acceso |
| `kroniam recover grant-owner --email …` | Da el rol a un usuario existente, solo si no queda ningún propietario activo |
| `kroniam recover reset-installation` | Solo en estado bloqueado y con la base vacía: olvida la instancia anterior del volumen. Pide escribir su identificador, o `--confirm` |
| `kroniam auth restore-local --email …` | Para un propietario activo que no puede entrar: retira su segundo factor y sus passkeys, cierra sus sesiones y tokens y da un enlace de 15 minutos para fijar contraseña |
| `kroniam database from-sqlite` | Con el servidor parado, copia la base de SQLite del volumen en la de PostgreSQL de `KRONIAM_DATABASE_URL`, que debe estar vacía ([guía](guias/postgresql.md)) |
| `kroniam config rollback <capacidad>` | Vuelve a la última configuración que funcionó. `kroniam config list` dice el estado de cada una |

Ninguno reabre `/setup/` en una instancia inicializada, crea cuentas ni quita el segundo factor en silencio: solo `restore-local`, que avisa por correo si está activo. Todos quedan auditados con `actor=cli`.
