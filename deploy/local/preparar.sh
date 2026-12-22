#!/bin/sh
# Se ejecuta dentro del contenedor; lo llaman kroniam.sh y kroniam.ps1.
# Por la salida estándar da solo app.env; los mensajes van por la de errores.
set -eu
umask 077
correo=${1:-}
trabajo=$(mktemp -d)
trap 'rm -rf "$trabajo"' EXIT

# Una contraseña al azar que nadie ve: el propietario fija la suya con el enlace del final.
python -c 'import secrets; print(secrets.token_urlsafe(32))' > "$trabajo/clave"
estado=0
kroniam create-owner --email "$correo" --password-file "$trabajo/clave" \
  > "$trabajo/salida" 2>&1 || estado=$?
rm "$trabajo/clave"
# 3: la instancia ya tenía propietario.
if [ "$estado" -ne 3 ]; then
  if [ "$estado" -ne 0 ]; then
    [ -n "$correo" ] || echo "La primera vez, indica el correo del propietario." >&2
    cat "$trabajo/salida" >&2
    exit 1
  fi
  cat "$trabajo/salida" >&2
fi

kroniam register-application /kit/app.toml > "$trabajo/registro"
grep -v '^Issuer: ' "$trabajo/registro" >&2

echo "# Lo escribe kroniam.sh o kroniam.ps1. Lleva secretos: no lo subas a Git."
echo "KRONIAM_ISSUER=$KRONIAM_PUBLIC_URL"
echo "KRONIAM_SERVER_URL=$KRONIAM_INTERNAL_URL"
sed -n 's/^Cliente \(.*\): client_id \(.*\)$/\1 \2/p' "$trabajo/registro" |
  while read -r nombre id; do
    prefijo=KRONIAM_$(printf %s "$nombre" | tr 'a-z-' 'A-Z_')
    echo "${prefijo}_CLIENT_ID=$id"
    if [ -f "/data/$nombre.secret" ]; then
      echo "${prefijo}_CLIENT_SECRET=$(cat "/data/$nombre.secret")"
    fi
  done

if [ "$estado" -eq 0 ]; then
  echo "Abre este enlace y elige tu contraseña:" >&2
  kroniam recover owner --email "$correo" >&2
fi
