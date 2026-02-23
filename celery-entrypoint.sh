#!/bin/bash
set -e

echo "⏳ Waiting for PostgreSQL..."
MAX=30; R=0
while ! nc -z ${DB_HOST:-postgres} ${DB_PORT:-5432}; do
  R=$((R+1)); [ $R -ge $MAX ] && echo "❌ Timeout" && exit 1; sleep 1
done

echo "⏳ Waiting for Redis..."
R=0
while ! nc -z ${REDIS_HOST:-redis} 6379; do
  R=$((R+1)); [ $R -ge $MAX ] && echo "❌ Timeout" && exit 1; sleep 1
done

exec "$@"
