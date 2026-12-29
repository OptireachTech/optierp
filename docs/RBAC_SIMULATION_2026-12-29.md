# RBAC simulation — 2026-12-29

> **For:** whoever owns access management and privacy (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md,
> docs/PRIVACY_IMPLEMENTATION_PLAN.md). **Status:** run on 28–29 Dec 2026 against a throw-away copy of
> the demo database at migration `0155_mobile_sign_in`. The demo database `erp` was not written to.
> **Update 29 Dec:** F1 fixed (uncommitted) and `erp`'s history checked: nothing was lost there. F2–F6 open.

## Verdict

Role-based access control holds. Across about 37,000 checks, no role reached anything its permissions do
not grant. No role was refused anything its permissions do grant. No company could see another
company's data, and no token trick worked.

The problems are around it, not in it:

- **F1 (high, now fixed): saving a master record through the generic form erased personal data.** It
  hit a customer's email, a supplier's email and a bank account number. Reproduced, fixed, and never
  happened on `erp`.
- **F2 (medium): field masking is inconsistent.** One path masks personal data from everyone but the
  owner. The other path masks it from no one. A read-only CS Trainee sees directors' DIN and PAN.
- F3–F6 (low): a few lookup gaps, a delete right no manager holds, an unused "amend" right, and duplicate
  permission rows.

## How it was run

- **Database.** Backup `backups/erp-at-0154-2026-12-28` restored to a private PostgreSQL 18 server
  (port 5547), migrated to 0155, then `python -m scripts.seed_demo_accounts`.
- **Servers.** A separate backend on 127.0.0.1:8010 with the login rate limit and scheduler off, mail sent
  to a dead port and no capture keys. A throw-away Vite on 127.0.0.1:5180 proxied to it. A marker name set
  only on the copy confirmed the browser reached the copy.
- **Expected rights.** Read from the copy's `role_permissions` with a separate re-implementation of the
  applicable-rows rule (`app/core/permissions.py`), with System Manager as superuser. Mango had no role
  customisations.
- **Who.** 30 login contexts:
  - the 16 one-role Mango logins;
  - Maya (four managers), Sara (Sales and Stock User), Karan (Sales User, own documents only);
  - Practice Manager, Staff and Article in Verma & Co;
  - Practice Viewer and Practice Preparer in Lotus;
  - Delegated CA Bookkeeping and Delegated CA Preparer in Rose Bakery, and Delegated CA Bookkeeping in
    Deccan Foods (Kapoor);
  - Delegated CS Secretarial in Mango;
  - Company Secretary and Sales User, and CS Associate, in OptiReach Demo.
- **Scripts.** In the session scratchpad (`introspect.py`, `sim_routes.py`, `sim_handlers.py`,
  `sim_flows.py`, `sim_ui.mjs`, `sim_extra.py`, `masked_save.py`, `drift.py`). Not committed.

## Results by layer

| Layer | What | Size | Result |
|---|---|---|---|
| Static | Copy's global permission rows vs `scripts.seed.seed_permission_matrix()` | 34 roles, 1,029 rows | Identical, apart from duplicate rows (F6) |
| Static | RBAC unit tests: catalogue, route gating, role classification, route access map, document buttons, scopes, team access, member levels, customisation, descriptions, demo accounts, RLS and sensitivity coverage | 106 tests | All pass |
| A. Every guarded route | Each of the 754 routes that declare `require_permission` / `require_any_permission`, called by every context. Random path ids and a body that can never validate, so an allowed call stops at 404/422 and changes nothing; a refused one stops at 403 | 22,620 calls | 16,404 refused as expected; 6,130 allowed as expected. **0 leaks, 0 wrong refusals, 0 errors.** 86 refusals come from deliberate second rules: practice screens are for partners of a practice, and audit "generate" also needs create on documents |
| B. Checks inside handlers | `/auth/me/access` and `/auth/permissions/{doctype}` for all 125 catalogue doctypes; `/meta`; the metadata engine (42 masters × list/get/create/update/delete); the analytics catalogue and all 78 reports (run and export); 13 print formats; owner-only and platform screens | 30 contexts, ~12,000 calls | What the UI is told equals the database for every context. Masters, reports and print all as expected. Team, roles, access review and member admin: owners only. Platform screens: nobody (no platform admin in the set). Advisor screens: owner and Accounts Manager (plan D3) |
| C. Real work | 12 transaction documents (quotation through payment entry). Templates cloned from Mango's own documents; sales order and delivery note built from the quotation. Per login: read, edit, submit and cancel an owner's document, delete an owner's draft, create and edit and delete its own | 19 logins, 1,530 steps | All as expected: 427 done, 1,078 refused. Karan sees only what he raised (quotations 5 of 58, sales orders 2 of 47, delivery notes 2 of 48, sales invoices 2 of 95); anything else by id is "not found"; Sara, same role and no scope, sees all. Switching into a company without a role: 403. Another company's records by id: 404 |
| D. Browser | Real Vue app per login: launcher tiles vs server module levels; 24 screens via the router (open vs "No access"); Submit / Cancel / Cancel entry on real documents | 19 logins, 456 navigations | Tiles, route guard and buttons match for all 19. Three screens open but load a lookup the role cannot read (F3) |
| E. Sessions and tokens | Role removed mid-session; role changed mid-session; token with roles edited, token signed with another key, unsigned (`alg: none`) token | — | Removed: same token 200 → 401 `ERR_COMPANY_ACCESS_ENDED` → 200 when restored. Stock Manager to Stock User: cancel 404 → 403 → 404. All forged tokens: 401 |

