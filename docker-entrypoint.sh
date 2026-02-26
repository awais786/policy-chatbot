#!/bin/bash
# Docker entrypoint script for Policy Chatbot

set -e

echo "🚀 Starting Policy Chatbot..."

# Wait for PostgreSQL to be ready
echo "⏳ Waiting for PostgreSQL..."
while ! nc -z ${DB_HOST:-postgres} ${DB_PORT:-5432}; do
  sleep 1
done
echo "✅ PostgreSQL is ready!"

# Wait for Redis to be ready (if not in eager mode)
if [ "${CELERY_TASK_ALWAYS_EAGER}" != "True" ]; then
    echo "⏳ Waiting for Redis..."
    while ! nc -z ${REDIS_HOST:-redis} 6379; do
      sleep 1
    done
    echo "✅ Redis is ready!"
fi

# Enable pgvector extension (required before migrations)
echo "🔧 Enabling pgvector extension..."
PGPASSWORD=${DB_PASSWORD:-postgres} psql -h ${DB_HOST:-postgres} -U ${DB_USER:-postgres} -d ${DB_NAME:-chatbot_db} -c "CREATE EXTENSION IF NOT EXISTS vector;" 2>/dev/null || true

# Run migrations
echo "🔄 Running database migrations..."
python manage.py migrate --noinput

# Create superuser if it doesn't exist (for first-time setup), gated by env flag
if [ "${DJANGO_SUPERUSER_CREATE}" = "true" ]; then
    echo "🔑 Ensuring Django superuser exists (DJANGO_SUPERUSER_CREATE=true)..."
    python manage.py shell << EOF
import os
from django.contrib.auth import get_user_model
username = os.environ.get("DJANGO_SUPERUSER_USERNAME")
email = os.environ.get("DJANGO_SUPERUSER_EMAIL")
password = os.environ.get("DJANGO_SUPERUSER_PASSWORD")
if not username or not email or not password:
    print("⚠️  DJANGO_SUPERUSER_USERNAME, DJANGO_SUPERUSER_EMAIL, and DJANGO_SUPERUSER_PASSWORD must be set to create a superuser. Skipping superuser creation.")
else:
    User = get_user_model()
    if not User.objects.filter(username=username).exists():
        User.objects.create_superuser(username=username, email=email, password=password)
        print(f"✅ Superuser created: {username}")
    else:
        print(f"ℹ️  Superuser already exists: {username}")
EOF
else
    echo "ℹ️  Skipping Django superuser creation (DJANGO_SUPERUSER_CREATE is not 'true')."
fi

## Collect static files
#echo "📦 Collecting static files..."
#python manage.py collectstatic --noinput --clear || true

echo "✅ Setup complete!"
echo ""
echo "📍 Access points:"
echo "   Admin: http://localhost:8000/admin/"
echo "   API: http://localhost:8000/api/v1/"
echo "   Swagger: http://localhost:8000/api/schema/swagger/"
echo ""

# Execute the main command
exec "$@"

