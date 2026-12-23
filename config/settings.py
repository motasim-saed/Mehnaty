"""
Django settings for mehnaty project.
Database: Supabase (Postgres) via DATABASE_URL, fallback to sqlite for local dev.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.getenv("SECRET_KEY", "")
if not SECRET_KEY:
    if os.getenv("DEBUG", "False") == "True":
        SECRET_KEY = "django-insecure-dev-only-key-change-in-production"
    else:
        raise RuntimeError("SECRET_KEY env var is required in production")
DEBUG = os.getenv("DEBUG", "False") == "True"
ALLOWED_HOSTS = [h.strip() for h in os.getenv("ALLOWED_HOSTS", "localhost,127.0.0.1,.onrender.com").split(",") if h.strip()]
INTERNAL_IPS = ["127.0.0.1", "::1"]

_csrf_origins = os.getenv(
    "CSRF_TRUSTED_ORIGINS",
    "https://*.onrender.com,https://mehnaty-1.onrender.com,http://localhost:8000,http://127.0.0.1:8000",
)
CSRF_TRUSTED_ORIGINS = [o.strip() for o in _csrf_origins.split(",") if o.strip()]
# اسم مخصص لكوكي CSRF لمنع تعارضه مع أي تطبيق آخر على نفس النطاق
CSRF_COOKIE_NAME = "mehnaty_csrftoken"
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_FAILURE_VIEW = "accounts.views.csrf_failure_view"

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "accounts",
    "jobs",
    "trust",
    "django_htmx",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.gzip.GZipMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "accounts.middleware.SubscriptionStatusMiddleware",
    "django_htmx.middleware.HtmxMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.template.context_processors.debug",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "accounts.context_processors.platform_settings",
                "accounts.context_processors.push_config",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# ---------- Database: Supabase ----------
# ضع في ملف .env السطر التالي (من Supabase -> Project Settings -> Database -> Connection string):
# DATABASE_URL=postgresql://postgres:[PASSWORD]@db.[PROJECT-REF].supabase.co:5432/postgres
# للتطوير المحلي بدون إنترنت: ضع USE_SQLITE=True في .env فيتجاهل DATABASE_URL ويستخدم db.sqlite3.
DATABASE_URL = os.getenv("DATABASE_URL", "")
USE_SQLITE = os.getenv("USE_SQLITE", "False") == "True"

if DATABASE_URL and not USE_SQLITE:
    import dj_database_url

    DATABASES = {
        "default": dj_database_url.parse(DATABASE_URL, conn_max_age=0, ssl_require=True)
    }
    # ضروري عند استخدام Supabase Pooler (منفذ 6543) لمنع أخطاء prepared statement واستنفاد الاتصالات
    DATABASES["default"]["DISABLE_SERVER_SIDE_CURSORS"] = True
    DATABASES["default"]["CONN_HEALTH_CHECKS"] = True
    _db_opts = DATABASES["default"].setdefault("OPTIONS", {})
    _db_opts.setdefault("connect_timeout", 25)
    _db_opts["prepare_threshold"] = None

    # تجاوز أعطال DNS المحلية: حلّ العنوان مسبقاً وتمرير hostaddr لـ libpq،
    # مع اللجوء إلى DNS عام أو عنوان مخزّن عند تعذّر محلّل النظام.
    _db_host = DATABASES["default"].get("HOST")
    if _db_host:
        try:
            from config.db_resolver import resolve_db_host

            _db_hostaddr = resolve_db_host(_db_host)
            if _db_hostaddr:
                DATABASES["default"].setdefault("OPTIONS", {})["hostaddr"] = _db_hostaddr
        except Exception:  # noqa: BLE001
            pass
else:
    if not DEBUG:
        from django.core.exceptions import ImproperlyConfigured

        raise ImproperlyConfigured(
            "DATABASE_URL is required when DEBUG=False (refusing to boot on SQLite in production)."
        )
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

AUTH_USER_MODEL = "accounts.User"

# الكاش الداخلي عالي السرعة (Ultra-Fast In-Memory Cache)
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "mehnaty-fast-cache",
        "TIMEOUT": 3600,
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "ar"
TIME_ZONE = "Asia/Aden"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
WHITENOISE_USE_COMPRESSION = True
WHITENOISE_AUTOREFRESH = DEBUG

# ---------- Storage: Local / Supabase S3 Storage ----------
SUPABASE_STORAGE_ACCESS_KEY = os.getenv("SUPABASE_STORAGE_ACCESS_KEY")
SUPABASE_STORAGE_SECRET_KEY = os.getenv("SUPABASE_STORAGE_SECRET_KEY")
SUPABASE_STORAGE_BUCKET_NAME = os.getenv("SUPABASE_STORAGE_BUCKET_NAME", "mehnaty-media")
SUPABASE_STORAGE_ENDPOINT = os.getenv(
    "SUPABASE_STORAGE_ENDPOINT",
    "https://dtulgengvuujagntdeld.storage.supabase.co/storage/v1/s3",
)
SUPABASE_STORAGE_REGION = os.getenv("SUPABASE_STORAGE_REGION", "eu-central-1")

_default_project_ref = "dtulgengvuujagntdeld"
if "storage.supabase.co" in SUPABASE_STORAGE_ENDPOINT:
    try:
        import urllib.parse
        _parsed = urllib.parse.urlparse(SUPABASE_STORAGE_ENDPOINT)
        _default_project_ref = _parsed.netloc.split(".")[0]
    except Exception:
        pass

SUPABASE_PROJECT_REF = os.getenv("SUPABASE_PROJECT_REF", _default_project_ref)

if SUPABASE_STORAGE_ACCESS_KEY and SUPABASE_STORAGE_SECRET_KEY:
    try:
        import storages  # noqa
        if "storages" not in INSTALLED_APPS:
            INSTALLED_APPS.append("storages")
    except ImportError:
        pass

    STORAGES = {
        "default": {
            "BACKEND": "config.storage_backends.SupabaseMediaStorage",
            "OPTIONS": {
                "access_key": SUPABASE_STORAGE_ACCESS_KEY,
                "secret_key": SUPABASE_STORAGE_SECRET_KEY,
                "bucket_name": SUPABASE_STORAGE_BUCKET_NAME,
                "endpoint_url": SUPABASE_STORAGE_ENDPOINT,
                "region_name": SUPABASE_STORAGE_REGION,
                "file_overwrite": False,
                "querystring_auth": True,
                "querystring_expire": 259200,  # 3 أيام (259200 ثانية) لروابط الصور الموقعة
                "default_acl": None,
                "addressing_style": "path",
                "signature_version": "s3v4",
            },
        },
        "staticfiles": {
            "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
        },
    }
    MEDIA_URL = f"https://{SUPABASE_PROJECT_REF}.storage.supabase.co/storage/v1/s3/{SUPABASE_STORAGE_BUCKET_NAME}/"
else:
    STORAGES = {
        "default": {
            "BACKEND": "django.core.files.storage.FileSystemStorage",
        },
        "staticfiles": {
            "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
        },
    }
    MEDIA_URL = "/media/"
    MEDIA_ROOT = BASE_DIR / "media"

# الحماية الأساسية للإطلاق
if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = os.getenv("SECURE_SSL_REDIRECT", "True") == "True"
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_BROWSER_XSS_FILTER = True
    SECURE_CONTENT_TYPE_NOSNIFF = True
    X_FRAME_OPTIONS = "DENY"
    SECURE_HSTS_SECONDS = int(os.getenv("SECURE_HSTS_SECONDS", "31536000"))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True
    SECURE_REFERRER_POLICY = "same-origin"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "accounts:dashboard"
LOGOUT_REDIRECT_URL = "home"

# التحقق برمز الجوال (OTP) — مدة الصلاحية 10 دقائق وحد الإرسال 3 مرات باليوم
OTP_DEV_MODE = os.getenv("OTP_DEV_MODE", "False").lower() in ("true", "1", "yes")
OTP_DEV_CODE = os.getenv("OTP_DEV_CODE", "")  # لا تضع قيمة افتراضية في production
OTP_EXPIRY_MINUTES = int(os.getenv("OTP_EXPIRY_MINUTES", "10"))  # 10 دقائق لصلاحية الرمز
OTP_MAX_DAILY_RESENDS = int(os.getenv("OTP_MAX_DAILY_RESENDS", "3"))  # حد أقصى 3 مرات يومياً
OTP_RESEND_COOLDOWN_SECONDS = int(os.getenv("OTP_RESEND_COOLDOWN_SECONDS", "60"))  # مهلة دقيقة واحدة قبل السماح بإعادة الإرسال

# بوابة الرسائل القصيرة (Mehnaty SMS Gateway)
SUPABASE_URL = os.getenv("SUPABASE_URL", "")
SUPABASE_KEY = os.getenv("SUPABASE_KEY", "")
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
GATEWAY_SECRET_TOKEN = os.getenv("GATEWAY_SECRET_TOKEN", "")

# ---------- Web Push (VAPID) ----------
VAPID_PUBLIC_KEY = os.getenv("VAPID_PUBLIC_KEY", "")
VAPID_PRIVATE_KEY = os.getenv("VAPID_PRIVATE_KEY", "")
VAPID_CLAIMS_EMAIL = os.getenv("VAPID_CLAIMS_EMAIL", "admin@mehnaty.com")

# ---------- إعدادات البريد الإلكتروني (SMTP / Email Backend) ----------
EMAIL_HOST = os.getenv("EMAIL_HOST", "smtp.gmail.com")
EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587"))
EMAIL_USE_TLS = os.getenv("EMAIL_USE_TLS", "True").lower() in ("true", "1", "yes")
EMAIL_USE_SSL = os.getenv("EMAIL_USE_SSL", "False").lower() in ("true", "1", "yes")
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
EMAIL_TIMEOUT = int(os.getenv("EMAIL_TIMEOUT", "15"))
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL") or EMAIL_HOST_USER or "noreply@mehnaty.com"
GOOGLE_SCRIPT_EMAIL_URL = os.getenv("GOOGLE_SCRIPT_EMAIL_URL", "")
GOOGLE_SCRIPT_EMAIL_SECRET = os.getenv("GOOGLE_SCRIPT_EMAIL_SECRET", "")

_smtp_ready = bool(EMAIL_HOST_USER and EMAIL_HOST_PASSWORD)
_script_ready = bool(GOOGLE_SCRIPT_EMAIL_URL)

if _smtp_ready:
    _default_email_backend = "django.core.mail.backends.smtp.EmailBackend"
else:
    _default_email_backend = "django.core.mail.backends.console.EmailBackend"
EMAIL_BACKEND = os.getenv("EMAIL_BACKEND", _default_email_backend)

if not DEBUG and not _smtp_ready and not _script_ready:
    from django.core.exceptions import ImproperlyConfigured
    raise ImproperlyConfigured(
        "لا يوجد مسار بريد مضبوط: اضبط GOOGLE_SCRIPT_EMAIL_URL أو EMAIL_HOST_USER و EMAIL_HOST_PASSWORD."
    )

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 20,
}
