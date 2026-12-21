#!/bin/sh
set -e

echo "Aplicando migraciones..."
python manage.py migrate --noinput

if [ "${DJANGO_CREATE_SUPERUSER:-False}" = "True" ]; then
    echo "Preparando el superusuario educativo..."
    python manage.py create_educational_superuser
fi

exec "$@"
