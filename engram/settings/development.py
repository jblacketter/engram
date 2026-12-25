from .base import *  # noqa: F401, F403
from .base import DASHBOARD_DEV_ORIGINS

DEBUG = True

ALLOWED_HOSTS = ["*"]

# The Vite dev server proxies /api, so nothing needs a wider CORS policy. An
# open one would let any website the user visits read this keyless API.
CORS_ALLOWED_ORIGINS = DASHBOARD_DEV_ORIGINS
DASHBOARD_ALLOW_ANONYMOUS_LOOPBACK = True

EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
