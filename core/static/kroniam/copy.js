// Botones «Copiar». Sin guion no aparecen y el texto se sigue pudiendo seleccionar.
for (const button of document.querySelectorAll("[data-copy]")) {
  button.hidden = false;
  button.addEventListener("click", async () => {
    const text = document.getElementById(button.dataset.copy).textContent.trim();
    try {
      await navigator.clipboard.writeText(text);
      button.textContent = "Copiado";
    } catch {
      button.textContent = "Selecciónalo y cópialo";
    }
  });
}
