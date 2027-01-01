const docs = document.getElementById("docs");
SwaggerUIBundle({
  url: docs.dataset.schema,
  domNode: docs,
  presets: [SwaggerUIBundle.presets.apis],
  // Sin él, Swagger UI enviaría la dirección del esquema a un servicio externo.
  validatorUrl: null,
  // Son muchas: se empieza por las secciones, con un filtro y un enlace para cada operación.
  docExpansion: "none",
  defaultModelsExpandDepth: 0,
  filter: true,
  deepLinking: true,
  displayOperationId: true,
  displayRequestDuration: true,
  // Muestra ``x-kroniam``: quién puede, qué cambia y qué hay que confirmar.
  showExtensions: true,
  // «Try it out» usa la sesión de este navegador, así que un envío necesita su token, que
  // cambia al entrar y al salir.
  requestInterceptor: async (request) => {
    const { origin, pathname } = new URL(request.url, location.href);
    const reads = ["GET", "HEAD"].includes((request.method ?? "GET").toUpperCase());
    if (!reads && origin === location.origin && pathname.startsWith("/api/")) {
      const access = await fetch(docs.dataset.access).then((response) => response.json());
      request.headers["X-CSRFToken"] = access.csrf_token;
    }
    return request;
  },
});
