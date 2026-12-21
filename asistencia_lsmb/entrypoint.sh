#!/bin/sh
set -e

# =============================================================
# Pasos comunes para desarrollo y producción
# =============================================================

if [ "${RUN_DJANGO_INIT:-1}" = "1" ]; then
  # Aplicamos las migraciones pendientes antes de levantar el servidor
  uv run manage.py migrate
  # Crea los niveles de Estado que falten (idempotente, no modifica los existentes)
  uv run manage.py sembrar_estados
  # Deja siempre lista la cuenta de administración del sistema (asistencia@lsmb.cl): activa y con todos los permisos.
  # Si falla, la aplicación arranca igual y el aviso queda en el log.
  uv run manage.py asegurar_admin_sistema || echo "ADVERTENCIA: no se pudo asegurar la cuenta de administración del sistema."
  # Crea el superusuario solo si no existe; si ya existe, continúa sin error
  uv run manage.py createsuperuser --noinput --username admin --email admin@gmail.com || true
fi

# =============================================================
# Si estamos en desarrollo, ejecuta runserver (con hot-reload)
# Si no, la app se ejecuta con gunicorn (simulando producción)
# =============================================================
if [ "$#" -gt 0 ]; then
  exec "$@"
else
  # Copia todos los archivos estáticos a STATIC_ROOT (staticfiles/)
  uv run manage.py collectstatic --noinput
  # Levanta gunicorn como proceso principal del contenedor
  exec uv run gunicorn --bind 0.0.0.0:${APP_PORT} project.wsgi:application
fi