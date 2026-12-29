import os
from pathlib import Path
from dotenv import load_dotenv
from .config import database_config, env_list

BASE_DIR = Path(__file__).resolve().parent.parent
# Shell/container variables take precedence over the local configuration file.
load_dotenv(BASE_DIR / '.env', override=False)
SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY', 'local-pilot-only-change-before-deployment-iit-bhilai')
DEBUG = os.environ.get('DJANGO_DEBUG', '1') == '1'
ALLOWED_HOSTS = env_list(os.environ, 'DJANGO_ALLOWED_HOSTS', 'localhost,127.0.0.1,[::1]')
CSRF_TRUSTED_ORIGINS = env_list(os.environ, 'DJANGO_CSRF_TRUSTED_ORIGINS')
USE_WHITENOISE = os.environ.get('DJANGO_USE_WHITENOISE', '0' if DEBUG else '1') == '1'

if os.environ.get('DJANGO_BEHIND_PROXY', '0') == '1':
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

INSTALLED_APPS = [
    'django.contrib.admin',
    'rest_framework',
    'portal',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'inventory',
    'accounts',
    'requisitions',
    'scanner',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

if USE_WHITENOISE:
    MIDDLEWARE.insert(1, 'whitenoise.middleware.WhiteNoiseMiddleware')

ROOT_URLCONF = 'lab.urls'
TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'requisitions.context_processors.requester_cart',
                'inventory.context_processors.workspace_ui',
            ]
        },
    }
]
WSGI_APPLICATION = 'lab.wsgi.application'



DATABASES = {'default': database_config(os.environ, BASE_DIR)}

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
]
LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'Asia/Kolkata'
USE_I18N = True
USE_TZ = True

STATIC_URL = 'static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': ('whitenoise.storage.CompressedStaticFilesStorage'
                                if USE_WHITENOISE else 'django.contrib.staticfiles.storage.StaticFilesStorage')},
}

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
LOGIN_URL = 'login'
LOGIN_REDIRECT_URL = 'inventory'
LOGOUT_REDIRECT_URL = 'login'

AUTHENTICATION_BACKENDS = ['accounts.backends.EmailOrUsernameBackend']

REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': ['rest_framework.authentication.SessionAuthentication'],
    'DEFAULT_PERMISSION_CLASSES': ['rest_framework.permissions.IsAuthenticated'],
    'DEFAULT_RENDERER_CLASSES': ['rest_framework.renderers.JSONRenderer'],
    'DEFAULT_PARSER_CLASSES': ['rest_framework.parsers.JSONParser'],
    'DEFAULT_SCHEMA_CLASS': 'rest_framework.schemas.openapi.AutoSchema',
}

# Vite emits content-hashed assets. Django/WhiteNoise and Nginx serve the same files.
PORTAL_FRONTEND_DIST = Path(os.environ.get('PORTAL_FRONTEND_DIST', BASE_DIR / 'frontend' / 'dist'))
if PORTAL_FRONTEND_DIST.exists():
    STATICFILES_DIRS = [('portal', PORTAL_FRONTEND_DIST)]

CSRF_FAILURE_VIEW = 'portal.csrf.failure'

# Separate Docker frontend; leave empty to serve the local bundled React build.
PORTAL_FRONTEND_URL = os.environ.get("PORTAL_FRONTEND_URL", "").rstrip("/")

# Transactional email configuration (leave blank until SMTP credentials are ready).
EMAIL_BACKEND = os.environ.get('EMAIL_BACKEND', 'django.core.mail.backends.smtp.EmailBackend')
EMAIL_HOST = os.environ.get('EMAIL_HOST', '').strip()
EMAIL_PORT = int(os.environ.get('EMAIL_PORT') or '587')
EMAIL_HOST_USER = os.environ.get('EMAIL_HOST_USER', '').strip()
EMAIL_HOST_PASSWORD = os.environ.get('EMAIL_HOST_PASSWORD', '')
EMAIL_USE_TLS = os.environ.get('EMAIL_USE_TLS', '1').strip().lower() in ('1', 'true', 'yes', 'on')
EMAIL_USE_SSL = os.environ.get('EMAIL_USE_SSL', '0').strip().lower() in ('1', 'true', 'yes', 'on')
DEFAULT_FROM_EMAIL = os.environ.get('DEFAULT_FROM_EMAIL', '').strip()
EMAIL_TIMEOUT = int(os.environ.get('EMAIL_TIMEOUT') or '15')

MEDIA_URL = '/media/'
MEDIA_ROOT = Path(os.environ.get('MEDIA_ROOT', BASE_DIR / 'media'))
