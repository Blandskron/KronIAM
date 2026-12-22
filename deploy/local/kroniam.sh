#!/bin/sh
# Arranca KronIAM, crea a su propietario, registra tu aplicación y escribe app.env.
#   sh kroniam.sh tu@correo.org    la primera vez
#   sh kroniam.sh                  después; repetirlo no duplica nada
set -eu
cd "$(dirname "$0")"
# Git Bash en Windows cambiaría las rutas del contenedor.
export MSYS_NO_PATHCONV=1
umask 077

docker compose up --detach --wait
trap 'rm -f app.env.nuevo' EXIT
docker compose exec -T kroniam sh /kit/preparar.sh "${1:-}" > app.env.nuevo
mv app.env.nuevo app.env
echo "Listo: kroniam/app.env."
