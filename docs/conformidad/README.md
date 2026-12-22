# Conformidad OpenID Connect

Resultado de la suite de la OpenID Foundation contra KronIAM, publicado entero, con sus fallos. **Pasar la suite no es estar certificado**: la certificación la concede la OpenID Foundation con su propio proceso, y KronIAM no la ha pedido.

## 2026-12-22, `0.3.0.dev2` con las correcciones de este resultado

- Suite: `release-v5.3.5` (commit `246b2c14`), construida en local.
- Plan: `oidcc-basic-certification-test-plan`, con descubrimiento y cliente registrado de antemano, `client_secret_basic`.
- KronIAM: el [Compose de producción](../../deploy/production/compose.yaml) con TLS, PostgreSQL y el dominio `kroniam.test`. Lo monta, lo configura y lo desmonta [run.py](../../tests/conformance/run.py), con un propietario y dos clientes creados para la ocasión.
- Resultado: **2 pasan, 30 fallan y 3 se omiten**, de 35 módulos.

### Por qué fallan

- **27, por PKCE.** KronIAM exige PKCE S256 a todo cliente ([seguridad](../08-seguridad.md)), y el plan básico solo lo envía en `oidcc-ensure-request-with-valid-pkce-succeeds`, que pasa. Los demás se detienen en el primer paso. Uno es `oidcc-prompt-none-not-logged-in`: recibe `invalid_request` por la falta de PKCE antes que `login_required`. Que el plan pase depende de [P-05](../06-decisiones.md#pendientes-del-propietario).
- **2, por cómo se ejecutó.** `oidcc-ensure-registered-redirect-uri` y `oidcc-ensure-request-object-with-redirect-uri` envían una dirección de vuelta no registrada. KronIAM hace lo debido: muestra su página de error y no vuelve a la aplicación. La suite pide entonces una captura de esa página para revisarla a mano, y una ejecución automática no la da.
- **3 omitidos**: `oidcc-scope-address`, `oidcc-scope-phone` y `oidcc-scope-all`. KronIAM no ofrece esos datos.

### Lo que corrigió esta ejecución

- La petición de autorización por `POST`, que OpenID Connect obliga a admitir, se rechazaba por la protección CSRF. Ahora pasa a la dirección con un `303` y sigue como `GET`; el formulario de permiso conserva su protección.
- La página que deja el sitio recargaba con la dirección de destino, y el navegador de la suite (HtmlUnit) la pasa entera a minúsculas, también `client_id` y `state`. La recarga va ahora por un paso propio, `/leave/<clave>/`, de un solo uso y ligado a la sesión.

### Módulos

| Módulo | Resultado | Condición que falla | Motivo |
|---|---|---|---|
| `oidcc-alternate-happy-flow` | Falla | CheckIfAuthorizationEndpointError | `Code challenge required.`: la petición no lleva PKCE |
| `oidcc-claims-essential` | Falla | CheckIfAuthorizationEndpointError | `Code challenge required.`: la petición no lleva PKCE |
| `oidcc-claims-locales` | Falla | CheckIfAuthorizationEndpointError | `Code challenge required.`: la petición no lleva PKCE |
| `oidcc-codereuse-30seconds` | Falla | CheckIfAuthorizationEndpointError | `Code challenge required.`: la petición no lleva PKCE |
| `oidcc-codereuse` | Falla | CheckIfAuthorizationEndpointError | `Code challenge required.`: la petición no lleva PKCE |
| `oidcc-display-page` | Falla | CheckIfAuthorizationEndpointError | `Code challenge required.`: la petición no lleva PKCE |
| `oidcc-display-popup` | Falla | CheckIfAuthorizationEndpointError | `Code challenge required.`: la petición no lleva PKCE |
| `oidcc-ensure-post-request-succeeds` | Falla | CheckIfAuthorizationEndpointError | `Code challenge required.`: la petición no lleva PKCE |
| `oidcc-ensure-registered-redirect-uri` | Falla | WebRunner | Muestra la página de error y no vuelve a la aplicación: la suite espera una captura |
| `oidcc-ensure-request-object-with-redirect-uri` | Falla | WebRunner | Muestra la página de error y no vuelve a la aplicación: la suite espera una captura |
| `oidcc-ensure-request-with-acr-values-succeeds` | Falla | CheckIfAuthorizationEndpointError | `Code challenge required.`: la petición no lleva PKCE |
| `oidcc-ensure-request-with-unknown-parameter-succeeds` | Falla | CheckIfAuthorizationEndpointError | `Code challenge required.`: la petición no lleva PKCE |
| `oidcc-ensure-request-with-valid-pkce-succeeds` | Pasa |  |  |
| `oidcc-ensure-request-without-nonce-succeeds-for-code-flow` | Falla | CheckIfAuthorizationEndpointError | `Code challenge required.`: la petición no lleva PKCE |
| `oidcc-id-token-hint` | Falla | CheckIfAuthorizationEndpointError | `Code challenge required.`: la petición no lleva PKCE |
| `oidcc-login-hint` | Falla | CheckIfAuthorizationEndpointError | `Code challenge required.`: la petición no lleva PKCE |
| `oidcc-max-age-1` | Falla | CheckIfAuthorizationEndpointError | `Code challenge required.`: la petición no lleva PKCE |
| `oidcc-max-age-10000` | Falla | CheckIfAuthorizationEndpointError | `Code challenge required.`: la petición no lleva PKCE |
| `oidcc-prompt-login` | Falla | CheckIfAuthorizationEndpointError | `Code challenge required.`: la petición no lleva PKCE |
| `oidcc-prompt-none-logged-in` | Falla | CheckIfAuthorizationEndpointError | `Code challenge required.`: la petición no lleva PKCE |
| `oidcc-prompt-none-not-logged-in` | Falla | CheckErrorFromAuthorizationEndpointIsOneThatRequiredAUserInterface | 'error' field has an unexpected value |
| `oidcc-refresh-token` | Falla | CheckIfAuthorizationEndpointError | `Code challenge required.`: la petición no lleva PKCE |
| `oidcc-response-type-missing` | Pasa |  |  |
| `oidcc-scope-address` | Omitida |  | Skipped evaluation due to missing required element: client jwks |
| `oidcc-scope-all` | Omitida |  | Skipped evaluation due to missing required element: client jwks |
| `oidcc-scope-email` | Falla | CheckIfAuthorizationEndpointError | `Code challenge required.`: la petición no lleva PKCE |
| `oidcc-scope-phone` | Omitida |  | Skipped evaluation due to missing required element: client jwks |
| `oidcc-scope-profile` | Falla | CheckIfAuthorizationEndpointError | `Code challenge required.`: la petición no lleva PKCE |
| `oidcc-server` | Falla | CheckIfAuthorizationEndpointError | `Code challenge required.`: la petición no lleva PKCE |
| `oidcc-server-client-secret-post` | Falla | CheckIfAuthorizationEndpointError | `Code challenge required.`: la petición no lleva PKCE |
| `oidcc-ui-locales` | Falla | CheckIfAuthorizationEndpointError | `Code challenge required.`: la petición no lleva PKCE |
| `oidcc-unsigned-request-object-supported-correctly-or-rejected-as-unsupported` | Falla | CheckIfAuthorizationEndpointError | `Code challenge required.`: la petición no lleva PKCE |
| `oidcc-userinfo-get` | Falla | CheckIfAuthorizationEndpointError | `Code challenge required.`: la petición no lleva PKCE |
| `oidcc-userinfo-post-body` | Falla | CheckIfAuthorizationEndpointError | `Code challenge required.`: la petición no lleva PKCE |
| `oidcc-userinfo-post-header` | Falla | CheckIfAuthorizationEndpointError | `Code challenge required.`: la petición no lleva PKCE |

Los registros completos de la suite no se publican: contienen las credenciales de la ejecución, aunque ya no existan.