The row-level-security suite (`tests/rls`, access-related files) is in "RLS test run" below.

## Findings

### F1 — High: the generic master form erases personal data on save

`GET /registry/{slug}/{id}` masks personal-data fields to `null` for a caller without `can_read_pii`.
`frontend/src/views/generic/GenericFormView.vue` `save()` sends the whole model back. `PATCH
/registry/{slug}/{id}` (`app/services/registry.py` `update_document`) writes what it is given, so the masked
`null` replaces the stored value.

No role row grants `can_read_pii` or `can_read_restricted` (0 of 1,029). Every non-owner who edits one of
these masters is affected:

| Master | Personal-data fields | Can edit while masked |
|---|---|---|
| `/m/customer` | email | Accounts Manager, Sales Manager, Sales User (+ practice/delegated mirrors) |
| `/m/supplier` | email | Accounts Manager, Purchase Manager, Purchase User |
| `/m/contact` | email, mobile, phone | Sales Manager, Sales User |
| `/m/address` | address lines, pincode | Sales Manager, Sales User |
| `/m/bank` | bank name, SWIFT | Accounts Manager |
| `/m/bank-account` | account number, IBAN | Accounts Manager |

Reproduced on the copy, then restored:

- Sales Manager saved Umbrella Traders unchanged → `umbrellatraders@example.com` became NULL.
- Accounts Manager saved a bank account → account number became NULL.
- Purchase Manager saved a supplier → email became NULL.
- Sales Manager saving an address → 409 "A record with these values already exists"; the address cannot
  be edited at all.

**Fixed on 29 Dec (uncommitted):**

- Server: `update_document` (`app/services/registry.py`, `_keep_masked_values`) drops from an update the
  empty values (null or "") of every field the caller cannot read, so the stored value stays. The rule
  for what is hidden is the same function that masks reads (`is_masked` in `app/services/audit.py`). A
  value the caller types is still written, as on create; clearing a field needs someone who can see it.
  Child rows are not covered, and no registered child table has a sensitive field (a unit test holds
  that).
- Screens: the master form (`GenericFormView.vue`) and the inline Address/Contact editor on a customer
  or supplier (`LinkedRecords.vue`, which had the same fault) now send only the fields the user changed
  (`frontend/src/utils/changedFields.ts`). Saving with nothing changed sends nothing.
- Tests: `tests/integration/test_registry_masked_save.py` (4, through the API) and
  `tests/unit/test_registry_masked_update.py` (5). With the server fix switched off, 3 of the 4 API
  tests fail exactly as the simulation saw (email wiped, address 409, blank wiped). With it on: those
  plus the masking and master-record integration tests, 46 passed; all 1,388 unit tests passed;
  `vue-tsc -b` clean.
- On the scratch copy: the original reproduction now loses nothing (customer, supplier, bank account,
  address all 200). In the browser as Sales Manager, a customer's notes and an address's city were
  changed: each save sent only that one field, and the email and address line stayed.

**`erp` checked (read-only), nothing lost:** `audit_logs` covers `erp`'s whole life (first user and first
entry both 25 Sep 2026; masking dates from 18 Sep). The only updates through the master form to the
affected masters are 12 saves of customers and suppliers on 7 Dec by `manager@demo-erp.com`, and
none emptied a field. Across every doctype, one personal field went from set to empty: a secretarial
entity's email, cleared on 25 Sep by `cs@optireachsecretarial.com` through the secretarial screens. Those
screens do not mask (F2), so the user saw the value and cleared it; it is not this fault.

### F2 — Medium: field masking depends on which route you call

- **Metadata engine** (`/registry/*`): masks personal data from everyone except owners, because no role
  holds `can_read_pii`. An Accounts Manager cannot see a customer's email there.
