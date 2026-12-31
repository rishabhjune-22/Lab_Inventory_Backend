# IIT Bhilai Lab Inventory Management System — Technical Documentation

> **System Version / Release Tag:** `lab-inventory-backend:41d1025-f439d85` · `lab-inventory-frontend:41d1025-f439d85`  
> **Primary HTTPS Endpoint:** `https://10.10.218.119:7443`  
> **Last Updated:** 2026-12-31

---

## 1. System Overview & Architecture

The **IIT Bhilai Lab Inventory Management System** is a multi-department inventory, borrowing, requisition, reporting, and mobile barcode scanning platform built with a decoupled **React SPA** frontend, a **Django 5.2 + DRF** backend, and **PostgreSQL 17**.

```mermaid
flowchart LR
    Browser["Web Browser (Desktop / Mobile)"] -->|HTTPS :7443| Nginx["Nginx Reverse Proxy + SPA Container\n(lab_inventory_rest-frontend-1)"]
    MobileApp["Lab Scanner Android App"] -->|HTTPS :7443/api/v1/*| Nginx
    Nginx -->|"Static SPA (/usr/share/nginx/html)"| SPA["React 19 + TypeScript + Vite"]
    Nginx -->|"/media/* (ro volume)"| Media["lab_inventory_media Docker Volume"]
    Nginx -->|"/api, /admin, /legacy, /static"| Backend["Gunicorn (3 workers) · Django 5.2 + DRF\n(lab_inventory_rest-backend-1 :7001->8000)"]
    Backend --> Media
    Backend -->|"production_database network"| DB["PostgreSQL 17\n(lab_inventory-db-1 :5432)"]
    Backend -->|"STARTTLS :587"| SMTP["Google SMTP (smtp.gmail.com)"]
    Cron1["Cron 00:00 daily"] --> Backup["backup_db.sh -> pg_dump + pg_restore check"]
    Cron2["Cron 09:00 daily"] --> Remind["manage.py send_due_reminders"]
```

### Runtime Topology
| Container | Image / Tech | Ports | Role |
|---|---|---|---|
| `lab_inventory_rest-frontend-1` | Nginx + React 19 / Vite build | `7443 → 443` (HTTPS) | TLS termination, SPA static serving, `/media/` static delivery, reverse proxy to backend |
| `lab_inventory_rest-backend-1` | `python:3.14-slim` + Gunicorn (3 workers) | `7001 → 8000` (HTTP internal/direct) | REST API (`/api/portal/v1/*`), Mobile Scanner API (`/api/v1/*`), Django Admin (`/admin/`), WhiteNoise static assets |
| `lab_inventory-db-1` | `postgres:17-alpine` | `5432` (external Docker network only) | Primary relational store (`lab_inventory`) |

> Ports `7000` (plain HTTP frontend) and `8000` (retired legacy portal) are intentionally closed.

---

## 2. Technology Stack

### Backend (`/home/cse/Documents/Lab_Inventory_Backend`)
- **Python 3.14** (`python:3.14-slim`)
- **Django 5.2.20** + **Django REST Framework 3.18.3**
- **PostgreSQL 17** via `psycopg[binary]` (`3.3.11`)
- **Gunicorn 27.0.1** (3 sync workers, 60s timeout)
- **WhiteNoise 6.12.0** (serves Django admin & static files)
- **Pillow 11.3.0** (EXIF transpose, Lanczos resizing, lossless/high-quality image compression)
- **python-dotenv 1.2.5**

### Frontend (`/home/cse/Documents/Lab_Inventory_Frontend`)
- **React 19.3.1** + **TypeScript 5.9.3**
- **Vite 7.3.8** (build tool; outputs content-hashed bundles into `dist/assets/`)
- **Vitest 3.2.7** (unit tests in `src/api.test.ts`)
- **lucide-react 0.468.0** + custom SVG icon sprite
- **pnpm 11.15.1** via Corepack

