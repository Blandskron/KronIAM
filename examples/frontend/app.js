// Página de ejemplo que entra con KronIAM sin servidor propio: código de autorización con PKCE.
// No guarda secreto: es un cliente frontend. Canjea el código en /oauth/token desde su origen,
// que KronIAM admite (CORS) porque es el de su retorno registrado. El token queda en memoria.
// El hash del verificador lo calcula WebCrypto, la implementación del propio navegador.

const config = await (await fetch("config.json")).json();
const metadata = await (await fetch(`${config.issuer}/.well-known/openid-configuration`)).json();
const $ = (id) => document.getElementById(id);

function random() {
  return base64url(crypto.getRandomValues(new Uint8Array(32)));
}

function base64url(bytes) {
  return btoa(String.fromCharCode(...new Uint8Array(bytes)))
    .replaceAll("+", "-").replaceAll("/", "_").replaceAll("=", "");
}

async function login() {
  const verifier = random();
  const challenge = base64url(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier)));
  const state = random();
  const nonce = random();
  sessionStorage.setItem("pending", JSON.stringify({ verifier, state, nonce }));
  const query = new URLSearchParams({
    client_id: config.client_id,
    response_type: "code",
    redirect_uri: config.redirect_uri,
    scope: "openid profile",
    state,
    nonce,
    code_challenge: challenge,
    code_challenge_method: "S256",
    // El token valdrá solo para la API de esta aplicación.
    resource: config.resource,
  });
  location.assign(`${metadata.authorization_endpoint}?${query}`);
}

async function finish(params) {
  const pending = JSON.parse(sessionStorage.getItem("pending") ?? "null");
  sessionStorage.removeItem("pending");
  history.replaceState(null, "", location.pathname);
  if (!pending || params.get("state") !== pending.state) throw new Error("El estado no coincide.");
  // RFC 9207: la respuesta dice quién la emite; debe ser KronIAM y no otro servidor.
  if (params.get("iss") !== metadata.issuer) throw new Error("El emisor no coincide.");
  if (params.has("error")) throw new Error(params.get("error"));
  const answer = await fetch(metadata.token_endpoint, {
    method: "POST",
    body: new URLSearchParams({
      grant_type: "authorization_code",
      client_id: config.client_id,
      code: params.get("code"),
      redirect_uri: config.redirect_uri,
      code_verifier: pending.verifier,
    }),
  });
  const tokens = await answer.json();
  if (!answer.ok) throw new Error(tokens.error);
  // Solo para mostrar el nombre: la página no confía en él. Quien decide es la API, que
  // valida el token de acceso en KronIAM.
  const payload = atob(tokens.id_token.split(".")[1].replaceAll("-", "+").replaceAll("_", "/"));
  const claims = JSON.parse(new TextDecoder().decode(Uint8Array.from(payload, (c) => c.charCodeAt(0))));
  if (claims.nonce !== pending.nonce) throw new Error("El nonce no coincide.");
  $("greeting").textContent = `Hola, ${claims.name || claims.sub}`;
  const api = await fetch(`${config.api_url}/me`, {
    headers: { Authorization: `Bearer ${tokens.access_token}` },
  });
  $("api").textContent = `API ${api.status}: ${await api.text()}`;
}

$("login").addEventListener("click", login);
const params = new URLSearchParams(location.search);
if (params.has("code") || params.has("error")) {
  finish(params).catch((error) => { $("status").textContent = `No se pudo entrar: ${error.message}`; });
} else {
  $("login").hidden = false;
}
