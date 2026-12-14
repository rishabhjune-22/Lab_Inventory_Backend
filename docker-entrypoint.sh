#!/bin/sh
set -eu

if [ "${DJANGO_DB_ENGINE:-django.db.backends.postgresql}" != "sqlite3" ] && [ "${DJANGO_DB_ENGINE:-django.db.backends.postgresql}" != "django.db.backends.sqlite3" ]; then
    echo "Waiting for PostgreSQL..."
    python - <<'PY'
import os
import sys
import time
import django
from django.db import connections
from django.db.utils import OperationalError

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "lab.settings")
django.setup()

for attempt in range(30):
    try:
        connections["default"].ensure_connection()
        print("PostgreSQL is ready.")
        sys.exit(0)
    except OperationalError as exc:
        if attempt == 29:
            print(f"PostgreSQL unavailable after 30s: {exc}", file=sys.stderr)
            sys.exit(1)
        time.sleep(1)
PY
fi

if [ "${RUN_MIGRATIONS:-1}" = "1" ]; then
    python manage.py migrate --noinput
fi

# Refresh the shared Nginx static volume when Vite emits new hashed assets.
if [ "${RUN_COLLECTSTATIC:-1}" = "1" ]; then
    python manage.py collectstatic --noinput
fi

exec "$@"
