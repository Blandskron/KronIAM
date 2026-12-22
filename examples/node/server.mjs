// Aplicación Express de ejemplo que entra con KronIAM por OpenID Connect, con openid-client.
//
// Variables de entorno:
//   KRONIAM_ISSUER   La URL pública de KronIAM.
//   CLIENT_ID        El cliente web registrado en KronIAM.
//   CLIENT_SECRET    Su secreto.
//   APP_URL          La URL de esta aplicación, p. ej. http://localhost:8004.
//
// openid-client comprueba que el descubrimiento venga de la URL del emisor; por eso aquí no
// se lee por la dirección interna. Las sesiones viven en memoria: es un ejemplo.

import { randomBytes } from "node:crypto";
import express from "express";
import * as client from "openid-client";

const issuer = new URL(process.env.KRONIAM_ISSUER);
const appUrl = process.env.APP_URL.replace(/\/$/, "");
const redirectUri = `${appUrl}/callback`;
// http solo se admite para probar en la propia máquina.
const local = issuer.protocol === "http:" && ["localhost", "127.0.0.1", "[::1]"].includes(issuer.hostname);
const config = await client.discovery(
  issuer,
  process.env.CLIENT_ID,
  process.env.CLIENT_SECRET,
  undefined,
  local ? { execute: [client.allowInsecureRequests] } : undefined,
);

const sessions = new Map();
const escape = (text) => text.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const page = (body) => `<!DOCTYPE html><title>Ejemplo Node</title><main>${body}</main>`;

function cookie(request) {
  return /(?:^|;\s*)sid=([\w-]+)/.exec(request.headers.cookie ?? "")?.[1];
}

function session(request, response) {
  const id = cookie(request);
  return id && sessions.has(id) ? sessions.get(id) : start(response, {});
}

// Una sesión nueva al entrar: quien conociera la anterior no hereda la identidad.
function start(response, data) {
  const id = randomBytes(32).toString("base64url");
  sessions.set(id, data);
  const secure = appUrl.startsWith("https://") ? "; Secure" : "";
  response.setHeader("Set-Cookie", `sid=${id}; HttpOnly; SameSite=Lax; Path=/${secure}`);
  return data;
}

const app = express();

app.get("/", (request, response) => {
  const { user } = session(request, response);
  if (!user) return response.send(page('<h1>Ejemplo Node</h1><p><a href="/login">Entrar con KronIAM</a></p>'));
  response.send(page(`<h1 id="greeting">Hola, ${escape(user.name || user.sub)}</h1>`));
});

app.get("/login", async (request, response) => {
  const pending = {
    verifier: client.randomPKCECodeVerifier(),
    state: client.randomState(),
    nonce: client.randomNonce(),
  };
  session(request, response).pending = pending;
  const url = client.buildAuthorizationUrl(config, {
    redirect_uri: redirectUri,
    scope: "openid profile email",
    code_challenge: await client.calculatePKCECodeChallenge(pending.verifier),
    code_challenge_method: "S256",
    state: pending.state,
    nonce: pending.nonce,
  });
  response.redirect(url.href);
});

app.get("/callback", async (request, response) => {
  const current = session(request, response);
  const { pending } = current;
  delete current.pending;
  if (!pending) return response.status(400).send(page("<p>No hay un inicio de sesión en curso.</p>"));
  try {
    // Comprueba estado, emisor (RFC 9207), PKCE, nonce, audiencia y firma del ID Token.
    const tokens = await client.authorizationCodeGrant(config, new URL(request.originalUrl, appUrl), {
      pkceCodeVerifier: pending.verifier,
      expectedState: pending.state,
      expectedNonce: pending.nonce,
      idTokenExpected: true,
    });
    const claims = tokens.claims();
    sessions.delete(cookie(request));
    start(response, { user: { sub: claims.sub, name: claims.name ?? "" } });
    response.redirect("/");
  } catch (error) {
    response.status(400).send(page(`<p>No se pudo entrar: ${escape(String(error.message))}</p>`));
  }
});

const port = Number(new URL(appUrl).port || 80);
app.listen(port, "127.0.0.1", () => console.log(`Ejemplo Node en ${appUrl}`));
