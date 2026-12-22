// El tema elegido o, sin elección, el del sistema. Va en <head> para no parpadear.
// La elección está en una cookie que el guion no puede leer: la trae su etiqueta. Lo usan
// también Django Admin, que mira data-theme, y Swagger UI, que mira la clase dark-mode.
const root = document.documentElement;
const chosen = document.currentScript.dataset.theme;
const dark = matchMedia("(prefers-color-scheme: dark)");
const apply = () => {
  root.dataset.theme = chosen || (dark.matches ? "dark" : "light");
  root.classList.toggle("dark-mode", root.dataset.theme === "dark");
};
apply();
dark.addEventListener("change", apply);
