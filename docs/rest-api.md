# Portal REST API

The React client consumes `/api/portal/v1/`. The Django REST Framework API uses JSON request/response bodies, Django session cookies, the existing database and existing domain services. It does not accept raw stock-balance or account-role edits. The scanner's bearer API under `/api/v1/` is intentionally unchanged.

## Authentication and errors

1. `GET session/` returns `{user, csrf}` and initializes the CSRF cookie. `user` is null before sign-in.
2. `POST auth/login/` with `{username, password}` and `X-CSRFToken` signs in using the existing email/username backend. Login rotates CSRF; use the returned token or refresh `session/`.
3. Send cookies and `X-CSRFToken` on every unsafe request, including anonymous signup/login. React uses same-origin cookies, not local-storage access tokens.
4. `POST auth/logout/` ends the browser session. Deactivation also removes staff browser sessions and revokes their scanner sessions.

Pending/rejected/deactivated staff receive their specific message only after the password is verified. Wrong credentials stay generic. Authentication failures return 403 for session authentication; field/domain validation returns 400, forbidden access 403, missing scoped resources 404, replay/uniqueness conflicts 409 and transient database contention 503. Errors are JSON, including CSRF failures and unknown API resources. A 403 with `code: not_authenticated` tells React to return to login.

A failed connection or an unreadable successful response is an uncertain mutation outcome. React freezes stock-form drafts and retains their original UUID; verify history before retrying. Services reject repeated operation tokens. A retry cannot deduct stock twice.

## Resources

All paths below are relative to `/api/portal/v1/` and end with `/` unless shown otherwise.

| Resource | Methods | Access / behavior |
| --- | --- | --- |
| `session/` | GET | Current user/role and CSRF token; anonymous allowed |
| `auth/login/`, `auth/logout/` | POST | Existing credentials / terminate session |
| `auth/signup/staff/` | POST | Existing staff form fields; approval required |
| `auth/signup/requester/` | POST | Existing requester form fields; immediate login |
| `options/` | GET | Departments and active course/branch/specialization hierarchy; anonymous signup data only, no user directory |
| `schemas/<kind>/[<id>/]` | GET | Authorized form metadata: names, labels, field types, initial values, constraints, choices and disabled fields |
| `inventory/`, `inventory/<id>/` | GET | Search `q`, filter `department`, paginate `page`. Requesters browse all department balances; staff are scoped. Staff detail includes borrowing/event history |
| `stock/receive/` | POST | `{token,name,quantity,department,category,stock_type,unit,condition,location,reference}` |
| `stock/issue/` | POST | `{token,department,roll,codes,expected_return_date,remarks}`. Repeated TYP scans add individual units; `TYP-000001 x 3` is also accepted |
| `stock/return/` | POST | `{token,borrowing_id,received,damaged,close_issue,remarks}`. False keeps a partial issue open; true closes it and records missing units |
| `stock/repair/` | POST | `{token,code,department,quantity,remarks}`; release recorded unavailable units |
| `borrowings/`, `borrowings/<id>/` | GET | Staff-only; filter `code` / `roll`; open issues by default, `all=1` for full history |
| `history/` | GET | Staff-only transaction search by roll, recipient name, item name or TYP barcode |
| `labels/?ids=1,2` | GET | Staff-only printable label metadata, deduplicated by global item type |
| `barcodes/<id>.svg` | GET | Staff-only Code 39 SVG using the original generator |
| `catalog-overview/` | GET | Original combined catalog screen: scoped stock/departments, categories and recipient search; academic tables for superadmins only |
| `catalog/<kind>/` | GET, POST | List/create validated catalog entries |
| `catalog/<kind>/<id>/` | GET, PUT, PATCH | Read/update; PATCH preserves unspecified fields. Token is still required |
| `cart/` | GET, POST | Requester's saved cart / add `{token,component,quantity}` |
| `cart/<line>/` | PATCH, DELETE | Absolute quantity autosave `{token,quantity}` / remove `{token}`. Save returns the new cart revision |
| `cart/checkout/` | POST | `{revision,notes}`; rejects stale/repeated checkout; creates one request per department |
| `requests/` | GET, POST | Own requests or department staff queue; create `{token,notes,lines:[{component,quantity}]}` |
| `requests/<id>/handle/` | POST | Staff decision `{decision:fulfill|reject,staff_notes,expected_return_date}` |
| `requests/<id>/cancel/` | POST | Owner cancels remaining units, `{token}` |
| `requests/<id>/cancel-units/` | POST | Owner submits `{token,line_<id>:quantity,...}`; field ownership and remaining limits are checked |
| `requests/cancel-all/` | POST | Owner cancels all pending requests, `{token}`; replay cannot cancel later-created requests |
| `staff/` | GET | Superadmin staff list; search `q`, filter `status` including `inactive` / `all`, history and counts |
| `staff/<id>/review/` | POST | Superadmin `{decision:approve|reject,notes}` for a pending application |
| `staff/<id>/reapprove/` | POST | Superadmin reverses a rejection, `{token,notes}` |
| `staff/<id>/activate/`, `staff/<id>/deactivate/` | POST | Superadmin account access controls, `{token,notes}` |
| `assignments/<user-id>/` | POST | Superadmin `{token,full_name,email,department,designation}` |

Catalog kinds are `component`, `department`, `category`, `recipient`, `course`, `branch`, `specialization`. Department/academic mutations require superadmin access. Staff component forms cannot transfer ownership or rename an established item type. Fields marked disabled by the server remain protected even if a client tampers with JSON. Deletion of catalog/stock/audit records is not exposed.

Schema kinds also include `login`, `staff-signup`, `requester-signup`, `request-line`, `receive`, `issue`, `return`, `repair`, and `assignment`. Public schema access is restricted to signup/login; other schema requests enforce the same role and record scope as mutation requests.

Lists return `{results,count,pages,page}`. Inventory/borrowings use 30 rows, history 50, requests 20 and staff applications 25, preserving the existing screen page sizes. Catalog lists use 30 rows. Inventory includes scoped totals. Request JSON retains original, cancelled and remaining quantities and cancellation history; React hides fully cancelled rows from the active item table.

All mutating stock, cart, catalog, assignment and account-access operations require an explicit UUID `token`. Checkout uses the cart's revision UUID instead. Initial review and request fulfillment use their existing locked state transitions to reject duplicates. The service layer commits balances, actor/timestamps, shortages and audit entries atomically.
