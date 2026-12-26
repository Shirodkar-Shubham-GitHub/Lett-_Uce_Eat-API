#!/bin/sh
set -e

echo "==> Running Lett'uce Eat backend entrypoint..."

# Apply database migrations
echo "==> Applying database migrations..."
python manage.py migrate --noinput

# Collect static files
echo "==> Collecting static assets..."
python manage.py collectstatic --noinput --clear || true

exec "$@"
