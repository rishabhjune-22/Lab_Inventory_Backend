# React + Django REST Framework migration report

Historical verification record before the repository split. For the completed GitHub push and production release, see the [deployment report](split-deployment-report.md).

Completed locally on 14 December 2026. The primary staff, superadmin and requester portal is now React with TypeScript, backed by Django REST Framework JSON APIs. Production was not deployed, and no changes were pushed to GitHub during this migration task.

The original UI is restored in React: the same stylesheet, SVG icons, sidebar, header/cart icon, authentication layout, combined administration/catalog screens, forms, tables and responsive layouts. No redesign is intended. A same-data comparison of 20 original-template/React page pairs at desktop and mobile widths passed all 40 comparisons, with identical page dimensions and a maximum changed-pixel ratio of 0.059%.

The migration preserves the latest agreed inventory design: individual quantities and a shared `TYP-…` Code 39 barcode per item type, across departments. It does not restore retired five-piece packets, per-unit equipment records or legacy loans.

## Implementation

| Layer | Result |
| --- | --- |
| Frontend | React 19, strict TypeScript, Vite, responsive UI using the existing design system, client-side navigation, dynamic forms, scanner entry, live cart autosave and printable labels |
| Browser API | DRF class-based resources under `/api/portal/v1/`, JSON parsing/rendering, serializers, authorized form metadata, pagination and scoped resources |
| Authentication | Existing Django accounts, approval rules, session cookies and CSRF protection; no new user store, password migration, JWT conversion or local-storage credentials |
| Business rules | Existing `accounts.services`, `inventory.quantity`, catalog services and requisition/cart services remain authoritative; Django form validation is reused through a DRF serializer adapter |
| Database | Existing models, IDs and tables remain in use. No schema migration was introduced by the REST conversion. SQLite and PostgreSQL both verified |
| Android compatibility | Existing `/api/v1/` scanner endpoints and bearer/session contracts retained; original scanner regression tests pass |
| Deployment files | Multi-stage Node/Python Dockerfile, locked frontend dependencies, hashed static assets, shared-volume collection at startup, same-origin Nginx proxy with browser host/port preserved |

```mermaid
flowchart LR
    React[React + TypeScript portal] -->|JSON + session cookie + CSRF| DRF[Django REST Framework portal API]
    DRF --> Validation[Existing forms and domain services]
    Scanner[Existing Android scanner API] --> Validation
    Compatibility[Compatibility template screens] --> Validation
    Validation --> DB[(Existing SQLite or PostgreSQL database)]
```

The regular browser paths such as `/`, `/accounts/login/`, `/accounts/superadmin/`, `/requester/`, `/issue/`, `/return/`, `/history/` and `/catalog/` load React. Existing department/education/assignment editor URLs have React equivalents or aliases. Django's built-in admin remains at `/admin/`. Current quantity-based template pages are retained under `/legacy/` for rollback and parity testing; normal React navigation never submits to them.

The [REST API contract](rest-api.md) documents endpoints, payloads, role restrictions, CSRF, replay protection, pagination and errors. The [README](../README.md) contains setup, build, migration, account creation, run and test commands.

## Functionality parity

| Area | Preserved behavior and verification |
| --- | --- |
| Signup and login | Staff name/email/department/designation/password with approval; requester name/roll/email/course/branch/specialization with immediate login; synchronized academic selectors; explicit pending/rejected/deactivated messages after correct password |
| Staff administration | Approve/reject, revert rejection and approve, activate/deactivate, assign departments, retain historical reviews, revoke browser/scanner sessions, require fresh login after activation, protect superadmin accounts |
| Inventory | Search by name, TYP ID and department; staff see their department; superadmins see all; requesters browse all departments; available/issued/unavailable/missing totals and existing page sizes |
| Incoming stock and labels | Atomic receipts in individual quantities, fixed stock type/unit per department, shared Code 39 barcode retained on repeat receipts, department-scoped labels and one label per shared type |
| Direct issue | Staff and superadmin can issue without a request; repeated scans increment units; typed quantities and due dates; stock and borrower/audit records commit together; insufficient stock rolls back the entire operation |
| Return and repair | Actual received/damaged quantities, partial open returns, final shortage attribution, closed-issue duplicate rejection, damaged units unavailable, audited release of repaired stock, keyboard/equipment history |
| Requester catalog | In stock at 10+, Few stocks at 1–9, Out of stock at zero; zero-stock actions disabled; server independently checks every request |
| Cart | Add/increment/remove, persistent per-user cart, autosave without refresh, 19+ quantities, stable stock badge, checkout blocked during failed/pending saves, fresh revision after autosave and stale/replayed checkout rejection |
| Requests | Immediate and custom multi-line requests, department splitting and `REQ-<CODE>-<ID>` references, department queues, fulfill/reject, remaining-unit fulfillment and direct issue |
| Cancellation | Cancel entire request, selected units from one or more lines, cancel all pending requests, ownership/CSRF/token protection, fully cancelled rows hidden from active item tables, cancellation history retained |
| Catalog and academics | Department/category/recipient/item-type creation and editing; courses, branches and specializations; active options and course mappings; immutable item identity and protected department ownership |
| History | Search by borrower, recipient name, item and shared barcode; staff/date/quantity/missing quantities and audit notes retained |

