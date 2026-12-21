#!/bin/sh
# Copyright (c) 2025 Blandskron SpA
# SPDX-License-Identifier: MIT

# ===========================================
# Entrypoint del microservicio Auth
# ===========================================
# Tareas al arrancar el contenedor:
#   1. Esperar a que la base de datos esté disponible.
#   2. Ejecutar migraciones (todas las apps del microservicio).
#   3. Recolectar archivos estáticos.
#   4. Crear superusuario inicial si no existe.
#   5. Iniciar servidor Gunicorn.
# ===========================================

set -e

echo "Esperando a que la base de datos esté lista..."
# Espera a que PostgreSQL esté disponible en la red Docker
until nc -z "$POSTGRES_HOST" "$POSTGRES_PORT"; do
  echo "Esperando conexión a Postgres en $POSTGRES_HOST:$POSTGRES_PORT..."
  sleep 2
done

echo "Ejecutando migraciones..."
python manage.py migrate --noinput

echo "Recolectando archivos estáticos..."
python manage.py collectstatic --noinput

# Generar par de claves RSA para JWT RS256 si no existen (entorno local/sandbox)
if [ ! -f /app/keys/jwt_private.pem ] || [ ! -f /app/keys/jwt_public.pem ]; then
  echo "Generando par de claves RSA JWT RS256 en /app/keys/..."
  mkdir -p /app/keys
  python -c "
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
open('/app/keys/jwt_private.pem', 'wb').write(priv.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
open('/app/keys/jwt_public.pem', 'wb').write(priv.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
"
  chmod 600 /app/keys/jwt_private.pem
  chmod 644 /app/keys/jwt_public.pem
fi

# Crear o asegurar superusuario inicial y grupo admin
echo "Asegurando superusuario inicial y grupo admin..."
python manage.py ensure_superuser

echo "Iniciando servidor Gunicorn..."
exec gunicorn authproject.wsgi:application --bind 0.0.0.0:8000 --workers 4
