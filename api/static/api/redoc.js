const docs = document.getElementById("docs");
// La búsqueda necesita un worker que la política de seguridad no permite.
Redoc.init(docs.dataset.schema, { disableSearch: true, nonce: docs.dataset.nonce }, docs);
