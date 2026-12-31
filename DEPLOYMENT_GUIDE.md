# IIT Bhilai Lab Inventory Management System — Deployment & Operations Guide

> **Target Host:** `cse@10.10.218.119` (Ubuntu/Linux with Docker + Docker Compose v2)  
> **Live HTTPS Port:** `7443` (`lab_inventory_rest-frontend-1`)  
> **Backend API Port:** `7001` (`lab_inventory_rest-backend-1`)  
> **Last Updated:** 2026-12-31

---

## 1. Prerequisites & Directory Layout

### Host Requirements
- Linux server with **Docker Engine** and **Docker Compose v2**
- **cron** daemon active for daily DB backups and email reminders
- Open firewall port: **`7443/tcp`** (HTTPS web app & mobile scanner API). Ports `7000` and `8000` should remain closed.
- Outbound **`587/tcp`** (STARTTLS) to `smtp.gmail.com` for automated emails.

### Server Directory Layout (`/home/cse/`)
```text
/home/cse/
├── Documents/
│   ├── Lab_Inventory_Backend/     # Django 5.2 + DRF + compose.yaml + .env
│   ├── Lab_Inventory_Frontend/    # React 19 + TS + Vite + nginx/default.conf.template
│   ├── Lab_Scanner_app/           # Android mobile scanner app
│   ├── docs/                      # Technical docs, User Manual, Deployment Guide
│   └── chat_history.txt           # Session history log
├── lab-inventory-tls/
│   ├── ca/iitbhilai-lab-ca.crt    # Internal CA cert (root)
│   ├── public/iitbhilai-lab-ca.crt# Served at GET /ca.crt
│   └── server/                    # TLS server cert + private key (mounted :ro)
└── lab-inventory-backups/
    ├── backup_db.sh               # Automated daily pg_dump + pg_restore check
    ├── daily/                     # Rolling 30-day .dump archives
    ├── backup.log                 # Cron output for DB backups
    ├── reminders.log              # Cron output for 9:00 AM due reminders
    └── media-pre-compress-*.tar.gz# Pre-compression backup of uploaded images
```

---

## 2. Environment Configuration (`.env`)

Create `/home/cse/Documents/Lab_Inventory_Backend/.env` (never commit `.env` to Git):

```env
# Release & Networking
RELEASE_TAG=41d1025-f439d85
PRODUCTION_DATABASE_NETWORK=lab_inventory_inventory_network
PORTAL_FRONTEND_URL=https://10.10.218.119:7443

# Django Core
DJANGO_SECRET_KEY=<generate-strong-50+-char-random-secret>
DJANGO_DEBUG=0
DJANGO_USE_WHITENOISE=1
DJANGO_ALLOWED_HOSTS=10.10.218.119,localhost,127.0.0.1,backend
DJANGO_CSRF_TRUSTED_ORIGINS=https://10.10.218.119:7443

# PostgreSQL (existing lab_inventory-db-1 container)
DJANGO_DB_ENGINE=postgresql
POSTGRES_HOST=lab_inventory-db-1
POSTGRES_PORT=5432
POSTGRES_DB=lab_inventory
POSTGRES_USER=postgres
POSTGRES_PASSWORD=<strong-db-password>

# SMTP Email (Google Workspace / Gmail App Password)
EMAIL_HOST=smtp.gmail.com
EMAIL_PORT=587
EMAIL_USE_TLS=1
EMAIL_USE_SSL=0
EMAIL_HOST_USER=<sender-email@gmail.com-or-domain>
EMAIL_HOST_PASSWORD=<16-char-google-app-password>
DEFAULT_FROM_EMAIL=<sender-email@gmail.com-or-domain>
```

> **Important SMTP Notes:**
> - Set `EMAIL_HOST=smtp.gmail.com` (not `https://gmail.com`).
> - Gmail requires a **16-character App Password** (with 2-Step Verification enabled), not your regular account password.
> - Leave `EMAIL_HOST_PASSWORD` blank to safely disable outgoing mail (events are recorded as `SKIPPED` in `EmailLog`).

---

## 3. Docker Compose Stack (`compose.yaml`)