### Mobile App (`Lab_Scanner_app`)
- Android app communicating with `/api/v1/*` using Bearer tokens, device binding (`X-Device-Id`), idempotency keys (`Idempotency-Key`), and bundled internal CA certificate (`iitbhilai-lab-ca.crt`).

---

## 3. Repository Structure

### Backend Apps
| App | Purpose |
|---|---|
| `accounts` | Authentication backend, staff/requester/dept-admin profiles, academic hierarchy, dual authorization, single-session tracking, password resets & forced password changes |
| `inventory` | Departments, categories, sub-categories, item types (shared `TYP-XXXXXX` barcodes), stock balances per department, multi-image gallery & auto-compression, stock transactions (`receive`, `issue`, `return`, `repair`), borrowing ledger, audit logs, email logs, reports/CSV/XLSX export |
| `requisitions` | Persistent shopping cart, stock requests, department splitting, partial unit cancellations, requester/staff/dept-admin workflows |
| `scanner` | Mobile scanner device registration, JWT-like session tokens, idempotent mobile issue/return transactions, Web-Issue / Web-Return session linking (account auto-link, pairing code, QR code) |
| `portal` | Unified DRF REST API layer (`/api/portal/v1/*`) consumed by the React SPA |
| `lab` | Django project settings (`settings.py`, `urls.py`, `wsgi.py`) |

### Frontend Files
| File | Purpose |
|---|---|
| `src/main.tsx` | Full SPA router, Auth context, `useResource` hook, `NotificationBell`, `DynamicForm`, all workspace screens |
| `src/api.ts` | Fetch wrapper with CSRF handling, typed API errors, email validator (`@iitbhilai.ac.in`), barcode merge helpers |
| `src/types.ts` | Shared TypeScript interfaces for API payloads |
| `src/styles.css` + `src/theme/style.css` | Responsive desktop/mobile stylesheet, design tokens, print label styles |
| `src/api.test.ts` | Vitest unit tests |
| `nginx/default.conf.template` | Nginx HTTP/HTTPS server configuration, proxy rules, `/media/` hardening, `/ca.crt` download endpoint |

---

## 4. Database Schema & Models

Every domain model implements **soft deletion** (`is_deleted`, `deleted_at`, `deleted_by`) so historical integrity and auditability are preserved. All models are registered in Django Admin (`/admin/`).

### `accounts` App
| Model | Key Fields / Purpose |
|---|---|
| `StaffProfile` | `user` (1:1), `department` (FK), `designation`, `status` (`pending`/`approved`/`rejected`), `is_department_admin` (bool), `reviewed_by`, `reviewed_at`, `review_notes`, soft-delete fields |
| `StaffAccountAction` | Immutable history of staff reviews, activations, deactivations, deletions |
| `RequesterProfile` | `user` (1:1), `recipient` (FK, required), `roll_number`, `email`, `contact_number`, `course`/`course_option`, `branch`/`branch_option`, `specialization`, soft-delete fields |
| `Course` | `name`, `branches` (M2M `AcademicBranch`), `active`, soft-delete fields |
| `AcademicBranch` | `name`, `department` (FK, nullable), `active`, soft-delete fields |
| `Specialization` | `course` (FK), `academic_branch` (FK), `name`, `active`, soft-delete fields |
| `UserSession` | Enforces single active session per user; stores `session_key`, `active_role`, `ip_address`, `device_label`, `logged_in_at`, `last_seen_at`, `ended_at`, `end_reason` |
| `PasswordSecurity` | `user` (1:1), `must_change_password` (bool), `temp_password_set_at`, `temp_password_set_by`, `password_changed_at` |

