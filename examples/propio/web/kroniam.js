// Cliente de la API de KronIAM para una página en su mismo origen. Cópialo a tu proyecto.
// La sesión va en una cookie que este código no ve: no hay ningún token que guardar.

const BASE = "/api/v1/";
let csrf = "";
let askPassword = async () => null;

// Lo que responde la API cuando no puede: ``code`` para el programa, ``message`` para la persona.
export class Refused extends Error {
  constructor(status, answer) {
    super(answer?.detail ?? "No se pudo hacer. Prueba otra vez en un momento.");
    this.status = status;
    this.code = answer?.code ?? "unexpected";
    this.fields = answer?.fields ?? {};
  }
}

// ``ask`` pide la contraseña a la persona y devuelve ``{password, code}``, o ``null`` si no quiere.
export function whenConfirming(ask) {
  askPassword = ask;
}

export async function call(method, path, body, again = true) {
  if (method !== "GET" && !csrf) await call("GET", "auth/");
  const headers = {};
  if (method !== "GET") headers["X-CSRFToken"] = csrf;
  if (body) headers["Content-Type"] = "application/json";
  const response = await fetch(BASE + path, { method, headers, body: body && JSON.stringify(body) });
  const answer = await response.json().catch(() => null);
  // Cambia al entrar, al salir y al confirmar: vale siempre el último.
  if (answer?.csrf_token) csrf = answer.csrf_token;
  if (response.ok) return answer;
  if (again && answer?.code === "csrf_failed") {
    // Entró o salió en otra pestaña.
    csrf = "";
    return call(method, path, body, false);
  }
  if (again && answer?.code === "confirmation_required") {
    const given = await askPassword();
    if (given) {
      await call("POST", "auth/confirm/", given);
      return call(method, path, body, false);
    }
  }
  throw new Refused(response.status, answer);
}

// Una lista entera, venga o no por páginas.
export async function all(path) {
  const rows = [];
  for (let next = path; next; ) {
    const page = await call("GET", next);
    rows.push(...page.results);
    next = page.next?.replace(BASE, "");
  }
  return rows;
}