- **Hand-written routes:** mask nothing.
  - `GET /customers` returns customer emails in clear to Viewer and Stock User.
  - `GET /secretarial/persons` returns directors' DIN, PAN and email in clear to a CS Trainee.
  - 125 fields in `app/schemas` are tagged `pii_field()` / `restricted_field()` (107 personal, 18
    restricted: DIN, date of birth, KYC). No route that returns them applies clearance.

The Team and new-user screens tell owners: "Personal details (phone, email, PAN, bank) stay masked for
them". docs/PRIVACY_IMPLEMENTATION_PLAN.md records the secretarial part as carried forward. Customers,
suppliers and the documents that embed them are not mentioned there.

**Decision needed first:** which roles should see personal data. A Sales Manager probably needs a
customer's email; a Viewer or Stock User probably does not. Then grant `can_read_pii` to those roles and
mask the hand-written routes the same way.

### F3 — Low: screens that load a lookup the role cannot read

Each screen opens and the refused lookup stays empty, as designed (`Promise.allSettled`), but a feature is
missing for the role:

- **Budgets** (Accounts Manager, Accounts User) load `/registry/monthly-distribution`. Monthly
  Distribution is filed as a Sales master, readable by Sales Manager, Sales User and Viewer, so the people
  who own budgets cannot pick one. Fix: add it to Budget's `needs` in
  `app/core/permission_catalogue.py`, with the migration existing databases need.
- **New sales invoice** (Sales Manager, Sales User) and **new purchase invoice** (Purchase Manager,
  Purchase User) load the chart of accounts and `/tax-templates`. Not reading accounts is deliberate (see
  the catalogue's docstring). Without Tax Template, though, the tax-template picker is hidden, so these
  roles cannot apply one. A product call.

### F4 — Low (decision): only the owner can delete a draft transaction

The manager rights (`_ACCOUNTS_TXN_ALL` in `scripts/seed.py`) have no `delete`. Of the 12 documents
simulated, no role but System Manager could delete a draft, not even Maya with four manager roles. The role
descriptions never promise delete to managers. But `tests/unit/test_role_classification.py` says
"Cancel, amend and delete … stay with the Manager", and the User roles' descriptions ("cannot cancel,
amend or delete") read as if managers can. Decide which is meant and align the other.

### F5 — Low: the "amend" right does nothing

Managers hold `amend`, the role editor shows it, and the descriptions promise "cancelling and amending".
No route checks it (`grep` and the route table: none). Amending is in practice cancel and re-create. Either
wire an amend action or drop the box.

### F6 — Low (hygiene): duplicate global permission rows

12 role/doctype pairs have two global rows, for example Sales User on Customer and on Contribution
Margin Plan. `uq_role_doctype_company (role, doctype, company_id)` does not stop this, because NULLs are
distinct. Harmless today: `has_permission`, `effective_permissions` and the role-customisation copy all
OR the rows together. Fix: merge the pairs and recreate the index `NULLS NOT DISTINCT` (PostgreSQL 15+).

### Working as designed (noted, no change suggested)

- Practice screens that ask businesses for access are for partners only. A Practice Manager cannot see
  access requests or the practice profile.
- Sales roles get an Accounting tile (sales invoices are an accounting document). Secretarial roles get a
  Setup tile (they read attachments).
- An Accounts Manager can appoint an advisor; only owners give consent (plan D3).

## Not covered

- **Platform admin.** Its password on `erp` is not recorded. Platform screens were checked only as
  non-admins, who were all refused.
- **Roles nobody holds on `erp`:** Delegated GST Returns, Delegated TDS Returns, Delegated Income Tax,
  Delegated CS Observer and Practice Accountant. Their rows match the seed matrix, but no login used them.
- **Real documents in other modules.** Secretarial, manufacturing, assets, budgets and tax workflows were
  checked at the route and permission level (layers A and B), not as real documents.
- **Sign-in by mobile code** and real PDF rendering (no WeasyPrint here).

## RLS test run

The access-related files of the row-level-security suite were run on their own against a fresh database `erp_rls` (migrated from empty to head, 0155) in the scratch Postgres cluster, with nothing else running against it:

`tests/rls/` access_management, access_preview, access_review, access_ui, own_documents, practice_levels, role_customisation, team_grid, tenant_admin, settings_scope, delegation, organisations, advisor_hardening, practice.

**Result: 108 passed, 0 failed** (29 min 14 s). One warning only: `test_only_financial_paths_count_as_a_read` carries an `asyncio` mark although it is a plain function (harmless, from `tests/integration/test_engagements.py:1037`).

An earlier attempt ran this suite at the same time as Layer A and was stopped: each test truncates about 300 tables, which slowed the scratch backend enough to time out probes. Its partial results are not counted.