### `inventory` App
| Model | Key Fields / Purpose |
|---|---|
| `Department` | `code` (unique short code), `name`, `description`, `is_active`, soft-delete fields |
| `Category` | `code`, `name`, `department` (FK, nullable — `None` = global), `description`, soft-delete fields |
| `SubCategory` | `category` (FK), `code`, `name`, `description`, soft-delete fields |
| `Recipient` | Borrower identity (`identifier` = roll/employee ID, `full_name`, `email`, `department`), soft-delete fields |
| `ItemType` | Shared catalog definition across departments (`name`, case-insensitive `key`, `stock_type`: `reusable` or `consumable`, generated `barcode` = `TYP-XXXXXX`), soft-delete fields |
| `ItemTypeImage` | Multi-photo gallery per `ItemType` (`image` FileField under `item-types/<id>/<uuid>.<ext>`, `label`, `sort_order`, `uploaded_by`), soft-delete fields |
| `Component` | Department-level stock balance per `ItemType` (`item_type`, `department`, `category`, `sub_category`, `stock_type`, `available`, `blocked`, `unit`, `location`, `minimum_stock_level`), unique `(item_type, department)` |
| `Borrowing` | Open/closed loan ledger (`component`, `student_roll`, `recipient`, `quantity`, `returned`, `damaged`, `missing`, `issued_by`, `issued_at`, `due_date`, `closed_at`, `remarks`) |
| `Event` | Immutable stock transaction log (`receive`, `issue`, `consume`, `return`, `damage`, `missing`, `repair`) |
| `Operation` | UUID idempotency table (`token` unique) preventing duplicate submissions/double deductions |
| `AuditLog` | System-wide audit log (`actor`, `actor_name`, `actor_role`, `category`, `action`, `target_type`, `target_id`, `target_label`, `department`, `department_code`, `details`, `ip_address`) |
| `EmailLog` | Outgoing email audit trail (`event_type` incl. `ACCOUNT_CREATED`, `ITEM_ISSUED`, `DUE_TODAY`, `REMINDER_5_DAYS`, `RETURN_SUCCESS`, `MANUAL_REMINDER`, `TEMP_PASSWORD`; `status`: `SENT`/`SKIPPED`/`FAILED`; passwords are stored as `[REDACTED]`) |

### `requisitions` App
| Model | Key Fields / Purpose |
|---|---|
| `StockRequest` | Department-scoped requisition (`requester`, `token`, `submission_group`, `department`, `status`: `pending`/`fulfilled`/`rejected`/`cancelled`, `expected_return_date`, `notes`, `handled_by`, `handled_at`, `staff_notes`) |
| `RequestLine` | Individual item line (`request`, `component`, `quantity`, `cancelled_quantity`, `borrowing`, `event`) |
| `Cart` / `CartLine` | Persistent private requester cart with optimistic concurrency `revision` UUID |
| `RequestCancellation` / `CancelledUnits` | Partial or full cancellation audit trail |

### `scanner` App
| Model | Key Fields / Purpose |
|---|---|
| `ScannerDevice` | Registered mobile device bound to a user |
| `ScannerSession` | Mobile auth access/refresh token store |
| `ScannerTransaction` | Idempotent mobile issue/return transaction log |
| `WebScanSession` / `WebScanEvent` | Real-time barcode bridge sessions between Android app and web app (`issue` / `return` modes) |

---

## 5. Authentication, Security & RBAC

### Identity & Email Rules
- **Backend:** `accounts.backends.EmailOrUsernameBackend` accepts **either short username** (`abhigyats`) **or full email** (`abhigyats@iitbhilai.ac.in`).
- **Domain validation:** `inventory.validators.validate_institute_email` enforces `@iitbhilai.ac.in` on signup, creation, and editing for all non-superadmin users (both client-side and server-side).
- **CSRF protection:** Cookie-based session auth with CSRF tokens returned from `GET /api/portal/v1/session/`.

### Single Active Session & Forced Logout
- Logging in from a new browser/device calls `account.register_single_session()`, which terminates any previous active `UserSession` for that user.
- `touch_active_session()` updates `last_seen_at` (throttled to once per 60s).
- `sync_expired_sessions()` reconciles ended/expired Django `Session` rows.
- Admins can inspect active sessions and force-logout users (scoped to own department for Department Admin).

### Temporary Password Reset Flow
- Superadmin (any user) or Department Admin (own-department regular staff & requesters) can set a custom password or generate a random 12-char temporary password (`PasswordSecurity.must_change_password = True`).
- While `must_change_password` is `True`, `PortalView.initial()` returns `403 {"code": "password_change_required"}` on all endpoints except session, logout, and `auth/change-password/`.
- Temporary passwords can be emailed via `POST users/<user_id>/send-temp-password/`; the body is stored as `[REDACTED]` in `EmailLog`.

