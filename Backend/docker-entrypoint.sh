#!/bin/sh
set -e

# Workers set RUN_MIGRATIONS=False so only one container migrates the database.
if [ "${RUN_MIGRATIONS:-True}" = "True" ]; then
  echo "Running database migrations..."
  python manage.py migrate --noinput

  echo "Collecting static files..."
  python manage.py collectstatic --noinput --clear
fi

echo "Starting application..."
exec "$@"
