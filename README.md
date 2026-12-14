# IIT Bhilai Lab Inventory — Backend

Django + Django REST Framework API for the existing inventory application. The React frontend lives in [Lab_Inventory_Frontend](https://github.com/rishabhjune-22/Lab_Inventory_Frontend). Existing accounts, individual quantities, shared barcodes, department permissions, requests, carts, issues, returns and audit history are preserved. The backend retains the original production repository's Git history.

Current release and test evidence: [production deployment report](docs/split-deployment-report.md).

## Local development

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver 127.0.0.1:8000
```

SQLite is used when no PostgreSQL variables are configured. Existing production accounts do not need recreating. The JSON API is `/api/portal/v1/`, Android scanner API `/api/v1/`, and Django administration `/admin/`. Set `PORTAL_FRONTEND_URL=http://localhost:5173` to redirect browser pages to the React development server. Session authentication uses CSRF tokens; see [API contract](docs/rest-api.md).

## Production Docker deployment

Clone both repositories into sibling directories named `Lab_Inventory_Backend` and `Lab_Inventory_Frontend`. From this backend directory:

```sh
cp .env.production.example .env
# Fill .env using existing production credentials. Never commit it.
docker compose --env-file .env -f compose.yaml build
# Back up the existing PostgreSQL database before applying migrations.
docker compose --env-file .env -f compose.yaml run --rm backend python manage.py migrate --noinput
docker compose --env-file .env -f compose.yaml up -d
docker compose --env-file .env -f compose.yaml ps
```

The portal is `http://10.10.218.119:7000/`; API and Django admin are on `http://10.10.218.119:7001/api/portal/v1/` and `/admin/`. The frontend proxies API/admin requests on port 7000 to keep browser sessions same-origin. There is no CORS dependency or separate credential store.

The Compose configuration joins the existing production PostgreSQL network and retains its database volume. The database remains owned by the original deployment; do not remove its container/network/volume. The old port-8000 deployment remains available for rollback. `RUN_MIGRATIONS=0` prevents unreviewed startup migrations; run migrations explicitly as above.

For upgrades, fetch both repositories, inspect collaborator changes, fast-forward each `main` branch, take a database backup and rebuild. Never force-push or use `down -v` on production.

## Verification

```sh
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test lab accounts inventory requisitions scanner portal --noinput
```

The browser runner and original/React visual comparisons are in the frontend repository's `e2e/` directory. Their fixtures only operate on isolated test databases. Test reports from the REST migration and UI restoration are under `docs/verification/`; see [migration report](docs/rest-migration-report.md) for the pre-split verification record.
