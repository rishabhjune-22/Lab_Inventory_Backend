# IIT Bhilai Lab Inventory

Django templates, PostgreSQL (with optional SQLite mode) and Django authentication for a staff/requester inventory portal. Stock is counted as individual pieces or units for **all** item types, including LEDs, transistors, keyboards and monitors.

## Setup and run

### Docker + PostgreSQL (recommended)

Copy `.env.example` to `.env`, set `DJANGO_SECRET_KEY` and database credentials, and start the stack:

```sh
cp .env.example .env
docker compose up --build -d
docker compose exec web python manage.py createsuperuser
```

Open http://127.0.0.1:8000/. The container entrypoint waits for PostgreSQL, runs migrations automatically, and serves the app via Gunicorn and WhiteNoise.

### Local Python setup

Python 3.10+ and Django 5.2 (configure `POSTGRES_*` or `DATABASE_URL`, or set `DJANGO_DB_ENGINE=sqlite3` for a local SQLite file):

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver 127.0.0.1:8000
```

Open http://127.0.0.1:8000/. There is no preset password. On this workstation Django is already available to system `python3` if the original empty virtual environment cannot install packages.

## Upgrade from packet / individual equipment tracking

A protected pre-upgrade database backup is in `backups/before-quantity-*.sqlite3`. Before upgrading another installation, back up its database, stop writes, run `python manage.py migrate`, restart the server, and reload open browser tabs.

- Each catalogue item type has a global `TYP-000001` Code 39 barcode. Identically named types share it across departments. Department stock balances remain separate and staff access remains restricted to their assigned department.
- Available five-piece packets convert to five individual units. Usable pieces in incomplete packets and recorded loose spares become available units. Damaged/maintenance equipment converts to unavailable quantity. Issued stock stays out of the available balance.
- Borrowings are converted with original borrower, staff, timestamps, returned quantities and missing quantities. The retired `Item` and `Loan` tables and their links are then removed. Quantity transaction history, accounts and academic selections remain intact. A protected `backups/before-legacy-removal-*.sqlite3` snapshot precedes this cleanup.
- Saved carts and request lines convert packet quantities to individual pieces: **one old packet in a cart becomes five individual pieces**, not one. Equipment quantities remain individual units. Cart revisions change so stale checkouts are rejected.
- New issues, receipts and carts use component balances and quantities. New stock does not create per-packet or per-unit item records. Print the new shared labels; old PKT/EQP/BAT codes are historical references, not active scan codes. Old packet/unit lookup and refill routes have been removed.
- The conversion is intentionally irreversible after new quantity transactions. Restore the complete backup to roll back; do not unapply the conversion migration against an active quantity ledger.

## Shared barcode workflows

**Receive stock:** use Receive stock to enter the item name, department, individual quantity, unit, condition and optional receipt reference. Additional receipts keep the same barcode. 100 transistors mean 100 individual pieces and one shared item-type label. Three keyboards mean three units and one shared Keyboard label. Labels state “1 scan = 1 individual unit.” Returnable and consumable stock retain their distinct return policies.

**Issue:** enter the student roll / employee ID and scan the shared barcode. Repeated scans increment quantity: three scans of Keyboard produce `TYP-000001 x 3` and issue three keyboards. Quantities can also be typed/edited in the review list. Confirm once to commit all stock deductions, borrower records and transaction events together. Insufficient or foreign-department stock rejects the entire issue. A repeated submission token cannot deduct stock twice. Superadmins select an issuing department when the same barcode has stock in several departments.

**Return:** search by common barcode and borrower roll number, select the specific open issue, and record actual units received and how many are damaged. Usable received units immediately increase available stock; damaged units increase unavailable stock. Leave Close unchecked to accept a partial return while keeping the remainder on loan. Closing records unreturned units as permanently missing against that borrower and issue. Closed issues cannot be returned again. The same barcode can have many open borrowings; staff must select the correct borrower/issue.

**Repair:** Release repaired stock moves a recorded quantity from unavailable to available with staff, date and notes. This never erases historical damage or shortages. Packet refill is retired.

**History:** search roll number, recipient name, item name or shared barcode. New events show individual quantities, staff and timestamps. Item detail shows borrowings, usable returns, damaged returns, missing units and outstanding quantities.

## Requester portal

Requesters sign up with name, roll number, email, Course → Branch → optional Specialization and password. They can log in immediately without approval and browse all departments.

- Each card represents one item type in one department. Quantity is an individual count for both small components and large equipment.
- Availability: **In stock** at 10+, **Few stocks** at 1–9, **Out of stock** at zero. Zero stock disables quantity, Add to cart and Request now. The server independently validates stock.
- Repeated Add to cart increases that item type’s saved quantity. Quantity changes save automatically. The header cart badge counts individual requested units.
- Add/remove, quantity save, checkout, immediate/custom requests and cancellation update in place. Failed saves show an error and block checkout. With JavaScript disabled, ordinary forms work and a quantity save control appears.
- A cart may contain up to 100 department/item-type combinations. Custom request forms support up to 10 rows. Carts and pending requests do not reserve stock; staff fulfillment checks it again.
- In **My requests**, expand **Cancel units from this request**, enter cancellation counts for one or more items (zero leaves an item unchanged), and select **Cancel selected units**. Original quantities stay visible alongside cancelled and remaining quantities. Every cancellation records its requester and timestamp. Staff fulfillment issues only the remainder. Cancelling every remaining unit automatically closes the request. Quantity cancellations are atomic, ownership/CSRF protected, and duplicate submission tokens cannot cancel twice.
- Requesters can also cancel an entire pending request or cancel all their pending requests across all pages. Cancellation keeps history and never changes stock. Issued/rejected requests cannot be cancelled.
- Mixed-department submissions are automatically split into independent requests, one per department. Each department’s staff sees and handles only its own request. Requesters and superadmins see all parts, each with a separate reference and department label. References use `REQ-<DEPARTMENT CODE>-<existing numeric ID>`, e.g. `REQ-CSE-000001`; numeric IDs are preserved. Historical mixed requests use `MIXED`, and unassigned stock uses `UNASSIGNED`. Pending mixed requests created before this change are migrated without changing quantities or stock; completed request histories remain intact. Staff and superadmins can also issue directly without an incoming request.

## Accounts and academic administration

Create departments in the superadmin panel. Staff signup asks name, email, department, designation and password; a superadmin approves staff before login. Login itself uses email/username and password only. Approved staff see only their assigned department. Superadmins manage all departments and staff assignments.

In the superadmin staff list, rejected applications offer **Revert rejection & approve**. Approved staff offer **Deactivate account** / **Activate account**; the **Deactivated staff** filter finds inactive accounts. Deactivation revokes web and scanner sessions, and reactivation requires signing in again. Review and access actions retain the actor, date and notes in **Account history**. Existing reviews are preserved by the upgrade migration. These controls cannot change superadmin accounts.

Superadmins maintain Courses, Academic branches and Specializations. Requester selection is synchronized Course → Branch → Specialization, with server-side validation of valid active combinations. Existing requester details and passwords are preserved.

```sh
python manage.py import_iitbhilai_academics --dry-run
python manage.py import_iitbhilai_academics
```

The reviewed official snapshot includes 11 departments, 25 branches, 7 programme options and 39 specialization choices. See [source links and mapping notes](docs/iitbhilai-academic-catalog.md). Imports are repeat-safe and preserve existing IDs and disabled options.

## Demo stock

An existing active superadmin is required:

```sh
python manage.py seed_demo_inventory --department CSE --department ME
```

Adds explicitly marked DEMO components and individual quantities without adding users or requests. Existing seed markers are honored, so rerunning never replaces migrated stock or resets quantities.

## Verification

```sh
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test accounts inventory requisitions scanner
```

Active tests cover shared barcodes, arbitrary individual receipts, repeated scanner Enter, quantity issues/returns for both LEDs and keyboards, duplicate submissions, atomic rollback, damaged stock, repairs, shortages, concurrent issue protection, department access, carts, immediate/custom requests, cancellation, staff approval, signup synchronization, academic import and upgrade preservation. Real scanner and autosave JavaScript execute under Node when installed.

Migration tests upgrade an independent temporary database, checking legacy stock, open/closed loans, shortage history, carts, requests, course text and password hashes. The upgrade test also verifies that retired packet/unit tables and fields are removed. Historical migration files remain necessary for upgrades; they do not expose retired features.

Change `DJANGO_SECRET_KEY`, disable debug (`DJANGO_DEBUG=0`), and configure `DJANGO_ALLOWED_HOSTS` / `DJANGO_CSRF_TRUSTED_ORIGINS` before deployment. Stock type/unit are explicit per department. Borrower quantities replace physical unit identity; new equipment is not tracked by individual asset tag. Old per-unit asset metadata is available only in pre-removal database backups.

## Scanner API

The Django scanner API is included and tested. Android app source and binaries are excluded from this GitHub release.