There are no intentional business-rule changes. Client navigation and rendering changed to React; server-side decisions still use the established services. Compatibility tests and new API/browser tests verify the latest quantity architecture rather than the retired packet model.

## Verification results

| Check | Result | Evidence |
| --- | --- | --- |
| Django regression + REST integration, SQLite | **139 passed** | [SQLite log](verification/backend-sqlite.txt) |
| Same Django suite, PostgreSQL 17 | **139 passed** | [PostgreSQL log](verification/backend-postgresql.txt) |
| Frontend unit tests | **8 passed** | [Frontend tests](verification/frontend-tests.txt) |
| TypeScript check and production Vite build | **Passed** | [Build log](verification/frontend-build.txt) |
| Frontend formatting check | **Passed** | [Formatting log](verification/frontend-format.txt) |
| Real Chromium browser, disposable SQLite pilot | **21 workflow checks passed** | [Browser log](verification/browser-sqlite.txt), [machine results](verification/sqlite-browser-results.json) |
| Real Chromium browser, PostgreSQL + Gunicorn + WhiteNoise, debug disabled | **21 workflow checks passed** | [Browser log](verification/browser-postgresql.txt), [machine results](verification/postgresql-browser-results.json) |
| Django configuration and migration drift | **No issues / no model changes** | `manage.py check`, `manage.py makemigrations --check --dry-run` |
| Original UI visual parity, 1440 px and 390 px | **40 comparisons passed**, identical dimensions; maximum differing pixels 0.059% | [Comparison log](verification/original-ui-parity.txt), [measurements](verification/original-ui-parity.json) |
| Data preservation | **Verified** | Existing user/profile, inventory, borrowing, event, request and cart table contents compared with the saved pre-migration-workflow backup; protected handoff snapshot in `backups/rest-migration-handoff-*.sqlite3` |

The 139 Django tests include the previous 116 tests plus 23 REST-specific tests, including role-scoped catalog overview coverage. The browser suite performs 32 state-changing REST requests per run, across staff, superadmin and requester sessions, with **zero JavaScript exceptions** and **no legacy form submissions**. Browser fixtures and PostgreSQL clusters are isolated from the existing database and production server.

The browser runs also verify failure recovery:

- A lost cart save response blocks checkout, retains the stock indicator and allows an explicit retry.
- An issue is allowed to commit while its response is deliberately lost. React freezes the original draft and retains its operation UUID. Retrying produces a replay conflict; available stock decreases once and one issue event exists.
- Deactivating a logged-in staff account prevents the next API action and returns the React client to login. Reactivation permits only a fresh login.

Migration defects caught and corrected during testing included missing native select defaults, an autosave/checkout revision mismatch, strict JSON validation, JSON CSRF failures, partial catalog PATCH preservation and authenticated deep-link behavior.

## Screenshots

All screenshots use synthetic data from disposable test databases. The screenshots below show the restored original design rendered by React.

Original/React comparison examples: [original desktop inventory](verification/inventory-1440-original.png), [React desktop inventory](verification/inventory-1440-react.png), [original mobile catalog](verification/requester-390-original.png), [React mobile catalog](verification/requester-390-react.png).

- [Superadmin staff controls and history](verification/superadmin-desktop.png)
- [Requester cart and stock indicators](verification/requester-cart.png)
- [Requester mobile layout](verification/requester-mobile.png)
- [Staff transaction history](verification/staff-history.png)

## Run and reproduce

```sh
. .venv-local/bin/activate
python -m pip install -r requirements-dev.txt
corepack pnpm --dir frontend install --frozen-lockfile
corepack pnpm --dir frontend build
python manage.py migrate
python manage.py collectstatic --noinput
./run-local.sh
```

Open `http://127.0.0.1:8000/` with existing credentials. For a fresh installation only, create a superadmin with `python manage.py createsuperuser`. Preserve an existing `.env` and database.

```sh
python manage.py test lab accounts inventory requisitions scanner portal
corepack pnpm --dir frontend test
python -m playwright install chromium
python frontend/e2e/run.py
PORTAL_BROWSER_SCRIPT=frontend/e2e/visual_parity.py python frontend/e2e/run.py
```

The browser runner owns a temporary database/server and removes them afterward. It can also target an explicitly disposable PostgreSQL database through `PORTAL_E2E_DATABASE_URL`; use `PORTAL_E2E_PRODUCTION=1` for Gunicorn/WhiteNoise. Fixture loading refuses ordinary production database names. See the README for details.

## Practical limits and release status

- Chromium desktop and a 390-pixel mobile viewport were exercised. Firefox, Safari, physical printing and physical scanner hardware were not newly tested. Keyboard-style repeated scans and Code 39 SVG delivery were tested; the Android source/protocol was unchanged.
- The Docker build files were updated, but a complete container image build was **not executed** because this workstation has no Docker executable. The same React production build and Django application were exercised with PostgreSQL, Gunicorn and WhiteNoise outside a container. A Docker build/Compose smoke check is still required before a production rollout.
- The migration is built and verified locally. It has **not** been committed, pushed or deployed by this task. Production data was not accessed or modified during testing. Fetch and integrate collaborator changes before preparing a deployment commit.
- Deployment should retain the external PostgreSQL volume and `.env`, back up data/image state, build the new frontend/backend image, refresh shared static assets and verify the React/API routes. Existing browser tabs should reload after the cutover. The compatibility UI is available for rollback; no stock-model downgrade is required.
