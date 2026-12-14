#!/bin/sh
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
inventory_python="${INVENTORY_PYTHON:-.venv-local/bin/python}"
if [ ! -x "$inventory_python" ]; then
    inventory_python=python3
fi
if [ "$#" -eq 0 ]; then
    set -- 127.0.0.1:8000
fi
exec "$inventory_python" manage.py runserver "$@"
