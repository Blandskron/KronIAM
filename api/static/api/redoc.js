const docs = document.getElementById("docs");
const options = {
  // La búsqueda necesita un worker que la política de seguridad no permite.
  disableSearch: true,
  nonce: docs.dataset.nonce,
  requiredPropsFirst: true,
  // Quién puede, qué cambia y qué hay que confirmar en cada operación.
  showExtensions: ["x-kroniam"],
};
Redoc.init(docs.dataset.schema, options, docs);
