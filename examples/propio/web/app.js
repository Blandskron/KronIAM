// Un front entero sobre la API de KronIAM: entrar, recuperar la cuenta y administrar.
// No decide nada: enseña u oculta. Quien decide qué puede cada persona es siempre la API.

import { all, call, Refused, whenConfirming } from "./kroniam.js";

const $ = (id) => document.getElementById(id);
const say = (text) => { $("status").textContent = text; };
const e = encodeURIComponent;
// Las direcciones que KronIAM pone en sus correos y enlaces, con lo que hace cada una.
const LINKS = {
  signup: { title: "Crear tu cuenta", path: "auth/signup/finish/", name: true },
  recover: { title: "Elegir tu contraseña", path: "auth/password/" },
  invitation: { title: "Aceptar la invitación", path: "auth/invitation/signup/", name: true },
};
// Por qué no se pudo entrar con Google u otro proveedor: vuelve en la dirección.
const BACK = {
  cancelled: "No terminaste de entrar.",
  not_linked: "Esa cuenta no está vinculada a ninguna de aquí. Entra con tu contraseña.",
};
let organization = "";
let me = null;

function show(title, ...sections) {
  for (const section of document.querySelectorAll("main > section")) {
    section.hidden = !sections.includes(section.id);
  }
  $("title").textContent = title;
}

function list(id, rows) {
  $(id).replaceChildren(...rows.map((text) => Object.assign(document.createElement("li"), { textContent: text })));
}

function options(name, rows) {
  for (const select of document.querySelectorAll(`[data-list="${name}"]`)) {
    const chosen = select.value;
    select.replaceChildren(...rows.map(([value, text]) => new Option(text, value, false, value === chosen)));
  }
}

function explain(error) {
  if (!(error instanceof Refused)) throw error;
  const fields = Object.values(error.fields).flat();
  say([error.message, ...fields].join(" "));
}

// Enlaza un formulario con lo que hace. Un botón no se puede pulsar dos veces a la vez.
function on(name, action) {
  const form = document.forms[name];
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const data = new FormData(form);
    say("");
    event.submitter.disabled = true;
    try {
      await action(Object.fromEntries(data), data);
      form.reset();
    } catch (error) {
      explain(error);
    } finally {
      event.submitter.disabled = false;
    }
  });
}

// Entrar

async function enter(access) {
  const { status, methods, providers, password_token: token } = access;
  if (status === "authenticated") return home();
  if (status === "second_factor_required") return show("Segundo factor", "factor");
  if (status === "second_factor_setup_required") return setup();
  if (status === "new_password_required") return openLink("recover", token);
  $("providers").replaceChildren(...providers.map(({ code, name }) => {
    const button = Object.assign(document.createElement("button"), { textContent: `Entrar con ${name}` });
    button.addEventListener("click", () => goTo(`auth/providers/${code}/`).catch(explain));
    return button;
  }));
  document.forms.signup.hidden = !methods.signup;
  document.forms.recovery.hidden = !methods.recovery;
  show("Entrar", "enter");
}

async function goTo(path) {
  const { url } = await call("POST", path, { return_to: "/" });
  location.assign(url);
}

on("login", async (data) => enter(await call("POST", "auth/login/", data)));
on("factor", async (data) => enter(await call("POST", "auth/second-factor/", data)));
for (const name of ["signup", "recovery"]) {
  on(name, async (data) => {
    await call("POST", `auth/${name}/`, data);
    // La respuesta es la misma haya o no cuenta: no lo digas tú tampoco.
    say("Si se puede, te hemos enviado un correo con un enlace.");
  });
}

async function setup() {
  const { image, secret } = await call("POST", "me/second-factor/setup/");
  $("qr").src = image;
  $("secret").textContent = secret;
  show("Activar el segundo factor", "setup");
}

on("enable", async (data) => {
  const { recovery_codes: codes } = await call("POST", "me/second-factor/enable/", data);
  await home();
  say(`Guarda estos códigos por si pierdes el teléfono: ${codes.join(" ")}`);
});

whenConfirming(() => new Promise((resolve) => {
  const dialog = $("confirm");
  dialog.returnValue = "";
  dialog.addEventListener("close", () => {
    const { password, code } = Object.fromEntries(new FormData(document.forms.confirm));
    document.forms.confirm.reset();
    resolve(dialog.returnValue ? { password, ...(code && { code }) } : null);
  }, { once: true });
  dialog.showModal();
}));

// Enlaces de los correos

let link = null;

