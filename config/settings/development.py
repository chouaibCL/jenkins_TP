from .base import *
from decouple import config

DEBUG = True
ALLOWED_HOSTS = ['*']

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': config('DB_NAME', default='faculty_db'),
        'USER': config('DB_USER'),
        'PASSWORD': config('DB_PASSWORD'),
        'HOST': config('DB_HOST', default='localhost'),
        'PORT': config('DB_PORT', default='5433'),
    }
}

# LocaleMiddleware MUST be after SessionMiddleware and before CommonMiddleware
# so Django can read the django_language cookie and activate the correct language.
MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.locale.LocaleMiddleware',          # ← must be here
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'django_browser_reload.middleware.BrowserReloadMiddleware',  # ← last
]

# ---------------------------------------------------------------------------
# Local network access — allows testing on phone via 192.168.x.x
# ---------------------------------------------------------------------------
# Django's CSRF middleware rejects POST requests from origins not listed here.
# Without this, QR code scanning from a phone fails with 403 Forbidden.
CSRF_TRUSTED_ORIGINS = [
    "http://192.168.1.40",
    "http://192.168.1.40:8000",
    "http://192.168.1.40:8080",
    "http://localhost",
    "http://localhost:8000",
    "http://127.0.0.1",
    "http://127.0.0.1:8000",
]