Key properties of `/home/cse/Documents/Lab_Inventory_Backend/compose.yaml`:
- **Project name:** `lab_inventory_rest`
- **Services:**
  - `backend`: builds from `.`, runs Gunicorn (`3` workers) on `:8000` mapped to host `7001`, mounts `lab_inventory_media:/app/media`, `RUN_MIGRATIONS: "0"` *(migrations are ALWAYS applied explicitly after a DB backup)*, joins `app` + external `production_database` network.
  - `frontend`: Nginx serving React `dist/` on `:443` mapped to host `7443`, mounts `/home/cse/lab-inventory-tls/server` and `public` read-only, mounts `lab_inventory_media:/var/www/media:ro`, waits for `backend` healthy.
- **Persistent Volumes:**
  - PostgreSQL data volume (owned by `lab_inventory-db-1` — **never run `docker compose down -v`**!).
  - `lab_inventory_media` (stores all uploaded `ItemTypeImage` photos).

### Starting the Stack (First-Time)
```bash
# Ensure external DB network exists and lab_inventory-db-1 is running
docker network inspect lab_inventory_inventory_network >/dev/null || docker network create lab_inventory_inventory_network

cd /home/cse/Documents/Lab_Inventory_Backend
docker compose --env-file .env -f compose.yaml up -d --build --wait --wait-timeout 90
```

### Applying Migrations & Creating Superadmin
```bash
# Always back up DB first!
/home/cse/lab-inventory-backups/backup_db.sh

# Apply migrations explicitly
docker exec lab_inventory_rest-backend-1 python manage.py migrate

# Create initial superadmin (first time only)
docker exec -it lab_inventory_rest-backend-1 python manage.py createsuperuser
```

---

## 4. TLS / Internal CA Certificates

Certificates live under `/home/cse/lab-inventory-tls/` (mounted read-only into `frontend`).

### Verify Certificate Validity
```bash
openssl x509 -in /home/cse/lab-inventory-tls/server/fullchain.pem -noout -dates -subject -ext subjectAltName 2>/dev/null || \
openssl x509 -in /home/cse/lab-inventory-tls/server/server.crt -noout -dates -subject -ext subjectAltName
```

### Client Trust Options
- **Option A (Recommended for labs):** Download and trust `https://10.10.218.119:7443/ca.crt` on client machines (Windows/macOS/Linux/Android).
- **Option B (No install):** Users can click **Advanced → Proceed** in browsers; the mobile scanner APK already bundles `iitbhilai-lab-ca.crt`.

### Test HTTPS Endpoints with Internal CA
```bash
CA=/home/cse/lab-inventory-tls/ca/iitbhilai-lab-ca.crt
curl -fsS --cacert "$CA" https://10.10.218.119:7443/healthz && echo " OK"
curl -fsS --cacert "$CA" https://10.10.218.119:7443/api/portal/v1/session/ && echo ""
```

---

## 5. Automated Backups & Scheduled Cron Jobs

### Current Crontab (`crontab -l`)
```cron
# Daily PostgreSQL backup at midnight (30-day retention, verified with pg_restore --list)
0 0 * * * /home/cse/lab-inventory-backups/backup_db.sh >> /home/cse/lab-inventory-backups/backup.log 2>&1

# Daily return due reminder emails at 09:00 IST (5-day advance & due-today)
0 9 * * * docker exec lab_inventory_rest-backend-1 python manage.py send_due_reminders >> /home/cse/lab-inventory-backups/reminders.log 2>&1
```

### Manual Database Backup & Restore
```bash
# Backup (writes atomic .dump + verifies via pg_restore --list)
/home/cse/lab-inventory-backups/backup_db.sh
ls -lh /home/cse/lab-inventory-backups/daily/ | tail -n 5

# Restore into PostgreSQL (ONLY after stopping backend workers!)
docker compose --env-file .env -f /home/cse/Documents/Lab_Inventory_Backend/compose.yaml stop backend
docker exec -i lab_inventory-db-1 pg_restore -U postgres -d lab_inventory --clean --if-exists < /home/cse/lab-inventory-backups/daily/<backup>.dump
docker compose --env-file .env -f /home/cse/Documents/Lab_Inventory_Backend/compose.yaml start backend
```

### Media Backup & Restore
```bash
# Backup uploaded item photos
docker exec lab_inventory_rest-backend-1 tar -czf - -C /app/media item-types > /home/cse/lab-inventory-backups/media-$(date +%Y%m%d).tar.gz

# Restore uploaded item photos
docker exec -i lab_inventory_rest-backend-1 tar -xzf - -C /app/media < /home/cse/lab-inventory-backups/media-YYYYMMDD.tar.gz
```

