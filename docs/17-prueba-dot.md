# 17. Prueba de django-oauth-toolkit

Resultado de T3-01, del 2026-12-21. **[ADR-03](06-decisiones.md#adr-03) se confirma:** DOT 3.4.2 funciona con el usuario de KronIAM y nada de lo hallado obliga a bifurcarlo. No basta con configurarlo: de 15 carencias, siete se han cerrado aquí heredando de sus clases, una se acepta y siete quedan asignadas a su tarea, sin probar todavía su solución.

## Qué se probó

56 pruebas en [tests/dot](../tests/dot), con los ajustes de KronIAM, su usuario y un cliente propio con organización. Pasan con Python 3.14.4 y Django 5.2.20 en SQLite y PostgreSQL 18.3, y con Django 6.0 en SQLite.

```bash
uv run pytest --ds=dot.settings tests/dot
```

- [test_stock.py](../tests/dot/test_stock.py): DOT con sus clases y los [ajustes seguros](../tests/dot/settings.py). Las pruebas `gap` fijan una carencia: si una versión nueva la corrige, fallan y avisan.
- [test_extension.py](../tests/dot/test_extension.py): las carencias cerradas en [extension.py](../tests/dot/extension.py).

**No es producto.** DOT es solo una dependencia de desarrollo y no entra en la imagen. La carpeta se retira cuando el módulo `oidc` tenga sus propias pruebas.

## Lo que se preguntaba

| Punto | Resultado |
|---|---|
| Usuario propio | Funciona. `sub` es el UUID del usuario |
| Cliente propio | Funciona como modelo intercambiable. Su migración debe ir antes que la de DOT (`run_before`) |
| Issuer en la raíz | Funciona, con los extremos bajo `/oauth/`. Descubrimiento, `iss` del ID Token e `iss` de la respuesta coinciden |
| `resource` y `aud` | El token queda ligado al recurso y no se puede ampliar al canjear ni al renovar. **DOT no comprueba que el recurso esté registrado** |
| `iss` en la respuesta | Presente al conceder. **Falta** cuando el usuario rechaza el permiso |
| Rotación de la renovación | Reutilizar una revoca la familia y su access token |
| Rotación de la clave | Los ID Token vigentes siguen siendo válidos con la clave anterior en la lista de inactivas; `kid` presente |
| Secretos con hash | El secreto usa Argon2id. Los tokens no se guardan, solo su SHA-256. **El código de autorización se guarda en claro** |
| Flujos prohibidos | Rechaza `plain` (también si se omite el método), falta de PKCE, implícito, contraseña, código repetido y retorno distinto |
| Ajustes RFC 9700 | Con todos en `True`, `check --deploy` no avisa de nada |

## Carencias y dónde se cierran

| Carencia de DOT 3.4.2 | Qué hacer | ¿Cerrada en la prueba? | Tarea |
|---|---|---|---|
| Acepta cualquier recurso. Sin `resource`, el token no tiene audiencia y el canje puede elegir una | Recurso obligatorio y registrado en el cliente | Sí | T3-05 |
| Un token para una API no sirve en `userinfo` | Decidir cómo se atiende: el recurso limita dónde se usa | No | T3-05 |
| Cualquier cliente confidencial consulta cualquier token y ve el correo | Responder solo a su audiencia, con `sub` e `iss` y sin correo | Sí | T3-06 |
| Un usuario suspendido conserva código, renovación e introspección | Comprobar `is_active` en los tres, y también en `userinfo`, que no se probó | Sí | T3-06 |
| De dos renovaciones simultáneas, la segunda termina en error 500 | Bloquear la fila y responder `invalid_grant` | Sí | T3-06 |
| Repetir un código no retira lo que ya emitió | Revocarlo, como aconseja RFC 6749 | No | T3-06 |
| `iss` falta en algunos errores | Añadirlo a toda respuesta | Sí | T3-03 |
| `http` se permite o se prohíbe para todos | Solo si los retornos son de la propia máquina | Sí | T3-02 |
| Con `127.0.0.1` acepta cualquier puerto. Lo pide RFC 8252 para programas de escritorio; con `localhost` es exacto | Aceptarlo y explicarlo en la consola | No hace falta | T3-07 |
| Algunos errores del extremo de tokens son JSON anunciado como HTML | Corregir la cabecera | Sí | T3-03 |
| El código se guarda en claro | Dura 60 s, se usa una vez y exige el verificador. Guardar su SHA-256 si no obliga a reescribir el flujo | No | T3-03 |
| Sin issuer configurado, lo toma de la petición | No atender OIDC hasta que exista la URL pública | No | T3-04 |
| Lee cada ajuste una vez y lo conserva | Recargar en todos los procesos al rotar la clave, o exigir reinicio | No | T3-04 |
| El descubrimiento ofrece HS256 | Publicar solo RS256 y no permitir otro en el cliente | No | T3-04 |
| No reconoce un ID Token firmado con la clave anterior | Buscar también en las inactivas al cerrar sesión | No | T3-10 |

## Coste de la introspección

Cada consulta comprueba el secreto con Argon2id: en este equipo, 75 ms por petición, de los que unos 40 son el hash (mediana de 20). KronIAM hace dos cálculos a la vez por proceso, compartidos con el inicio de sesión, así que muchas consultas retrasarían los accesos.

**Propuesta para T3-02:** el secreto lo genera KronIAM con 128 caracteres aleatorios; no se puede adivinar, y Argon2id protege contraseñas que sí. Conviene un hash rápido de los que trae Django, mediante `CLIENT_SECRET_HASHER`. Se decide y se mide allí.

## Lo que no trae

- `private_key_jwt`: el cliente recibe `invalid_client`. Afecta a T6-02.
- Intercambio de tokens (RFC 8693): `unsupported_grant_type`.
- Access token JWT: el código leído solo firma el ID Token. No afecta a v1, que los usa opacos ([ADR-05](06-decisiones.md#adr-05)).

## Límites de esta prueba

- Usa el cliente de pruebas de Django: no hay servidor, TLS, navegador ni biblioteca OIDC de terceros. Eso llega en T3-08 y T3-11.
- No cubre la pantalla de consentimiento, el cierre de sesión, CORS ni la limpieza de tokens caducados.
- Las carencias son de la versión 3.4.2. DOT anuncia que la 4.0 cambia los ajustes RFC 9700 a `True`; al actualizar hay que repetir la prueba.
