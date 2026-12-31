# IIT Bhilai Lab Inventory Management System — User Manual

> **Portal URL:** `https://10.10.218.119:7443`  
> **Optional CA Certificate Download:** `https://10.10.218.119:7443/ca.crt` *(or proceed past the browser warning on campus LAN)*  
> **Last Updated:** 2026-12-31

---

## 1. Getting Started & Signing In

1. Open **`https://10.10.218.119:7443`** in Chrome, Edge, or Firefox (desktop or mobile).
2. Enter your **username or institute email** (both short username like `abhigyats` and full email like `abhigyats@iitbhilai.ac.in` work) and your **password**.
   - All institute accounts (except the Superadmin account) must use an `@iitbhilai.ac.in` email address.
3. **Single Active Session Policy:** Each account can only be signed in on **one device/browser at a time**. Signing in on a second PC automatically logs out the previous session.

### Dual-Role Accounts
If your account has **both** Staff/Admin and Requester access:
- After signing in, a **Continue as…** screen asks which workspace you want to open (**Superadmin / Staff**, **Department Admin**, **Lab Staff**, or **Requester**).
- While inside the portal, click **Switch to Requester** / **Switch to Staff** at the bottom of the left sidebar anytime to jump between workspaces without signing out.

### First-Time Login with a Temporary Password
If an administrator reset your password with a temporary password:
1. Sign in using the temporary password (from your email or provided by your admin).
2. You are automatically directed to the **Set a new password** screen.
3. Enter and confirm your new password (use the **Show / Hide** buttons to verify), then save to enter your workspace.

### Creating a New Account
- **Requester (Students / Faculty / Staff borrowers):** Click **Create a requester account** on the sign-in page, fill in Name, Roll/Employee ID, `@iitbhilai.ac.in` email, Contact number, select **Course → Branch → Specialization**, and set a password. Requester accounts are **active immediately**.
- **Lab Staff:** Click **Request a staff account**, enter your details and select your **Department**. Your account remains pending until approved by your **Department Admin** or the **Superadmin**.

---

## 2. Requester Guide

When signed in as a **Requester**, you can browse lab equipment across all departments and submit requests.

### 2.1 Available Items (Browse & Filter)
- Open **Available items** from the sidebar.
- Use the **search bar** (live suggestions appear after typing **3+ letters**).
- Filter by **Category**, cascading **Sub category**, and **Image status** (`All items`, `Without image`, `With image`). Click **Clear filters** to reset.
- Sort using **Sort by** + **↑ Asc / ↓ Desc**, and choose **Rows per page** (`10`, `20`, `50`, `100`).
- Click an item's photo to open the full multi-image lightbox gallery (e.g., *With box*, *Without box*).
- **Stock Availability:** Exact unit counts are hidden; items display clear status badges:
  - **In stock**
  - **Few stocks**
  - **Out of stock**

### 2.2 Requesting Items
There are three ways to submit a request:

1. **Request now (single item):**
   - Set **Quantity (units)** and click **Request now**.
   - **If the item is Returnable:** an **Expected return date** selector slides down cleanly across the bottom of the card. Pick your date and click **Confirm request** (or **Cancel**).
   - **If the item is Consumable:** the request submits immediately.
2. **My cart (multiple items / departments):**
   - Click **Add to cart** on any items you need. Your cart badge in the top header updates automatically.
   - Open **My cart**, adjust quantities (auto-saved), or remove items.
   - If your cart contains any **returnable** item, **Expected return date** is **required**.
   - Add optional **Purpose / notes** and click **Submit cart request**. Items from different departments are automatically split into separate department requests.
3. **Custom request:**
   - Open **Custom request** to pick up to 10 items from dropdowns in one form.
   - **Expected return date** becomes mandatory automatically when any selected item is returnable.

### 2.3 My Requests & Cancellations
- Open **My requests** to track status (**Pending**, **Issued**, **Rejected**, **Cancelled**), requested return dates, and staff notes.
- For **Pending** requests, you can:
  - Click **Cancel request** to cancel the whole request.
  - Expand **Cancel units from this request** to reduce quantities for specific items only.
  - Click **Cancel all pending requests** at the top right to cancel all pending requests across all pages.
- Automated email notifications are sent to your registered email when your account is created, when items are issued, **5 days before** the return date, **on the due date**, and when items are returned. *(These emails are marked **DO NOT REPLY**.)*

---

## 3. Lab Staff Guide

When signed in as **Lab Staff**, all inventory, requests, reports, and scans are scoped to your **assigned department**.

