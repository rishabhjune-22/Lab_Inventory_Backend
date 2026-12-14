# Separate repositories and production Docker deployment

Deployed on 14 December 2026 to `10.10.218.119`.

| Service | Repository | Production URL |
| --- | --- | --- |
| React + TypeScript frontend | [Lab_Inventory_Frontend](https://github.com/rishabhjune-22/Lab_Inventory_Frontend), `main` | http://10.10.218.119:7000/ |
| Django REST Framework backend | [Lab_Inventory_Backend](https://github.com/rishabhjune-22/Lab_Inventory_Backend), `main` | http://10.10.218.119:7001/api/portal/v1/ |
| Django administration | Backend | http://10.10.218.119:7001/admin/ |

Backend application commit: `41d1025`. Frontend application commit: `f439d85`. Both images are tagged `41d1025-f439d85`. The backend's subsequent documentation commit records this deployment without changing the application image. Both new GitHub repositories' initial commits and the backend's previous production history are preserved; no force pushes were used.

## Architecture and preserved behavior

The frontend builds independently using its own copy of the original styles and SVG icons. Nginx serves React routes/assets on port 7000 and forwards `/api/`, `/admin/`, `/legacy/` and Django static requests to the backend. It preserves the incoming host and port, so session cookies and CSRF work without introducing cross-origin credentials. Backend browser routes redirect to the frontend. The original design and inventory/request workflows are retained.

The new Compose project is `lab_inventory_rest`. Its backend publishes host port 7001 and joins the existing database network. Both services have health checks and restart policies. Git source is under `/home/cse/Documents/Lab_Inventory_Backend` and `/home/cse/Documents/Lab_Inventory_Frontend` on the server, cloned from GitHub and pulled with `--ff-only`.

The existing production PostgreSQL database, volume, accounts and signing key were reused. Local SQLite/demo users and stock were not imported. Production already had no item records before this deployment; that empty inventory state was preserved. The original port-8000 application and database container remain running as a fallback. Neither Android sources nor environment files/databases were included in the new repositories.

A PostgreSQL custom-format backup and protected copies of the deployment configuration were saved on the server at:

`/home/cse/lab-inventory-backups/rest-split-20261214T072314Z/`

Django reported **no migrations to apply**. Production inventory and request records were not mutated during verification.

## Verification

| Check | Result | Evidence |
| --- | --- | --- |
| Independent frontend production build + strict TypeScript | Passed | [Build](verification/split-frontend-build.txt) |
| Frontend unit tests | 8 passed | [Unit tests](verification/split-frontend-unit.txt) |
| Complete backend suite, PostgreSQL, after separation | 139 passed | [Backend tests](verification/split-backend-postgresql.txt) |
| Backend image tests against isolated PostgreSQL | 136 passed, 3 optional Node script tests skipped because the Python image omits Node | [Container tests](verification/split-docker-postgresql-tests.txt) |
| Frontend/backend independent repository browser workflows | 21 passed | [Results](verification/split-browser-results.json) |
| Actual production-built Nginx + Django Docker images, isolated PostgreSQL database, accessed through an SSH tunnel | 21 passed; 32 REST mutations, zero JavaScript errors | [Docker browser results](verification/split-docker-browser-results.json) |
| Original-template/React visual comparisons, 20 page pairs at 1440px and 390px | 40 passed, identical page dimensions, differing pixels below 0.06% | [Visual results](verification/split-ui-parity.json) |
| Live production frontend, API, admin, authenticated UI and deep links | 7 smoke checks passed | [Live results](verification/split-live-results.json) |
| Django configuration, migration drift, Nginx configuration | Passed; no schema changes | Server checks; [migration output](verification/split-production-migrations.txt) |

Password login, approvals, deactivation, requester signup, scanner entry, cart autosave/retry, department splitting, cancellation, stock issue, return and repair were exercised using synthetic users in an isolated Docker/PostgreSQL test database. That database and its temporary containers were removed after testing. The three Node-based regression checks skipped inside the Python-only image all passed in the complete host suite with Node installed.

Live checks used a short-lived server-issued session for an existing active production superadmin, then logged out. They did not create a production account, reset passwords, receive stock or submit requests. Browser password login was verified in the isolated Docker stack. Desktop Chromium and mobile viewport checks passed; physical barcode scanner/printing hardware and other browser engines were not newly exercised.

## Future updates and rollback

From the backend directory on the server, fetch both repositories and inspect changes before fast-forwarding `main`. Back up PostgreSQL before migrations. Set a new `RELEASE_TAG` in the private `.env`, build, apply reviewed migrations explicitly, then start and verify:

```sh
git pull --ff-only origin main
git -C ../Lab_Inventory_Frontend pull --ff-only origin main
docker compose -f compose.yaml build
docker compose -f compose.yaml run --rm backend python manage.py migrate --noinput
docker compose -f compose.yaml up -d --wait --wait-timeout 120
docker compose -f compose.yaml ps
```

Set `RELEASE_TAG=41d1025-f439d85` to use this release's retained images. The original deployment remains at port 8000 for an application fallback. A future schema-changing release must include a database-compatible rollback plan. Do not delete the existing database service/network or its volume.
