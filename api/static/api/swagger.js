SwaggerUIBundle({
  url: document.getElementById("docs").dataset.schema,
  domNode: document.getElementById("docs"),
  presets: [SwaggerUIBundle.presets.apis],
  // Sin él, Swagger UI enviaría la dirección del esquema a un servicio externo.
  validatorUrl: null,
});
