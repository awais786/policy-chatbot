"""
Docker-specific settings for policy-chatbot project.

This settings file is designed to work with Docker Compose environments
where configuration is provided via environment variables.
"""

import os
from .base import *  # noqa: F401, F403

DEBUG = os.environ.get('DEBUG', 'False').lower() in ('1', 'true', 'yes', 'on')

ALLOWED_HOSTS = [h.strip() for h in os.environ.get('ALLOWED_HOSTS', '*').split(',') if h.strip()]
if not ALLOWED_HOSTS:
    ALLOWED_HOSTS = ['*']

# ---------------------------------------------------------------------------
# Database — PostgreSQL with pgvector (from environment)
# ---------------------------------------------------------------------------

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': os.environ.get('DB_NAME', 'chatbot_db'),
        'USER': os.environ.get('DB_USER', 'postgres'),
        'PASSWORD': os.environ.get('DB_PASSWORD', 'postgres'),
        'HOST': os.environ.get('DB_HOST', 'postgres'),
        'PORT': os.environ.get('DB_PORT', '5432'),
        'OPTIONS': {
            'options': '-c search_path=public',
        },
    }
}

# ---------------------------------------------------------------------------
# Cache — Redis (from environment)
# ---------------------------------------------------------------------------

CACHES = {
    'default': {
        'BACKEND': 'django_redis.cache.RedisCache',
        'LOCATION': os.environ.get('REDIS_URL', 'redis://redis:6379/1'),
        'OPTIONS': {
            'CLIENT_CLASS': 'django_redis.client.DefaultClient',
        },
    }
}

# ---------------------------------------------------------------------------
# Celery Configuration (from environment)
# ---------------------------------------------------------------------------

# Check if we should run tasks synchronously (for simple dev setup)
CELERY_TASK_ALWAYS_EAGER = os.environ.get(
    'CELERY_TASK_ALWAYS_EAGER', 'False'
).lower() in ('1', 'true', 'yes', 'on')

if CELERY_TASK_ALWAYS_EAGER:
    CELERY_TASK_EAGER_PROPAGATES = True
else:
    CELERY_BROKER_URL = os.environ.get('CELERY_BROKER_URL', 'redis://redis:6379/0')
    CELERY_RESULT_BACKEND = os.environ.get('CELERY_RESULT_BACKEND', 'redis://redis:6379/0')

# ---------------------------------------------------------------------------
# File Storage
# ---------------------------------------------------------------------------

# Use local storage in Docker unless S3 is configured
if os.environ.get('AWS_STORAGE_BUCKET_NAME'):
    DEFAULT_FILE_STORAGE = 'storages.backends.s3boto3.S3Boto3Storage'
else:
    DEFAULT_FILE_STORAGE = 'django.core.files.storage.FileSystemStorage'
    MEDIA_URL = '/media/'
    MEDIA_ROOT = BASE_DIR / 'media'  # noqa: F405
    os.makedirs(str(MEDIA_ROOT), exist_ok=True)

# ---------------------------------------------------------------------------
# Embedding Configuration (from environment)
# ---------------------------------------------------------------------------

EMBEDDING_PROVIDER = os.environ.get('EMBEDDING_PROVIDER', 'huggingface')
EMBEDDING_MODEL = os.environ.get('EMBEDDING_MODEL', 'sentence-transformers/all-MiniLM-L6-v2')
EMBEDDING_DIMENSIONS = int(os.environ.get('EMBEDDING_DIMENSIONS', '384'))

# Ollama settings
OLLAMA_BASE_URL = os.environ.get('OLLAMA_BASE_URL', 'http://host.docker.internal:11434')
OLLAMA_EMBEDDING_MODEL = os.environ.get('OLLAMA_EMBEDDING_MODEL', 'nomic-embed-text')

# ---------------------------------------------------------------------------
# Chatbot Configuration (from environment)
# ---------------------------------------------------------------------------

CHATBOT_LLM_PROVIDER = os.environ.get('CHATBOT_LLM_PROVIDER', 'ollama')
CHATBOT_LLM_MODEL = os.environ.get('CHATBOT_LLM_MODEL', 'mistral')

CHATBOT_ENABLE_CHAT_HISTORY = os.environ.get(
    'CHATBOT_ENABLE_CHAT_HISTORY', 'true'
).lower() in ('1', 'true', 'yes', 'on')

CHATBOT_MAX_CONTEXT_CHARS = int(os.environ.get('CHATBOT_MAX_CONTEXT_CHARS', '8000'))

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'verbose': {
            'format': '{levelname} {asctime} {module} {process:d} {thread:d} {message}',
            'style': '{',
        },
        'simple': {
            'format': '{levelname} {message}',
            'style': '{',
        },
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'verbose',
        },
    },
    'root': {
        'handlers': ['console'],
        'level': os.environ.get('LOG_LEVEL', 'INFO'),
    },
    'loggers': {
        'django': {
            'handlers': ['console'],
            'level': os.environ.get('DJANGO_LOG_LEVEL', 'INFO'),
            'propagate': False,
        },
        'apps': {
            'handlers': ['console'],
            'level': os.environ.get('APP_LOG_LEVEL', 'INFO'),
            'propagate': False,
        },
    },
}

# ---------------------------------------------------------------------------
# Security (adjust for production)
# ---------------------------------------------------------------------------

if not DEBUG:
    # Production security settings
    SECURE_SSL_REDIRECT = os.environ.get('SECURE_SSL_REDIRECT', 'False').lower() in ('1', 'true', 'yes', 'on')
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True