### 3.1 Inventory Overview
- **Top KPI Cards:** Available units, On loan, Unavailable units (damaged/awaiting repair), and Missing units.
- **Stock by item type and department:**
  - Search by item name, shared `TYP-XXXXXX` barcode, or department (3+ character suggestions).
  - Filter by **Department**, **Category**, cascading **Sub category**, and **Image status** (`All items`, `Without image`, `With image`) — updates rows smoothly in place without reloading the page.
  - Click any row or barcode to view full stock details, upload/replace/delete multiple photos, inspect borrowing ledger, and view transaction history.
  - Click **Print shared label** to print barcode labels (`A4` print layout).

### 3.2 Receive Stock
- Open **Receive stock**.
- Select an existing **Item type** from the dropdown (auto-fills category, sub-category, stock type, unit, and location) or choose **+ Add new item type...**.
- Enter **Individual units received**, **Condition** (`Usable` or `Damaged / unavailable`), **Location**, and optional receipt reference, then submit.

### 3.3 Managing Item Photos
- Open any item detail page (from **Inventory**) or edit an **Item type** (from **Catalog & recipients**).
- Upload **one or multiple photos** at once (e.g., *With box*, *Without box*) with optional labels.
- Uploaded images are **automatically resized (max 1600px) and compressed without visible quality loss**.
- Replace an image, edit its label, or delete (soft delete) any image. Items with no photos display a clean placeholder graphic.

### 3.4 Issue Items
- Open **Issue items** (or click the quick card from the dashboard).
- **Select Borrower:** Choose the student/employee from the dropdown (`<Roll/ID>-<Name>-<Course>`), or toggle manual entry. Linked requester profiles show contact info and a link to their profile & active borrowings.
- **Add Items (3 ways):**
  1. **Type 3+ letters of the product name** → click a suggestion from the dropdown to add it.
  2. **Scan or type the shared barcode** (`TYP-XXXXXX`).
  3. **Use the Mobile Scanner App** → open the app → **Scan for Web Issue** → link via your account, pairing code, or QR code → scanned barcodes stream directly into the web form.
- Adjust quantities with **− / +** or click **Remove** on each row (`Item Name (TYP-XXXXXX) × qty`).
- **Expected return date:** **Required** whenever any added item is **returnable**; optional for consumables only.
- Add optional remarks and submit. An automated issue confirmation email is sent to the borrower.

### 3.5 Accept Return & Release Repaired Stock
- **Accept return:** Search by roll number or scan barcode (or use **Scan for Web Return** on the mobile app). Select the open borrowing, enter **Actual units received** and **Damaged units**, check/uncheck **Close this issue**, and submit.
  - Usable units immediately return to available stock.
  - Damaged units move to **Unavailable / awaiting repair**.
  - Unreturned units on a closed issue are recorded as **Missing** in history.
  - A return confirmation email is automatically sent to the borrower.
- **Release repaired stock:** Open **Release repaired stock**, enter the shared barcode, department, quantity repaired, and remarks to move units back into available stock.

### 3.6 Item Requests & Notification Bell
- **Notification Bell (top-right header):** Displays a count badge for new pending requests in your department. Click the bell to preview the latest 5 requests and jump directly to them.
- Open **Item requests** to view, search, and filter requests.
- For a **Pending** request:
  - The requester's requested return date is shown and pre-filled.
  - **Expected return date** is mandatory when issuing any returnable item.
  - Click **Issue requested items** to deduct stock and issue immediately, or **Reject request** with optional notes.

### 3.7 Reports & Analytics *(if assigned the Reports/Analytics group)*
- Open **Reports & analytics** from the sidebar.
- Filter by date range, department, category, sub-category, status, or borrower.
- Click **Send reminder** next to any open borrowing to manually send a return reminder email.
- Export the filtered table to **Excel (`.xlsx`)** or **CSV**.

### 3.8 Catalog & Recipients
- Manage **Item types** (including switching Returnable/Consumable category), **Categories**, optional **Sub categories**, **Components**, and **Recipients** (borrower directory).
- Deleting records asks for confirmation and performs a **soft delete** (`is_deleted = True`) so history stays intact. Deleted item types can be restored from the **Deleted item types** section.

---

## 4. Department Admin Guide

Department Admin accounts (such as `dept_cse@iitbhilai.ac.in` for CSE) manage their department's people, catalog, sessions, and audit logs — **without issuing or returning stock**.

