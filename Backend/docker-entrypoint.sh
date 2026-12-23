#!/bin/sh
set -e

# Workers set RUN_MIGRATIONS=False so only one container migrates the database.
if [ "${RUN_MIGRATIONS:-True}" = "True" ]; then
  echo "Running database migrations..."
  # Migrations need the table owner; the app itself runs as a restricted role.
  DATABASE_URL="${MIGRATION_DATABASE_URL:-$DATABASE_URL}" python manage.py migrate --noinput

  echo "Collecting static files..."
  python manage.py collectstatic --noinput --clear
fi

# The application must not hold the owner's credentials.
unset MIGRATION_DATABASE_URL

echo "Starting application..."
exec "$@"
