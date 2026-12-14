"""Environment parsing shared by local and container settings."""
from urllib.parse import parse_qs, unquote, urlparse

from django.core.exceptions import ImproperlyConfigured


def env_list(env, name, default=''):
    return [value.strip() for value in env.get(name, default).split(',') if value.strip()]


def database_config(env, base_dir):
    url = env.get('DATABASE_URL', '').strip()
    engine = env.get('DJANGO_DB_ENGINE', '').strip()
    if not engine:
        engine = 'postgresql' if url or env.get('POSTGRES_DB') else 'sqlite3'
    if url:
        parsed = urlparse(url)
        if parsed.scheme not in ('postgres', 'postgresql') or not parsed.path.strip('/'):
            raise ImproperlyConfigured('DATABASE_URL must be a PostgreSQL URL with a database name.')
        return {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': unquote(parsed.path.lstrip('/')),
            'USER': unquote(parsed.username or ''),
            'PASSWORD': unquote(parsed.password or ''),
            'HOST': parsed.hostname or 'localhost',
            'PORT': parsed.port or 5432,
            'CONN_MAX_AGE': 60,
            'OPTIONS': {key: values[-1] for key, values in parse_qs(parsed.query).items()},
        }
    if engine in ('sqlite3', 'sqlite', 'django.db.backends.sqlite3'):
        return {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': env.get('DJANGO_DB_PATH') or base_dir / 'db.sqlite3',
            'OPTIONS': {'timeout': 20, 'transaction_mode': 'IMMEDIATE'},
            # Threaded stock tests need SQLite file locking, not shared-memory locks.
            'TEST': {'NAME': base_dir / 'test_inventory.sqlite3'},
        }
    if engine not in ('postgres', 'postgresql', 'django.db.backends.postgresql'):
        raise ImproperlyConfigured('DJANGO_DB_ENGINE must be sqlite3 or postgresql.')
    if not env.get('POSTGRES_DB'):
        raise ImproperlyConfigured('Set POSTGRES_DB or DATABASE_URL for PostgreSQL.')
    return {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': env['POSTGRES_DB'],
        'USER': env.get('POSTGRES_USER', ''),
        'PASSWORD': env.get('POSTGRES_PASSWORD', ''),
        'HOST': env.get('POSTGRES_HOST', 'localhost'),
        'PORT': env.get('POSTGRES_PORT', '5432'),
        'CONN_MAX_AGE': 60,
    }
