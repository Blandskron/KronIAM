# 03. Comparación de productos

**Consulta de todas las fuentes:** 2026-12-20. Las versiones de proyectos abiertos proceden de la API de GitHub ese día; la licencia, del archivo del repositorio o de esa API.

**Cómo leer la columna "Lectura":** **D** = se leyó la documentación del aspecto citado. **G** = solo página general o de entrada: sirve para clasificar el producto, no para afirmar cobertura de funciones. Una celda no dice que un producto carezca de algo.

**Modelo:** *OSS* = código con licencia abierta. *Mixto* = núcleo abierto y partes de pago. *Propietario autohospedable*. *Servicio* = solo gestionado.

## Los 50 productos

### Plataformas autohospedables

| # | Producto | Versión vista | Modelo y licencia | Lo relevante para KronIAM | Lectura | Fuente |
|---|---|---|---|---|---|---|
| 1 | Keycloak | 26.8.3 | OSS, Apache-2.0 | Referencia de estándares y administración; separa consola y cuenta; guía para actuar como servidor de autorización MCP | D | [contenedor](https://www.keycloak.org/getting-started/getting-started-docker), [novedades](https://www.keycloak.org/docs/latest/release_notes/index.html) |
| 2 | authentik | 2026.11.1 | Mixto: MIT + `enterprise/` | Flujos formados por etapas y políticas; Compose con PostgreSQL | D | [flujos](https://docs.goauthentik.io/add-secure-apps/flows-stages/flow/), [Compose](https://docs.goauthentik.io/install-config/install/docker-compose/), [ediciones](https://goauthentik.io/pricing/) |
| 3 | ZITADEL | 4.22.1 | OSS, AGPL-3.0 | Instancia → organización → proyecto → aplicación; delegación entre organizaciones | D | [organizaciones](https://zitadel.com/docs/concepts/structure/organizations), [Compose](https://zitadel.com/docs/self-hosting/deploy/compose) |
| 4 | Ory (Kratos, Hydra, Keto) | 26.2.0 | OSS Apache-2.0; licencia Enterprise y red gestionada aparte | Servicios independientes con contratos claros | D | [proyectos](https://www.ory.com/docs/ecosystem/projects), [Hydra](https://www.ory.com/docs/hydra/self-hosted/quickstart) |
| 5 | Casdoor | 4.38.0 | OSS, Apache-2.0 | Un comando para probar; pide la contraseña del administrador en el primer acceso | D | [Docker](https://casdoor.org/docs/basic/try-with-docker) |
| 6 | Authelia | 4.39.28 | OSS, Apache-2.0 | 2FA y SSO como complemento de un proxy inverso | G | [introducción](https://www.authelia.com/overview/prologue/introduction/) |
| 7 | Janssen | 2.7.1 | OSS, Apache-2.0 | Plataforma de estándares de la Linux Foundation | G | [docs](https://docs.jans.io/stable/) |
| 8 | Gluu Flex | 6.7.1 | Comercial; licencia no detectada por la API | Distribución comercial derivada de Janssen, **no un competidor independiente** | G | [docs](https://docs.gluu.org/) |
| 9 | WSO2 Identity Server y familia | IS 7.3.0; ThunderID 1.1.2 | OSS, Apache-2.0 | ThunderID (antes `asgardeo/thunder`) trata al agente como identidad con propietario | G | [IS](https://is.docs.wso2.com/en/latest/), [ThunderID](https://thunderid.dev) |
| 10 | Logto | 1.47.0 | Mixto: MPL-2.0; funciones de pago en propio y en nube | Organizaciones con plantilla de roles; guías para MCP y agentes | D | [organizaciones](https://docs.logto.io/organizations), [OSS](https://docs.logto.io/logto-oss), [MCP](https://docs.logto.io/use-cases/ai/mcp-server-add-auth) |
| 11 | SuperTokens | 12.6.0 | Mixto: Apache-2.0 + `ee/` | Buena experiencia de desarrollo; MFA y multitenencia de pago | D | [inicio](https://supertokens.com/docs/quickstart/introduction), [precios](https://supertokens.com/pricing) |
| 12 | Authgear | 2026-12-03.0 | OSS, Apache-2.0, y servicio | CIAM para web y móvil | G | [docs](https://docs.authgear.com/) |
| 13 | Hanko | 3.2.2 | OSS, AGPL-3.0 (backend), y servicio | Minimización de datos y passkeys | G | [docs](https://docs.hanko.io/), [precios](https://www.hanko.io/pricing) |
| 14 | Pocket ID | 3.3.0 | OSS, BSD-2 | Proveedor OIDC pequeño, solo passkeys | G | [introducción](https://pocket-id.org/docs/introduction) |
| 15 | Rauthy | 0.38.4 | OSS, Apache-2.0 | Proveedor ligero; declara auditoría externa | G | [libro](https://sebadob.github.io/rauthy/) |
| 16 | Kanidm | 1.12.4 | OSS, MPL-2.0 | Autoridad central para sistemas, red y web | G | [libro](https://kanidm.github.io/kanidm/stable/) |
| 17 | Dex | 2.46.1 | OSS, Apache-2.0 | OIDC que delega en conectores | G | [docs](https://dexidp.io/docs/) |
| 18 | FusionAuth | No verificada | **Propietario autohospedable**, edición gratuita; no es OSS | CIAM con ediciones; passkeys piden licencia gratuita | D (ediciones) | [docs](https://fusionauth.io/docs/), [precios](https://fusionauth.io/pricing) |

### Plataformas empresariales y de nube

Son servicios sin versión de producto única; se fecha la consulta.

| # | Producto | Modelo | Lo relevante para KronIAM | Lectura | Fuente |
|---|---|---|---|---|---|
| 19 | Microsoft Entra ID (antes Azure AD) | Servicio | **Entra Agent ID**: identidad propia para agentes, con acceso autónomo o delegado | D (agentes) | [Entra ID](https://learn.microsoft.com/en-us/entra/identity/), [Agent ID](https://learn.microsoft.com/en-us/entra/agent-id/identity-platform/what-is-agent-id) |
| 20 | Microsoft Entra External ID | Servicio | Identidades externas, separadas de la plantilla | G | [resumen](https://learn.microsoft.com/en-us/entra/external-id/external-identities-overview) |
| 21 | Okta | Servicio | Organización como objeto raíz | D (modelo) | [organizaciones](https://developer.okta.com/docs/concepts/okta-organizations/) |
| 22 | Auth0 (de Okta) | Servicio | Identidad de agentes: autorización delegada y asíncrona | G | [resumen](https://auth0.com/docs/get-started/auth0-overview), [IA](https://auth0.com/ai/docs/intro/overview) |
| 23 | Ping Identity (incluye la antigua ForgeRock) | Servicio y software comercial | PingAM y Advanced Identity Cloud vienen de ForgeRock: **una familia, no dos productos** | G | [docs](https://docs.pingidentity.com/), [PingAM](https://docs.pingidentity.com/pingam/8/index.html) |
| 24 | IBM Verify | Servicio comercial | Gestión de acceso de plantilla y clientes | G | [producto](https://www.ibm.com/products/verify-saas) |
| 25 | Oracle OCI IAM | Servicio | Dominios de identidad | G | [docs](https://docs.oracle.com/en-us/iaas/Content/Identity/home.htm) |
| 26 | OneLogin | Servicio | API de administración de identidad | G | [desarrolladores](https://developers.onelogin.com/) |
| 27 | Amazon Cognito | Servicio | Separa grupos de usuarios y de identidades | G | [guía](https://docs.aws.amazon.com/cognito/latest/developerguide/what-is-amazon-cognito.html) |
| 28 | Google Cloud Identity Platform | Servicio | CIAM de Google Cloud | G | [docs](https://docs.cloud.google.com/identity-platform/docs) |
| 29 | Firebase Authentication | Servicio | Muy cercano al 28; orientado a SDK | G | [docs](https://firebase.google.com/docs/auth) |

### Plataformas para desarrolladores y SaaS

| # | Producto | Modelo | Lo relevante para KronIAM | Lectura | Fuente |
|---|---|---|---|---|---|
| 30 | Clerk | Servicio | Quickstart distinto por framework; instrucciones para agentes de código | D (inicio) | [quickstarts](https://clerk.com/docs/quickstarts/overview) |
| 31 | WorkOS | Servicio | Portal temporal para que el cliente configure su SSO; AuthKit como servidor OAuth de MCP | D | [Admin Portal](https://workos.com/docs/admin-portal), [MCP](https://workos.com/docs/authkit/mcp) |
| 32 | Stytch | Servicio | SSO, SCIM y proveedor OAuth para agentes | G | [docs](https://docs.stytch.com/get-started/introduction) |
| 33 | Descope | Servicio | Flujos visuales; distingue Recurso (audiencia) de Conexión (bóveda) | D | [flujos](https://docs.descope.com/flows), [agentes](https://docs.descope.com/agentic-identity-hub) |
| 34 | Frontegg | Servicio | Portal de autoservicio integrado | G | [docs](https://docs.frontegg.com/) |
| 35 | Kinde | Servicio | SDK por framework; servidores MCP | G | [docs](https://docs.kinde.com/) |
| 36 | Supabase Auth | OSS, MIT (2.200.0), y servicio | Autenticación unida a la base de datos | G | [docs](https://supabase.com/docs/guides/auth) |

### Directorios, federación, gobierno e infraestructura

Resuelven problemas vecinos; no son sustitutos directos de KronIAM.

| # | Producto | Modelo | Lo relevante para KronIAM | Lectura | Fuente |
|---|---|---|---|---|---|
| 37 | FreeIPA | OSS, GPL-3.0 | Directorio y Kerberos para Linux | G | [acerca de](https://www.freeipa.org/page/About) |
| 38 | Shibboleth IdP | OSS, serie 5.3 | Federación SAML académica | G | [IdP 5](https://shibboleth.atlassian.net/wiki/spaces/IDP5/overview) |
| 39 | JumpCloud | Servicio | Directorio y dispositivos | G | [plataforma](https://jumpcloud.com/platform) |
| 40 | Duende IdentityServer | **Código visible, comercial** (8.1.0) | Framework para construir un proveedor en ASP.NET Core | G | [docs](https://docs.duendesoftware.com/identityserver/), [producto](https://duendesoftware.com/products/identityserver) |
| 41 | SailPoint | Comercial | Gobierno de identidades, también no humanas | G | [docs](https://documentation.sailpoint.com/) |
| 42 | AWS IAM | Servicio | Autorización de recursos de AWS | G | [guía](https://docs.aws.amazon.com/IAM/latest/UserGuide/introduction.html) |
| 43 | AWS IAM Identity Center | Servicio | Acceso de plantilla; distinto de AWS IAM | G | [guía](https://docs.aws.amazon.com/singlesignon/latest/userguide/what-is.html) |
| 44 | Google Cloud IAM | Servicio | Principal + rol + recurso | G | [resumen](https://docs.cloud.google.com/iam/docs/overview) |
| 45 | Teleport | Mixto: AGPL-3.0 y ediciones comerciales (18.11.10) | Acceso a infraestructura con identidad | G | [docs](https://goteleport.com/docs/) |
| 46 | SPIFFE / SPIRE | OSS, Apache-2.0 (SPIRE 1.16.1) | Estándar e implementación de identidad de cargas | D | [conceptos](https://spiffe.io/docs/latest/spiffe-about/spiffe-concepts/), [SPIRE](https://spiffe.io/docs/latest/spire-about/spire-concepts/) |

### Motores de autorización

Deciden permisos; no autentican personas.

| # | Producto | Modelo | Lo relevante para KronIAM | Lectura | Fuente |
|---|---|---|---|---|---|
| 47 | OpenFGA | OSS, Apache-2.0 (1.23.1) | Permisos por relaciones, inspirado en Zanzibar | D | [conceptos](https://openfga.dev/docs/concepts) |
| 48 | Cerbos | OSS, Apache-2.0 (0.58.0); Hub comercial | Decisión sin estado con políticas versionadas | D | [docs](https://docs.cerbos.dev/cerbos/latest/) |
| 49 | Open Policy Agent | OSS, Apache-2.0 (1.23.3) | Motor general de políticas | G | [docs](https://www.openpolicyagent.org/docs) |
| 50 | Permit.io | Servicio con componentes OSS (OPAL, PDP) | Capa gestionada de permisos | G | [docs](https://docs.permit.io/) |

## Lo que enseña cada referente profundo

**Arranque.** Keycloak pasa usuario y contraseña del administrador en el comando de prueba (`admin/admin`). ZITADEL publica en su guía rápida una contraseña inicial conocida y levanta Traefik, API, login y PostgreSQL. Casdoor ofrece una imagen todo en uno donde quien abre primero la página fija la contraseña; su documentación avisa de que los datos se pierden con el contenedor y de que no es para producción. authentik exige generar dos secretos y recomienda 2 CPU y 2 GB. **Hueco para KronIAM:** un solo contenedor, datos persistentes, ninguna credencial conocida y prueba de posesión del servidor.

**Organizaciones.** ZITADEL separa proyecto y organización y permite delegar la asignación de roles. Logto define roles de organización una vez y los aplica a todas. KronIAM adapta ambas ideas con una organización por defecto.

**Flujos.** authentik y Descope hacen configurable cada paso. Es potente, pero un flujo mal dibujado puede saltarse una comprobación. KronIAM ofrecerá políticas acotadas, no un editor.

**Agentes.** Entra Agent ID, Descope, ThunderID y authentik coinciden en separar al agente de la cuenta de servicio, asignarle responsable y distinguir acceso propio y delegado. Keycloak publica guía MCP y su soporte de CIMD figura como experimental.

## Decisiones por idea

Coste relativo: B bajo, M medio, A alto.

| Idea | Problema que resuelve | Referencia | Beneficio | Coste | Dependencias | Encaje | Prioridad | Decisión |
|---|---|---|---|---|---|---|---|---|
| Un contenedor con volumen | Instalación con muchas piezas | Casdoor | Primera prueba rápida | M | SQLite, volumen | Alto | 1 | **Adaptar**, con persistencia |
| Código de instalación de un uso | Primer visitante administrador | Contraejemplos anteriores | Evita la toma de la instancia | B | CLI | Alto | 1 | **Adoptar** (diseño propio) |
| Consola y cuenta separadas | Mezclar administrar y ser usuario | Keycloak | Menos privilegios expuestos | M | Plantillas | Alto | 1 | **Adoptar** |
| OIDC como contrato único | Integraciones a medida | Keycloak, Ory | Cualquier lenguaje | M | DOT | Alto | 1 | **Adoptar** |
| Quickstart por framework con valores ya rellenados | Integración lenta | Clerk, SuperTokens | Menos errores de callback | M | OIDC | Alto | 1 | **Adaptar** |
| Organización por defecto | Migrar a multitenencia más tarde | ZITADEL, Logto | Sin migración destructiva | B | Modelo | Alto | 1 | **Adaptar** |
| Audiencia por recurso | Tokens válidos en cualquier API | Descope, MCP | Limita el robo de tokens | B | DOT 3.4 | Alto | 1 | **Adoptar** |
| Asistente de proveedor con prueba | Configuración social errónea | WorkOS | Menos soporte | M | Centro de configuración | Alto | 2 | **Adaptar** |
| Enlace temporal para el TI del cliente | SSO empresarial con soporte manual | WorkOS | Autoservicio | M | SSO por organización | Medio | 3 | **Diferir** (E5/E8) |
| Agente como tipo de identidad | Auditoría confusa | Entra Agent ID, ThunderID | Quién pidió y quién ejecutó | M | Cuentas de servicio | Alto | 2 | **Adoptar** (E6) |
| Servidor de autorización MCP | MCP sin control de acceso | Keycloak, WorkOS, Logto | Caso de uso actual | M | OIDC, audiencias | Alto | 2 | **Adoptar** (E6) |
| Bóveda de tokens de terceros | Agentes con secretos | Descope | Agente sin credenciales | A | Cifrado, consentimiento | Medio | 4 | **Diferir** |
| Editor visual de flujos | Personalización | authentik, Descope | Flexibilidad | A | Motor de flujos | Bajo | 5 | **Excluir** de v1 |
| Permisos por relación | "¿Puede X ver el documento Y?" | OpenFGA | Detalle fino | A | Servicio extra | Medio | 4 | **Diferir**: interfaz preparada, motor externo |
| Políticas como código | Reglas complejas | Cerbos, OPA | Reglas probables | A | Servicio extra | Medio | 4 | **Diferir** |
| Identidad de carga sin secreto | Secretos estáticos | SPIFFE | Sin secretos que rotar | A | Plataforma del cliente | Medio | 4 | **Diferir** (E8) |
| Varios servicios separados | Escalado independiente | Ory | Modularidad | A | Orquestación | Bajo | 5 | **Excluir**: monolito modular |
| Funciones de seguridad de pago | Financiación | SuperTokens, Logto | — | — | — | Contrario a la visión | — | **Excluir** |

## Especificaciones consultadas

| Especificación | Estado al consultar | Uso |
|---|---|---|
| [MCP 2026-07-28, autorización](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization) | Vigente | E6 |
| [A2A 1.0](https://a2a-protocol.org/latest/specification/) | Vigente | E7 |
| [RFC 9700](https://www.rfc-editor.org/rfc/rfc9700.html) | Publicada (BCP) | E3 |
| OAuth 2.1 | **Borrador** | Solo orientación |
| [CIMD](https://datatracker.ietf.org/doc/draft-ietf-oauth-client-id-metadata-document/) | **Borrador** | E6, experimental |
| [ID-JAG](https://datatracker.ietf.org/doc/draft-ietf-oauth-identity-assertion-authz-grant/) | **Borrador 06** | Vigilar |
| [RFC 8707](https://www.rfc-editor.org/rfc/rfc8707.html), [RFC 9728](https://www.rfc-editor.org/rfc/rfc9728.html) | Publicadas | E3 y E6 |
| [NIST SP 800-63B-4](https://pages.nist.gov/800-63-4/sp800-63b.html), [OWASP contraseñas](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html) | Publicadas | E1 |

## Límites de esta comparación

- No se instaló ni probó ningún producto.
- Las filas G no permiten comparar funciones; antes de afirmar públicamente "KronIAM tiene X y otro no", hay que hacer una lectura D de ese aspecto.
- Precios y ediciones cambian: no se copian cifras.