### Dual Authorization
- A single user can hold both a **Staff / Department Admin / Superadmin** profile and a **Requester** profile.
- On login, users with >1 role receive `requires_role_selection: true` and choose their active workspace.
- Users can switch workspaces at any time via `POST auth/switch-role/`. All queries (`InventoryView`, `RequestsView`, `SearchSuggestionsView`, `PendingRequestsNotificationView`) respect `effective_role`.

### Role-Based Access Control (RBAC) Matrix

| Capability | Requester | Staff | Dept Admin | Superadmin |
|---|:---:|:---:|:---:|:---:|
| Browse items (`In stock` / `Few stocks` / `Out of stock`) | Yes | Yes (exact counts) | Yes (exact counts) | Yes (exact counts) |
| Cart / Request now / Custom request | Yes | No* | No* | No* |
| Cancel own pending request / units | Yes | No* | No* | No* |
| View department inventory & filters | No | Own dept | Own dept | All depts |
| Receive stock & create/edit item types | No | Own dept | Own dept | All depts |
| Release repaired stock | No | Own dept | Own dept | All depts |
| **Issue items & Accept returns** | No | Own dept | **No (403)** | All depts |
| View Item Requests | Own only | Own dept | **View-only** (Own dept) | All depts |
| Fulfill / Reject Item Requests | No | Own dept | **No (403)** | All depts |
| Notification bell (pending requests) | No (403) | Own dept | Own dept | All depts |
| Upload / replace / delete item images | Read only | Yes | Yes | Yes |
| Reports & Analytics + CSV/XLSX export | No | If in Reports group | Own dept | All depts |
| Send manual return reminder email | No | Own dept | Own dept | All depts |
| Approve / manage / delete staff | No | No | Own dept (regular staff only) | All depts |
| Manage requesters (CRUD, deactivate, delete) | No | Read lookup only | Own dept branches | All depts |
| Categories & Sub-categories CRUD | No | Global | Own dept (view global) | All depts |
| Courses / Branches / Specializations CRUD | No | No | Own dept | All depts |
| Departments CRUD & staff dept reassignment | No | No | No (403) | Yes |
| Active sessions & Force logout | No | No | Own dept (excl. admins) | All users |
| Reset / email temp password | No | No | Own dept (excl. admins) | All users |
| Audit logs | No | No | Own dept | All depts |

*\*Available when switching to the Requester role on a dual-role account.*

---

## 6. REST API Reference

### Portal API (`/api/portal/v1/`)

#### Authentication & Session
| Method | Path | Description |
|---|---|---|
| `GET` | `session/` | Current user profile, roles, CSRF token |
| `POST` | `auth/login/` | Login with username or email + password; may return `requires_role_selection` |
| `POST` | `auth/select-role/` | Complete dual-role login selection |
| `POST` | `auth/switch-role/` | Switch active workspace (`staff` / `dept_admin` / `superadmin` / `requester`) |
| `POST` | `auth/change-password/` | Change password (required when `must_change_password=True`) |
| `POST` | `auth/logout/` | End session & record logout audit event |
| `POST` | `auth/signup/<staff\|requester>/` | Public signup (staff requires approval; requester active immediately) |

