# 01. Visión, alcance y límites

## Qué es KronIAM

KronIAM será un proveedor de identidad y acceso (IAM/CIAM) de código abierto, hecho en Django, autohospedable y distribuido como imagen de contenedor. Una organización lo instala, crea su administrador desde el navegador, registra aplicaciones y activa solo las capacidades que necesita.

Hoy hay una imagen de desarrollo para probar e integrar, no para producción ([estado](ESTADO.md)). Los siete proyectos de referencia se retiraron el 2026-12-20; siguen en el commit `9443bb1`.

## Recorrido objetivo

1. Obtener una imagen versionada.
2. Ejecutar un comando documentado, con un volumen persistente.
3. Abrir el navegador en el puerto elegido.
4. Obtener el código de instalación con un segundo comando y crear el administrador en el asistente HTML.
5. Entrar en la consola.
6. Registrar una aplicación y sus roles.
7. Integrarla con una biblioteca OIDC estándar.
8. Activar más capacidades cuando hagan falta.

El paso 4 añade un comando a propósito: evita imprimir secretos en los registros y que el primer visitante se quede con la instalación ([detalle](07-arranque-inicial.md)).

## De "en segundos" a objetivos medibles

M1 a M3 están [medidos](15-pruebas-y-compatibilidad.md#resultados-de-e1) en un equipo y cumplen. M4 a M6 siguen siendo **objetivos (hipótesis)** y no pueden publicarse como prestaciones hasta medirlos.

| Intervalo | Desde | Hasta | Objetivo inicial | Depende de KronIAM |
|---|---|---|---|---|
| M1 Descarga | `docker pull` | imagen local | No se promete; se publica el tamaño comprimido | Solo el tamaño |
| M2 Arranque en frío | `docker run`, imagen ya local, volumen vacío | `/health/ready` responde 200 | p95 ≤ 30 s | Sí |
| M3 Rearranque | `docker start`, volumen inicializado | `/health/ready` responde 200 | p95 ≤ 10 s | Sí |
| M4 Inicialización | Primera carga del asistente | Consola con sesión iniciada | ≤ 2 min con una persona siguiendo la guía | En parte |
| M5 Primera integración | Consola abierta | Login OIDC completo en la aplicación de ejemplo | ≤ 15 min con una persona siguiendo el quickstart | En parte |
| M6 Proveedor externo | Abrir "Añadir Google" | Prueba de conexión correcta | Se mide, no se promete: incluye pasos en Google | No |

El método de medición está en [pruebas](15-pruebas-y-compatibilidad.md#medición-de-tiempos).

## A quién sirve

- Equipos con varias aplicaciones propias que quieren un inicio de sesión único.
- Productos SaaS que necesitan organizaciones, roles e invitaciones.
- Equipos que exponen APIs o servidores MCP y necesitan identidades de servicio y permisos acotados.

Los consumidores pueden usar cualquier lenguaje o framework. **Ninguno necesita Agnara, Django ni bibliotecas de BLANDSKRON**: el contrato son OIDC y OAuth 2.0.

## Dentro y fuera del alcance

| Dentro | Fuera |
|---|---|
| Identidad local, sesiones, roles y permisos | Planes, suscripciones, cobros y *entitlements* comerciales |
| Proveedor OIDC/OAuth 2.0 | Provisión operativa de otros productos (WhatsApp, CRM, IA) |
| Consola, panel personal, Django Admin técnico | Gateway de API: el patrón de Identity Bridge es una opción del consumidor |
| Capacidades opcionales: correo, MFA, social, organizaciones, agentes | Directorio de red (LDAP/Kerberos), gestión de dispositivos y PAM |
| Emisión de identidad para agentes y servidores MCP/A2A | Ejecutar o alojar modelos de IA |

### Ideas de otros productos que se aplazan o se excluyen

De la comparación con 50 productos (commit `9443bb1`, solo su documentación) se adoptaron ya un contenedor con volumen, el código de instalación, consola y cuenta separadas, OIDC como contrato, la organización por defecto y la audiencia por recurso. Queda:

| Idea | Referencia | Decisión |
|---|---|---|
| Quickstart por framework con valores rellenados | Clerk, SuperTokens | T3-08 y T3-09 |
| Asistente de proveedor con prueba | WorkOS | T4-06 |
| Agente como tipo de identidad; servidor de autorización MCP | Entra Agent ID, Keycloak | E6 |
| Enlace temporal para el TI del cliente | WorkOS | Diferida a E5 y E8 |
| Bóveda de tokens de terceros; permisos por relación; políticas como código; identidad de carga sin secreto | Descope, OpenFGA, Cerbos, SPIFFE | Diferidas, sin tarea |
| Editor visual de flujos; varios servicios separados; funciones de seguridad de pago | authentik, Ory, SuperTokens | Excluidas |

Antes de afirmar en público «KronIAM tiene X y otro no», hay que leer a fondo ese aspecto del otro producto.

## Límites que no se deben ocultar

- Emitir JWT desde un endpoint de login no convierte a un sistema en proveedor OIDC.
- Registrar un agente no equivale a implementar A2A.
- "Seguro", "enterprise-ready", "certificado" y "soporte completo" no se usan sin la evidencia que define [pruebas](15-pruebas-y-compatibilidad.md#afirmaciones-públicas).
- El perfil SQLite es de un solo nodo.

## Suposiciones

| Suposición | Consecuencia si es falsa |
|---|---|
| El propietario elegirá Apache-2.0 o MIT para KronIAM | Con AGPL cambiaría la adopción por terceros; sin licencia **no se puede publicar como open source** |
| El primer público usa Docker en un único servidor | Si fuera Kubernetes, la etapa 8 se adelantaría |
| Las referencias propias pueden relicenciarse por su titular | Si no, solo se reutilizan ideas, no código |