---

## 6. Routine Upgrade & Deployment Workflow

### 6.1 Backend Upgrade
```bash
# 1. Back up database first
/home/cse/lab-inventory-backups/backup_db.sh

# 2. Build new image (tag matches RELEASE_TAG in .env)
cd /home/cse/Documents/Lab_Inventory_Backend
docker build -t lab-inventory-backend:41d1025-f439d85 .

# 3. Recreate backend container cleanly
docker compose --env-file .env -f compose.yaml up -d --no-build --force-recreate --wait --wait-timeout 60 backend

# 4. Run any new migrations explicitly
docker exec lab_inventory_rest-backend-1 python manage.py migrate

# 5. Verify health & logs
docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'
docker logs --tail 30 lab_inventory_rest-backend-1
```

### 6.2 Frontend Upgrade
```bash
cd /home/cse/Documents/Lab_Inventory_Frontend

# 1. Type-check, build, and run unit tests inside the test container
docker run --rm -v "$(pwd)":/app -w /app lab-inventory-frontend-test:local \
  sh -c "corepack pnpm build && corepack pnpm test"

# 2. Package dist/ + nginx template onto existing Nginx base image
rm -rf /tmp/fe-pkg && mkdir -p /tmp/fe-pkg
cp -r dist /tmp/fe-pkg/dist
cp -r nginx /tmp/fe-pkg/nginx
cat > /tmp/fe-pkg/Dockerfile <<'DOCKERFILE'
FROM lab-inventory-frontend:41d1025-f439d85
COPY dist /usr/share/nginx/html
COPY nginx/default.conf.template /etc/nginx/templates/default.conf.template
EXPOSE 80 443
DOCKERFILE
docker build --pull=false -t lab-inventory-frontend:41d1025-f439d85 /tmp/fe-pkg
rm -rf /tmp/fe-pkg

# 3. Recreate frontend container
cd /home/cse/Documents/Lab_Inventory_Backend
docker compose --env-file .env -f compose.yaml up -d --no-build --force-recreate --wait --wait-timeout 60 frontend

# 4. Verify live bundle hashes
curl -fsS --cacert /home/cse/lab-inventory-tls/ca/iitbhilai-lab-ca.crt https://10.10.218.119:7443/accounts/login/ | grep -oE 'assets/index-[^"]+\.(js|css)' | sort -u
```

---

## 7. Running Tests Safely

### Backend Tests (Container-Local Copy Workaround)
Bind-mounted SQLite files can fail with `database disk image is malformed` on Docker Linux filesystems. Always copy `/src` into container-local `/tmp/be`:

```bash
cd /home/cse/Documents/Lab_Inventory_Backend
docker run --rm --entrypoint "" \
  -e DJANGO_SECRET_KEY=test-secret-key-for-ci-checks-only-0123456789 \
  -e DJANGO_DEBUG=1 -e DJANGO_DB_ENGINE=sqlite3 \
  -e DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1,testserver \
  -v "$(pwd)":/src:ro lab-inventory-backend:41d1025-f439d85 \
  sh -c "cp -r /src /tmp/be && cd /tmp/be && rm -f *.sqlite3* && python manage.py check && python manage.py makemigrations --check --dry-run && python manage.py test"
```

### Frontend Build & Unit Tests
```bash
cd /home/cse/Documents/Lab_Inventory_Frontend
docker run --rm -v "$(pwd)":/app -w /app lab-inventory-frontend-test:local \
  sh -c "corepack pnpm build && corepack pnpm test"
```

---

## 8. Maintenance Commands

### Batch-Compress Existing Uploaded Images
```bash
# Preview savings without changing files
docker exec lab_inventory_rest-backend-1 python manage.py compress_existing_images --dry-run

# Compress in place (recommended: back up media first!)
docker exec lab_inventory_rest-backend-1 python manage.py compress_existing_images
```

