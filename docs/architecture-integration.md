# Current architecture integration

The supplied architecture is implemented in Django using department-scoped quantity balances (`Component`), global shared-barcode item types (`ItemType`), quantity borrowings (`Borrowing`) and atomic audit events (`Event`). Both small components and large equipment use individual quantities and one shared Code 39 barcode per type.

The previous packet and individually serialized equipment features have been removed, including their models, tables, compatibility routes and UI references. Forward migrations convert older installations before removing obsolete tables. See the project README for setup and workflows.

Approved staff operate only on their department. Superadmins operate across departments. Requesters browse all departments; mixed-department submissions split into separate department requests. Staff can issue directly or fulfill requests. Returns record usable, damaged and missing quantities; maintenance releases repaired quantities without erasing history.

The Android scanner API uses the same accounts, department permissions and stock services as the web portal. Repeated shared-barcode scans increment individual quantities. Atomic transactions and idempotency tokens protect stock changes and retries.
