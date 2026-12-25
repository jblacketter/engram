import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent.parent

SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]

# Vector embedding dimensions — single source of truth for model + migrations
VECTOR_DIMENSIONS = 768

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.postgres",
    "rest_framework",
    "corsheaders",
    "drf_spectacular",
    "core",
    "api",
    "intelligence",
    "ingestion",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "engram.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "frontend" / "dist"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "engram.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.getenv("POSTGRES_DB", "engram"),
        "USER": os.getenv("POSTGRES_USER", "engram"),
        "PASSWORD": os.getenv("POSTGRES_PASSWORD", "engram_dev"),
        "HOST": os.getenv("POSTGRES_HOST", "localhost"),
        "PORT": os.getenv("POSTGRES_PORT", "5432"),
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
# Storage is always UTC; this is the zone dates are shown and read in
TIME_ZONE = os.getenv("ENGRAM_TIME_ZONE") or "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [
    BASE_DIR / "frontend" / "dist",
]

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Embeddings
EMBEDDING_PROVIDER = os.getenv("EMBEDDING_PROVIDER", "ollama")

# Ollama
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_EMBED_MODEL = os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text")
OLLAMA_CHAT_MODEL = os.getenv("OLLAMA_CHAT_MODEL", "llama3.2:3b")

# Intelligence Layer
AUTO_ENRICH_ON_CREATE = os.getenv("AUTO_ENRICH_ON_CREATE", "").lower() in ("1", "true", "yes")

# OpenRouter (fallback)
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")
OPENROUTER_EMBED_MODEL = os.getenv("OPENROUTER_EMBED_MODEL", "openai/text-embedding-3-small")

# MCP Server
MCP_API_KEY = os.getenv("MCP_API_KEY", "")
# Loopback unless told otherwise: without a key, anyone who can reach the MCP
# server can read and delete every memory. "or", because an empty host would
# mean every interface.
MCP_HOST = os.getenv("MCP_HOST") or "127.0.0.1"

# REST API
REST_API_KEY = os.getenv("REST_API_KEY", "")

# Identity & onboarding (Phase 11)
ENGRAM_IDENTITY_DIR = os.getenv("ENGRAM_IDENTITY_DIR", os.path.expanduser("~/.engram/identity"))
# Private identity content is embedded locally only, unless explicitly
# opted in to the cloud fallback provider.
ENGRAM_IDENTITY_CLOUD_EMBED = os.getenv("ENGRAM_IDENTITY_CLOUD_EMBED", "").lower() in (
    "1",
    "true",
    "yes",
)
# Public (non-secret) connection info returned by onboard_agent — override
# for LAN/WSL/nginx deployments.
ENGRAM_PUBLIC_REST_URL = os.getenv("ENGRAM_PUBLIC_REST_URL", "http://localhost:8000/api")
ENGRAM_PUBLIC_MCP_URL = os.getenv("ENGRAM_PUBLIC_MCP_URL", "http://localhost:8080/mcp")

# Dashboard (Phase 14). Origins the Vite dev server is opened from.
DASHBOARD_DEV_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "DASHBOARD_DEV_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
    ).split(",")
    if origin.strip()
]
# Lets keyless loopback callers use owner-only endpoints. Deliberately not an
# env var: only settings/development.py turns it on. A reverse proxy on the
# same host is loopback too, so this must stay off in any deployment.
DASHBOARD_ALLOW_ANONYMOUS_LOOPBACK = False

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "api.authentication.APIKeyAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated"
        if REST_API_KEY
        else "rest_framework.permissions.AllowAny"
    ],
    "DEFAULT_THROTTLE_CLASSES": [],  # Applied per-view
    "DEFAULT_THROTTLE_RATES": {
        "read": "100/min",
        "write": "30/min",
    },
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
}

SPECTACULAR_SETTINGS = {
    "TITLE": "Engram API",
    "DESCRIPTION": "Engram — personal semantic memory system API",
    "VERSION": "1.0.0",
}

# Ingestion
INGEST_CHUNK_SIZE = int(os.getenv("INGEST_CHUNK_SIZE", "2000"))
INGEST_CHUNK_OVERLAP = int(os.getenv("INGEST_CHUNK_OVERLAP", "200"))
INGEST_MAX_FILE_SIZE = int(os.getenv("INGEST_MAX_FILE_SIZE", str(10 * 1024 * 1024)))  # 10MB