#### Inventory, Stock & Catalog
| Method | Path | Description |
|---|---|---|
| `GET` | `options/` | Departments, categories, sub-categories, courses, branches, specializations |
| `GET` | `schemas/<kind>/[pk/]` | Dynamic form schema + lookup metadata (`receive`, `issue`, `request-line`, etc.) |
| `GET` | `inventory/[pk/]` | Paginated, sorted stock list; filters: `q`, `department`, `category`, `sub_category`, `has_image` (`without`/`with`), `page`, `page_size`, `sort`, `order` |
| `POST` | `stock/<receive\|issue\|repair\|return>/` | Record stock action (`issue` and `return` blocked for `dept_admin`; `expected_return_date` required when issuing `reusable` items) |
| `GET` | `borrowings/[pk/]` | Open/historical borrowings (filter `all=1`, `roll`, `code`) |
| `POST` | `borrowings/<pk>/send-reminder/` | Manually email return reminder for an open borrowing |
| `GET` | `history/` | Paginated stock event history |
| `GET` | `labels/?ids=1,2` / `barcodes/<pk>.svg` | Printable barcode labels & SVG barcode |
| `GET` | `catalog-overview/` | Summary of components, departments, item types, categories, sub-categories, recipients, academics |
| `GET/POST/PATCH/DELETE` | `catalog/<kind>/[pk/]` | CRUD + soft delete (`department`, `category`, `sub-category`, `item-type`, `component`, `recipient`, `course`, `branch`, `specialization`). Creating a department supports `create_dept_admin`, `admin_email`, `admin_password`. |
| `POST` | `catalog/<kind>/<pk>/restore/` | Restore soft-deleted record |
| `GET/POST` | `item-types/<id>/images/` | List or upload multiple images (auto-compressed via Pillow) |
| `PATCH/DELETE` | `item-types/<id>/images/<img_id>/` | Replace image/label or soft-delete image |
| `GET` | `search-suggestions/?q=...&scope=...` | Live 3+ character autocomplete scoped to `effective_role` |