async function openLink(kind, token) {
  link = { ...LINKS[kind], token };
  // Que el secreto no quede en la barra ni en el historial.
  history.replaceState(null, "", "/");
  let joining = false;
  if (kind === "invitation") {
    const { organization: invites, has_account } = await call("POST", "auth/invitation/", { token });
    $("link-text").textContent = `Te invitan a ${invites.name}.`;
    joining = has_account;
    if (joining && !(await signedIn())) say("Ya tienes cuenta: entra y abre otra vez el enlace.");
  }
  $("link-name").hidden = !link.name;
  document.forms.link.hidden = joining;
  $("accept").hidden = !joining;
  show(link.title, "link");
}

on("link", async ({ password, display_name: name }) => {
  await call("POST", link.path, { token: link.token, password, ...(link.name && { display_name: name }) });
  await enter(await call("GET", "auth/"));
  say("Hecho. Ya puedes entrar con tu contraseña.");
});

$("accept").addEventListener("click", async () => {
  try {
    await call("POST", "auth/invitation/accept/", { token: link.token });
    await home();
  } catch (error) {
    explain(error);
  }
});

const signedIn = async () => (await call("GET", "auth/")).status === "authenticated";

// La cuenta

async function home() {
  me = await call("GET", "me/");
  const mine = await all("organizations/");
  $("protect").hidden = me.second_factor;
  show(`Hola, ${me.display_name || me.email}`, "home", ...(mine.length ? ["admin"] : []));
  $("title").focus();
  if (mine.length) {
    $("organization").replaceChildren(...mine.map(({ id, name }) => new Option(name, id)));
    await choose();
  }
}

$("protect").addEventListener("click", () => setup().catch(explain));
$("leave").addEventListener("click", async () => enter(await call("POST", "auth/logout/")));

on("can", async ({ application }) => {
  const found = await call("GET", `me/access/?application=${e(application)}`);
  list("can", found.permissions.length ? found.permissions : ["Nada"]);
});

// Administrar. Cada cambio vuelve a leer lo que se ve.

const inOrganization = (path) => `organizations/${organization}/${path}`;
const inApplication = (path) => inOrganization(`applications/${$("application").value}/${path}`);

async function choose() {
  organization = $("organization").value;
  $("invited").hidden = true;
  await refresh();
}

async function refresh() {
  const [members, groups, applications] = await Promise.all(
    ["members/", "groups/", "applications/"].map((path) => all(inOrganization(path))),
  );
  list("members", members.map((row) => `${row.name || row.email} · ${row.status}`));
  options("members", members.map((row) => [row.sub, row.email]));
  list("groups", groups.map((row) => row.name));
  options("groups", groups.map((row) => [row.id, row.name]));
  options("applications", applications.filter((row) => row.owned).map((row) => [row.id, row.name]));
  await refreshApplication();
}

async function refreshApplication() {
  const chosen = $("application").value;
  const [permissions, roles] = chosen
    ? await Promise.all([all(inApplication("permissions/")), all(inApplication("roles/"))])
    : [[], []];
  options("permissions", permissions.map((row) => [row.code, row.code]));
  list("roles", roles.map((row) => `${row.name}: ${row.permissions.join(", ") || "sin permisos"}`));
  options("roles", roles.map((row) => [row.code, row.name]));
}

$("organization").addEventListener("change", () => choose().catch(explain));
$("application").addEventListener("change", () => refreshApplication().catch(explain));

on("member", async (data) => {
  const { link: sent } = await call("POST", inOrganization("members/"), data);
  $("invitation").textContent = sent?.url ?? "";
  $("invited").hidden = !sent;
  await refresh();
});
on("group", async (data) => {
  await call("POST", inOrganization("groups/"), data);
  await refresh();
});
on("join", async ({ person, group }) => {
  await call("PUT", inOrganization(`groups/${group}/members/${person}/`));
  say("Ya está en el grupo.");
});
on("application", async (data) => {
  const { id } = await call("POST", inOrganization("applications/"), data);
  await refresh();
  $("application").value = id;
  await refreshApplication();
});
on("permission", async (data) => {
  await call("POST", inApplication("permissions/"), data);
  await refreshApplication();
});
on("role", async ({ code, name }, data) => {
  await call("POST", inApplication("roles/"), { code, name, permissions: data.getAll("permissions") });
  await refreshApplication();
});
on("grant", async ({ role, group }) => {
  await call("PUT", inApplication(`groups/${group}/roles/${e(role)}/`));
  say("Rol concedido al grupo.");
});

// Empezar

const [, kind, token] = location.pathname.split("/");
const failed = new URLSearchParams(location.search).get("error");
try {
  if (token && kind in LINKS) await openLink(kind, token);
  else await enter(await call("GET", "auth/"));
  if (failed) {
    history.replaceState(null, "", "/");
    say(BACK[failed] ?? "No se ha podido entrar con ese proveedor.");
  }
} catch (error) {
  show("Mi front", "enter");
  explain(error);
}
