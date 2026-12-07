import base64
import hashlib
import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(Path("/workspaces/secrets/datagrowth_django/.env"))
load_dotenv(BASE_DIR / ".env")



def env_list(name: str) -> list[str]:
    return [item.strip() for item in os.environ.get(name, "").split(",") if item.strip()]


def env_int(name: str, default: int) -> int:
    value = os.environ.get(name, "").strip()
    return int(value) if value else default


DEBUG = os.environ.get("DJANGO_DEBUG", "").strip().lower() in {"1", "true", "yes", "on"}
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY must be set when DJANGO_DEBUG is off.")
    SECRET_KEY = "django-insecure-local-development-only"

# The installation provides the public names. The internal router reaches this runtime through
# datagrowth-django.<runtime>.localhost, which ".localhost" covers.
ALLOWED_HOSTS = env_list("PUBLIC_HOSTS") + ["127.0.0.1", ".localhost"]
CSRF_TRUSTED_ORIGINS = env_list("PUBLIC_ORIGINS")
PUBLIC_URL = os.environ.get("PUBLIC_URL", "").rstrip("/")
USE_X_FORWARDED_HOST = True
USE_X_FORWARDED_PORT = True

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "datagrowth.django.apps.DatagrowthConfig",
    "dghumanloop.apps.DgHumanLoopConfig",
    "workflows.apps.WorkflowsConfig",
    "dgschemadiscovery.apps.DgschemadiscoveryConfig",
    "chaosdata.apps.ChaosdataConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "web.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
    # Prompts for LLMs: Datagrowth renders these through storage.template_engine. Autoescaping would turn
    # characters like ' and & into HTML entities inside prompts.
    {
        "NAME": "prompts",
        "BACKEND": "django.template.backends.jinja2.Jinja2",
        "DIRS": [BASE_DIR / "dgschemadiscovery" / "prompts"],
        "APP_DIRS": False,
        "OPTIONS": {"autoescape": False},
    },
]
DATAGROWTH_STORAGE_TEMPLATE_ENGINE = "prompts"

WSGI_APPLICATION = "web.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("POSTGRES_DB", "datagrowth_django"),
        "USER": os.environ.get("POSTGRES_USER", "datagrowth_django"),
        "PASSWORD": os.environ.get("POSTGRES_PASSWORD", ""),
        "HOST": os.environ.get("POSTGRES_HOST", "127.0.0.1"),
        "PORT": os.environ.get("POSTGRES_PORT", "5432"),
        "CONN_MAX_AGE": 60,
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]


LANGUAGE_CODE = "en-us"

TIME_ZONE = "UTC"

USE_I18N = True

USE_TZ = True


STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

# Datagrowth's DjangoStorage writes Resource files to the default file storage.
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_URL = "admin:login"
LOGIN_REDIRECT_URL = "workflows:index"

# Email goes through the installation's SMTP server, or to the console when there is none.
EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
if EMAIL_HOST:
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    EMAIL_PORT = env_int("EMAIL_PORT", 587)
    EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
    EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
    EMAIL_USE_TLS = EMAIL_PORT == 587
    EMAIL_USE_SSL = EMAIL_PORT == 465
else:
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"

# Without an explicit key, derive a stable Fernet key from SECRET_KEY.
# Human-loop runs are short-lived, so rotating SECRET_KEY only invalidates runs in progress.
HUMANLOOP_ENCRYPTION_KEY = os.environ.get("HUMANLOOP_ENCRYPTION_KEY", "").strip() or base64.urlsafe_b64encode(
    hashlib.sha256(f"dghumanloop.encryption:{SECRET_KEY}".encode()).digest()
).decode()
HUMANLOOP_MAX_PAGES = 100
HUMANLOOP_TOKEN_MAX_AGE = 600
# The demo workflow logs into this project's own admin over HTTP, through the internal router.
# That address is the same on every installation and works from inside containers.
WORKFLOWS_ADMIN_BASE_URL = "http://runtimes.workspaces:7000/r/datagrowth-django/web"

# Chaosdata serves test datasets in pages. Clients choose a page size up to the maximum.
CHAOSDATA_PAGE_SIZE = 25
CHAOSDATA_MAX_PAGE_SIZE = 100