### Test SMTP Email Configuration
```bash
docker exec lab_inventory_rest-backend-1 python manage.py shell -c "
import smtplib
from django.conf import settings
with smtplib.SMTP(settings.EMAIL_HOST, settings.EMAIL_PORT, timeout=10) as s:
    s.ehlo(); s.starttls(); s.ehlo()
    s.login(settings.EMAIL_HOST_USER, settings.EMAIL_HOST_PASSWORD)
    print('SMTP_LOGIN_OK')
"
```

### Dry-Run / Manual Due Reminders
```bash
docker exec lab_inventory_rest-backend-1 python manage.py send_due_reminders
tail -n 30 /home/cse/lab-inventory-backups/reminders.log
```

### Inspect Live Logs
```bash
docker logs --tail 100 -f lab_inventory_rest-backend-1
docker logs --tail 100 -f lab_inventory_rest-frontend-1
tail -n 30 /home/cse/lab-inventory-backups/backup.log
```

---

## 9. Verification & Rollback Checklist

### Post-Deployment Health Checks
- [ ] `docker ps` shows all 3 containers (`lab_inventory_rest-frontend-1`, `lab_inventory_rest-backend-1`, `lab_inventory-db-1`) as `healthy`.
- [ ] `GET https://10.10.218.119:7443/healthz` returns `ok`.
- [ ] `GET https://10.10.218.119:7443/api/portal/v1/session/` returns `200` with a CSRF token.
- [ ] `GET https://10.10.218.119:7443/api/portal/v1/options/` returns `departments`, `categories`, `sub_categories`, `courses`, `branches`, `specializations`.
- [ ] `GET https://10.10.218.119:7443/accounts/login/` serves the expected new `assets/index-*.js` and `assets/index-*.css`.
- [ ] Ports `7000` and `8000` remain closed.
- [ ] `crontab -l` shows both midnight DB backup and 09:00 reminder jobs.

### Rollback Procedure
1. **Application rollback:** Re-tag or rebuild the previous Git commit with `docker build`, then run `docker compose --env-file .env -f compose.yaml up -d --no-build --force-recreate --wait backend frontend`.
2. **Database rollback:** Use `pg_restore` from the latest verified pre-deployment `.dump` in `/home/cse/lab-inventory-backups/daily/`.
3. **Media rollback:** Restore from `/home/cse/lab-inventory-backups/media-*.tar.gz` into `/app/media`.

---

## 10. Troubleshooting

| Symptom | Likely Cause | Fix |
|---|---|---|
| `502 Bad Gateway` on `7443` | Backend container starting or crashed | Check `docker logs lab_inventory_rest-backend-1` and `docker ps` |
| `403 CSRF verification failed` | `DJANGO_CSRF_TRUSTED_ORIGINS` mismatch | Ensure `https://10.10.218.119:7443` is listed in `.env` and recreate `backend` |
| `535 5.7.8 BadCredentials` on SMTP | Using regular password or wrong `EMAIL_HOST` | Use `EMAIL_HOST=smtp.gmail.com` and a 16-char Google App Password |
| `database disk image is malformed` in tests | Running SQLite directly on Docker bind mount | Copy `/src` to `/tmp/be` inside container before running `manage.py test` |
| Browser shows old UI after deploy | Cached Vite bundle | Hard-refresh (`Ctrl+Shift+R`) or verify `Cache-Control: no-cache` on `/index.html` |
| Image upload fails with `400` | File > 10 MB or invalid format (e.g. SVG) | Upload valid PNG/JPG/GIF/WebP ≤ 10 MB (auto-compressed on save) |
| Department Admin can't see `Edit` on a category | Category has `department=None` (global) | Assign department to that category from Superadmin Catalog or `/admin/` |

---

## 11. Security Hardening Checklist
- Keep `.env` permissions restricted (`chmod 600 .env`) and never commit it to Git.
- Never run `docker compose down -v` in production.
- Never expose `5432` (PostgreSQL) publicly on the host.
- Keep `DJANGO_DEBUG=0` in production.
- Rotate `DJANGO_SECRET_KEY`, DB credentials, and SMTP App Password if ever leaked.
- Keep internal CA private key strictly offline / restricted on the server (only `public/iitbhilai-lab-ca.crt` is served via `/ca.crt`).
- All uploaded media is validated by binary magic bytes and served with `nosniff` + restrictive CSP sandbox headers.
- Periodically review **Audit Logs**, **Active Sessions**, and **Email Logs** in the Superadmin panel / Django Admin.
