// Pide al dispositivo que cree o use una passkey y envía su respuesta con el formulario.
const decode = (text) =>
  Uint8Array.from(atob(text.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));
const encode = (buffer) =>
  btoa(String.fromCharCode(...new Uint8Array(buffer)))
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/, "");

async function ask(kind, options) {
  options.challenge = decode(options.challenge);
  if (options.user) options.user.id = decode(options.user.id);
  for (const list of [options.excludeCredentials, options.allowCredentials])
    for (const item of list ?? []) item.id = decode(item.id);
  const found = await navigator.credentials[kind]({ publicKey: options });
  const response = { clientDataJSON: encode(found.response.clientDataJSON) };
  for (const name of ["attestationObject", "authenticatorData", "signature", "userHandle"])
    if (found.response[name]) response[name] = encode(found.response[name]);
  return {
    id: found.id,
    rawId: encode(found.rawId),
    type: found.type,
    response,
    clientExtensionResults: found.getClientExtensionResults(),
  };
}

for (const place of document.querySelectorAll("[data-passkey]")) {
  const form = place.closest("form");
  const field = form.elements.namedItem("credential");
  // Sin soporte, el formulario se envía vacío y la página explica por qué no puede ser.
  if (!window.PublicKeyCredential) continue;
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const message = document.querySelector("[data-passkey-error]");
    message.textContent = "";
    try {
      const answer = await ask(place.dataset.passkey, JSON.parse(place.dataset.options));
      field.value = JSON.stringify(answer);
    } catch (error) {
      message.textContent =
        error.name === "InvalidStateError"
          ? "Este dispositivo ya tiene una passkey de tu cuenta."
          : "No se ha completado. Vuelve a probar.";
      return;
    }
    form.submit();
  });
}
