// Sin preferencia guardada, sigue al sistema. Va en <head> para no parpadear.
const root = document.documentElement;
if (root.hasAttribute("data-theme-auto")) {
  const dark = matchMedia("(prefers-color-scheme: dark)");
  const apply = () => (root.dataset.theme = dark.matches ? "dark" : "light");
  apply();
  dark.addEventListener("change", apply);
}