### What Department Admins CAN Do
- **Inventory & Stock:** View department stock (with Category / Sub-category / Without-image filters), **Receive stock**, **Release repaired stock**, **Create/edit item types**, and manage item photos.
- **Item Requests (View-Only):** Receive **Notification bell** alerts for new pending requests in their department and view all pending/historical request details. *(**Issue requested items** and **Reject request** buttons are disabled/hidden for Department Admins.)*
- **Reports & Analytics:** Full department-scoped reports, manual **Send reminder** emails, and CSV/Excel exports.
- **Department Admin Panel (`/accounts/dept-admin/` or `/accounts/superadmin/`):**
  - Approve or reject pending **staff signup requests** for their department.
  - Activate/deactivate, soft-delete, grant/revoke **Reports/Analytics** access, grant/revoke **Requester** access, and **reset / email temporary passwords** for regular staff in their department.
  - Manage **Categories** and **Sub categories** belonging to their department (global categories appear read-only).
  - Manage **Courses**, **Branches**, and **Specializations** for their department.
- **Requesters:** Create, edit, activate/deactivate, soft-delete, and reset/email temporary passwords for requesters under their department's branches.
- **Active Sessions:** Monitor live logins for regular staff and requesters in their department and **Force logout** any session.
- **Audit Logs:** Monitor every login, stock, catalog, request, and admin operation within their department.

### What Department Admins CANNOT Do
- Cannot **Issue items** or **Accept returns** (menu items hidden; direct links blocked).
- Cannot fulfill or reject **Item requests**.
- Cannot create/edit/delete **Departments** or reassign staff between departments.
- Cannot manage **Superadmin** or other **Department Admin** accounts.

---

## 5. Superadmin Guide

The **Superadmin** has full institute-wide access across all departments.

### 5.1 Creating a Department & Auto-Creating Its Department Admin
1. Go to **Superadmin → + Create department**.
2. Enter the department **Name**, **Code** (e.g., `EE`), and optional description.
3. Keep **Create Department Admin account** checked:
   - Leave email blank to auto-create `dept_<code>@iitbhilai.ac.in` (e.g., `dept_ee@iitbhilai.ac.in`), or enter a custom `@iitbhilai.ac.in` email.
   - Leave password blank to auto-generate a secure temporary password (forced change on first login), or enter a custom password.
4. Click **Create department**. Save/copy the displayed **sign-in email & temporary password** from the confirmation card.

### 5.2 Staff, Role Grants & Password Resets
- Approve/reject staff, assign/change staff departments, grant/revoke **Reports/Analytics** group access.
- **Dual Role Access:** Click **Grant Requester** on a staff row (or **Grant Staff** on a requester row) to enable workspace switching for that user.
- **Reset Password:** Click **Reset password** on any user row to either:
  - Generate a **random temporary password** (user must change it on next login) — includes a **Send via email** button to deliver it securely in the standard email format.
  - Set a **custom new password**.
- **Soft Delete & Restore:** Deleting departments, staff, requesters, item types, categories, sub-categories, branches, courses, or specializations always prompts for confirmation and sets `is_deleted = True`. Archived departments and item types can be restored from the UI or Django Admin.

### 5.3 Monitoring & Governance
- **Notification Bell:** Shows pending request counts and previews across **all departments**.
- **Active Sessions:** Filter by **All**, **Superadmins**, **Dept Admins**, **Lab staff**, or **Requesters**, inspect IP/device/last active time, and **Force logout** any session.
- **Audit Logs:** Filter by category (`auth`, `stock`, `catalog`, `request`, `admin`, `scanner`), department, action, or free-text search.
- **Django Admin (`/admin/`):** Every database model is registered with soft-delete support, bulk force-logout for `UserSession`, `is_department_admin` toggle on `StaffProfile`, and `department` scoping on `Category`.

---

## 6. Mobile Scanner App (`Lab_Scanner_app`)

1. Sign in on the Android app using the same staff/superadmin credentials (the internal CA certificate is bundled in the app).
2. Choose either:
   - **Direct Mobile Issue / Return:** Scan barcodes offline/online, verify recipient, provide **expected return date** for returnable items, and submit.
   - **Scan for Web Issue / Web Return:** On the web app's **Issue items** or **Accept return** page, start a scan session (auto-links to your logged-in account, or enter the pairing code / scan the QR code in the app). Every barcode scanned in the app appears immediately on your web screen.

---

## 7. Quick Troubleshooting

| Issue | Solution |
|---|---|
| Browser shows "Not secure" / certificate warning | Normal on campus LAN if CA isn't installed; click **Advanced → Proceed**, or install `https://10.10.218.119:7443/ca.crt` as a trusted root CA once. |
| "You have been signed out" unexpectedly | Someone signed in with your account on another device (single active session policy) or an admin force-logged you out. |
| Old UI still shows after an update | Hard-refresh the browser (`Ctrl+Shift+R` on Windows/Linux, `Cmd+Shift+R` on Mac). |
| Cannot submit request / issue returnable item | Select an **Expected return date** — mandatory for all returnable items. |
| Missing **Issue items** / **Reject** buttons | You are signed in as a **Department Admin** (view-only on Item Requests; cannot issue/return). |
