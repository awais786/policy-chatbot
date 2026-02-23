#!/bin/bash
# Docker Setup Script for Policy Chatbot
# Run this after: docker-compose up -d

set -e

echo "🐳 Policy Chatbot - Docker Setup"
echo "================================="
echo ""

# Check if Docker is running
if ! docker info > /dev/null 2>&1; then
    echo "❌ Docker is not running. Please start Docker Desktop."
    exit 1
fi

echo "✅ Docker is running"
echo ""

# Check if services are running
echo "📊 Checking Docker services..."
if ! docker-compose ps | grep -q "Up"; then
    echo "⚠️  Services not running. Starting services..."
    docker-compose up -d
    echo "⏳ Waiting for services to start (60 seconds)..."
    sleep 60
else
    echo "✅ Services are running"
fi

echo ""
echo "🔍 Service Status:"
docker-compose ps
echo ""

# Wait for PostgreSQL
echo "⏳ Waiting for PostgreSQL to be ready..."
timeout=30
counter=0
while ! docker-compose exec -T postgres pg_isready -U postgres > /dev/null 2>&1; do
    sleep 2
    counter=$((counter + 1))
    if [ $counter -gt $timeout ]; then
        echo "❌ PostgreSQL failed to start in time"
        exit 1
    fi
done
echo "✅ PostgreSQL is ready"

# Ensure pgvector extension
echo "🔧 Ensuring pgvector extension..."
docker-compose exec -T postgres psql -U postgres -d chatbot_db -c "CREATE EXTENSION IF NOT EXISTS vector;" > /dev/null 2>&1 || true
echo "✅ pgvector extension ready"

# Run migrations
echo "🔄 Running database migrations..."
docker-compose exec -T web python manage.py migrate --noinput

# Create test organization
echo "🏢 Setting up test organization..."
ORG_INFO=$(docker-compose exec -T web python manage.py shell << 'EOF'
from apps.core.models import Organization, User

# Create or get organization
org, created = Organization.objects.get_or_create(
    name="TestOrg",
    defaults={"slug": "testorg"}
)

# Create superuser if doesn't exist
user, user_created = User.objects.get_or_create(
    username="admin",
    defaults={
        "email": "admin@example.com",
        "is_staff": True,
        "is_superuser": True,
        "organization": org
    }
)
if user_created:
    user.set_password("admin123")
    user.save()
    print(f"✅ Superuser created: admin/admin123")
else:
    print(f"ℹ️  Superuser already exists")

print(f"\n📋 Organization Details:")
print(f"   Name: {org.name}")
print(f"   ID: {org.id}")
print(f"   API Key: {org.api_key}")
print(f"\n🔑 For API calls, use:")
print(f"   X-API-Key: {org.name}")
print(f"   OR")
print(f"   X-API-Key: {org.id}")
EOF
)

echo "$ORG_INFO"

# Check Ollama
echo ""
echo "🤖 Checking Ollama status..."
if curl -s http://localhost:11434/api/tags > /dev/null 2>&1; then
    echo "✅ Ollama is responding"

    # Check if mistral model is available
    if docker-compose exec ollama ollama list | grep -q "mistral"; then
        echo "✅ Mistral model is available"
    else
        echo "📥 Pulling mistral model (this may take a few minutes)..."
        docker-compose exec ollama ollama pull mistral
        echo "✅ Mistral model pulled"
    fi
else
    echo "⚠️  Ollama not responding yet. Run: docker-compose exec ollama ollama pull mistral"
fi

echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "✅ Docker setup complete!"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo ""
echo "📍 Access Points:"
echo "   🌐 Admin Panel:  http://localhost:8000/admin/"
echo "   🔑 Credentials:  admin/admin123"
echo "   📡 API Base:     http://localhost:8000/api/v1/"
echo "   📚 Swagger UI:   http://localhost:8000/api/schema/swagger/"
echo "   📖 ReDoc:        http://localhost:8000/api/schema/redoc/"
echo ""
echo "🔐 API Authentication:"
echo "   Use header: X-API-Key: TestOrg"
echo ""
echo "📝 Next Steps:"
echo "   1. Open admin panel and upload a PDF document"
echo "   2. Wait for processing (check status in admin)"
echo "   3. Test search:"
echo "      curl -X POST http://localhost:8000/api/v1/chat/search/ \\"
echo "        -H 'X-API-Key: TestOrg' \\"
echo "        -H 'Content-Type: application/json' \\"
echo "        -d '{\"query\": \"your search term\"}'"
echo ""
echo "   4. Test chat:"
echo "      curl -X POST http://localhost:8000/api/v1/chat/ \\"
echo "        -H 'X-API-Key: TestOrg' \\"
echo "        -H 'Content-Type: application/json' \\"
echo "        -d '{\"message\": \"Hello!\", \"session_id\": \"test-123\"}'"
echo ""
echo "🛠️  Useful Commands:"
echo "   View logs:        docker-compose logs -f"
echo "   Stop services:    docker-compose down"
echo "   Restart:          docker-compose restart"
echo "   Django shell:     docker-compose exec web python manage.py shell"
echo ""
echo "📚 Documentation:"
echo "   Docker Guide:     DOCKER_GUIDE.md"
echo "   Project Guide:    PROJECT_GUIDE.md"
echo "   Configuration:    CONFIGURATION_CHECKLIST.md"
echo ""