#### Requisitions, Cart & Notifications
| Method | Path | Description |
|---|---|---|
| `GET/POST` | `cart/` | Get or add item to private cart |
| `PATCH/DELETE` | `cart/<pk>/` | Update quantity or remove cart line |
| `POST` | `cart/checkout/` | Submit cart (splits by department; requires `expected_return_date` for returnable items) |
| `GET/POST` | `requests/` | List scoped requests or create custom request (requires `expected_return_date` for returnable items) |
| `POST` | `requests/<pk>/handle/` | Fulfill or reject request (blocked for `dept_admin`; fulfills using `expected_return_date` or requester's fallback) |
| `POST` | `requests/<pk>/cancel/` · `cancel-units/` · `requests/cancel-all/` | Requester cancellations |
| `GET` | `notifications/pending-requests/` | Pending request count & latest 5 items for notification bell (staff/dept_admin/superadmin) |

#### Administration, Reports & Web Scanner
| Method | Path | Description |
|---|---|---|
| `GET` | `staff/` | Staff profiles, counts, unassigned staff (scoped for `dept_admin`) |
| `POST` | `staff/<pk>/<review\|activate\|deactivate\|delete\|reports>/` | Review/manage staff & Reports group access |
| `POST` | `assignments/<user_id>/` | Superadmin department assignment |
| `GET/POST/PATCH` | `requesters/[pk/]` · `requesters/<pk>/<activate\|deactivate\|delete>/` | Requester CRUD (scoped for `dept_admin`) |
| `GET` | `requester-lookup/<pk>/` | Read-only requester profile + borrowings |
| `POST` | `users/<user_id>/<grant-requester\|revoke-requester\|grant-staff\|revoke-staff>/` | Dual-role management |
| `POST` | `users/<user_id>/reset-password/` | Random temp or custom password reset |
| `POST` | `users/<user_id>/send-temp-password/` | Email active temporary password (redacted in `EmailLog`) |
| `GET` | `active-sessions/` · `POST active-sessions/<pk>/force-logout/` | Monitor & terminate active logins |
| `GET` | `audit-logs/` | Filterable audit log with category counts |
| `GET` | `reports/` · `reports/export/?format=csv\|xlsx` | Department-scoped Reports & Analytics table + exports |
| `POST/GET` | `web-scan/sessions/` · `<uuid>/` · `<uuid>/qr.svg` · `<uuid>/events/` | Web-Issue / Web-Return scanner session bridge |

### Mobile Scanner API (`/api/v1/`)
- `GET scanner/ping/`
- `POST auth/login/` · `auth/refresh/` · `auth/logout/`
- `POST devices/register/`
- `GET departments/` · `inventory/components/lookup/` · `directory/recipients/`
- `POST transactions/issue/` · `transactions/return/`
- `GET transactions/active-issues/` · `transactions/status/<uuid>/`
- `GET/POST web-scan/active/` · `web-scan/pair/` · `web-scan/push/`

---

## 7. Key Services & Optimizations

### Image Auto-Compression (`inventory/services/images.py`)
- Uses **Pillow 11.3.0** inside `_build_safe_file()` on every upload and replace.
- **Magic-byte validation** strictly permits PNG, JPG, GIF, WebP (rejects SVGs & non-image payloads).
- Applies `ImageOps.exif_transpose()`, caps longest edge at **`1600px`** (Lanczos resampling, never upscales).
- Format-preserving compression:
  - JPEG: `quality=85, optimize=True, progressive=True, subsampling=1`
  - PNG: lossless `optimize=True, compress_level=9`
  - WebP: `quality=85, method=6` (skips animated WebP)
  - GIF: `optimize=True` for static images (skips animated GIF)
- Only keeps compressed bytes when strictly smaller than the original.
- Existing images can be batch-compressed via `python manage.py compress_existing_images [--dry-run] [--max-dimension N]`.

### Outgoing Email (`inventory/services/emails.py`)
- Uses shared HTML + plain-text template (`render_email_bundle()`) with a **`DO NOT REPLY`** footer and RFC 3834 auto-generated headers (`Auto-Submitted: auto-generated`, `X-Auto-Response-Suppress: All`).
- Events: account creation, item issued, 5-day return reminder, due-today reminder, return successful, manual reminder button, and temporary password email.
- All sends are logged to `EmailLog` with plaintext temporary passwords replaced by `[REDACTED]`.

### Smooth Frontend Pagination & Filtering
- All paginated endpoints accept `page`, `page_size` (`10`, `20`, `50`, `100`; default `10`), `sort`, and `order` (`asc` / `desc`).
- `useResource()` in `src/main.tsx` preserves previous `data` when only query parameters or `reload()` change, preventing table unmount/flash during pagination, sorting, and filtering.
- Client-side tables use `<ClientPaged<T>>` with `<TableControls>` and `<Pager>`.

### Automated Scheduled Jobs (Cron)
- `0 0 * * *`: `/home/cse/lab-inventory-backups/backup_db.sh` — `pg_dump -Fc`, validates with `pg_restore --list`, stores in `daily/` with 30-day retention.
- `0 9 * * *`: `docker exec lab_inventory_rest-backend-1 python manage.py send_due_reminders` — sends automated 5-day and due-today return reminder emails.

---

## 8. TLS & Reverse Proxy (`nginx/default.conf.template`)

- Nginx terminates TLS on port `443` (published on host port `7443`) using an internal CA certificate (`iitbhilai-lab-ca.crt`) mounted read-only.
- Downloads CA certificate at `/ca.crt` (also bundled in the Android scanner app).
- Serves `/media/` directly from the read-only `lab_inventory_media` Docker volume with `X-Content-Type-Options: nosniff` and `Content-Security-Policy: default-src 'none'; sandbox`.
- Sets `Cache-Control: no-cache` on `index.html` and long-term caching on hashed Vite assets so browser hard-refresh always fetches the latest release.
- Proxies `/api`, `/admin`, `/legacy`, and `/static` to Gunicorn (`backend:8000`) with `client_max_body_size 25M` and `read_timeout 120s`.

---

## 9. Verification & Testing Summary

- **Backend:** **`161` Django tests** (`3` skipped) covering auth, `@iitbhilai.ac.in` validation, dual authorization, Department Admin RBAC & auto-creation, view-only Dept Admin requests, mandatory return dates, notification bell scoping, single active session & force logout, password resets & emails, item images & auto-compression, pagination/sorting, inventory filters, mobile scanner idempotency, and unit cancellations.
- **Frontend:** **`13/13` Vitest unit tests** (`src/api.test.ts`) + strict TypeScript compilation (`tsc -b && vite build`).
