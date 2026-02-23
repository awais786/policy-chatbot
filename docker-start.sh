#!/bin/bash
# Quick Start Script for Policy Chatbot with Docker

echo "🐳 Policy Chatbot - Quick Start"
echo "==============================="
echo ""

# Check Docker
if ! docker info > /dev/null 2>&1; then
    echo "❌ Docker is not running!"
    echo "   Please start Docker Desktop and try again."
    exit 1
fi

echo "✅ Docker is running"
echo ""

# Check if .env exists
if [ ! -f .env ]; then
    echo "📋 Creating .env file from template..."
    cp .env.example .env
    echo "✅ .env file created"
    echo "   You can edit .env to customize configuration"
else
    echo "✅ .env file exists"
fi

echo ""
echo "🚀 Starting Docker services..."
echo "   This will start:"
echo "   • PostgreSQL with pgvector"
echo "   • Redis cache"
echo "   • Ollama LLM server"
echo "   • Django web server"
echo "   • Celery worker"
echo ""

# Start services
docker-compose up -d

echo ""
echo "⏳ Waiting for services to initialize..."
echo "   (This may take 30-60 seconds on first run)"

# Wait for health checks
sleep 10

# Check PostgreSQL
echo -n "   Checking PostgreSQL... "
timeout=30
counter=0
until docker-compose exec -T postgres pg_isready -U postgres > /dev/null 2>&1; do
    sleep 2
    counter=$((counter + 1))
    if [ $counter -gt $timeout ]; then
        echo "❌ Failed"
        echo ""
        echo "PostgreSQL is not ready. Check logs:"
        echo "   docker-compose logs postgres"
        exit 1
    fi
done
echo "✅ Ready"

# Check Web
echo -n "   Checking Django... "
sleep 5
if curl -s http://localhost:8000/api/v1/chat/health/ > /dev/null 2>&1; then
    echo "✅ Ready"
else
    echo "⏳ Starting..."
    sleep 10
fi

echo ""
echo "🎉 Services started successfully!"
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "📍 Access Points:"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo ""
echo "   🌐 Admin Panel:  http://localhost:8000/admin/"
echo "   🔑 Credentials:  admin/admin123 (auto-created)"
echo ""
echo "   📡 API Base:     http://localhost:8000/api/v1/"
echo "   📚 Swagger UI:   http://localhost:8000/api/schema/swagger/"
echo "   📖 ReDoc:        http://localhost:8000/api/schema/redoc/"
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "🏁 Next Steps:"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo ""
echo "1. Run the setup script to create test organization:"
echo "   ./setup-docker.sh"
echo ""
echo "2. Or manually create organization:"
echo "   docker-compose exec web python manage.py shell"
echo ""
echo "3. Upload a PDF document via admin panel"
echo ""
echo "4. Test the API:"
echo "   curl -X POST http://localhost:8000/api/v1/chat/ \\"
echo "     -H 'X-API-Key: TestOrg' \\"
echo "     -H 'Content-Type: application/json' \\"
echo "     -d '{\"message\": \"Hello!\", \"session_id\": \"test\"}'"
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "🛠️  Useful Commands:"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo ""
echo "   View logs:       docker-compose logs -f"
echo "   Stop services:   docker-compose down"
echo "   Restart:         docker-compose restart"
echo "   Django shell:    docker-compose exec web python manage.py shell"
echo ""
echo "📚 Documentation: See DOCKER_GUIDE.md"
echo ""

