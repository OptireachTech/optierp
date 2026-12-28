# Mobile app: developer guide (roles, flows, API, scope)

> **Audience:** the developer building the OptiReach ERP mobile front end. **Status:** written
> 2026-12-09 against `main` with the access-management work (migrations up to 0133) in place; the
> session (§4.2), the mobile endpoints (§4.5.1) and the gap list (§5.4) were brought up to date on
> 2026-12-27, and sign-in by mobile number (§3.1, §4.2) added on 2026-12-28 (migration head
> `0155_mobile_sign_in`). What is built and what is still open for the mobile
> app is tracked in [MOBILE_BACKEND_REQUIREMENTS_STATUS.md](MOBILE_BACKEND_REQUIREMENTS_STATUS.md). The
> backend is the authority: where this guide and the code disagree, the code wins. Two appendices are
> **generated from the code** and must be regenerated, not hand-edited
> (`cd backend && python -m scripts.export_mobile_reference`):
> [MOBILE_PERMISSION_MATRIX.md](MOBILE_PERMISSION_MATRIX.md) (every role × document type × action) and
> [MOBILE_API_REFERENCE_INDEX.md](MOBILE_API_REFERENCE_INDEX.md) (all 884 API operations with the
> permission each checks). Background reading: [USER_AND_ACCESS_MANAGEMENT_PLAN.md](USER_AND_ACCESS_MANAGEMENT_PLAN.md),
> [CA_CS_ADVISOR_CONSENT_PLAN.md](CA_CS_ADVISOR_CONSENT_PLAN.md), [PRD_BACKEND_API.md](PRD_BACKEND_API.md).

Sections 2 to 5 follow the numbering of the request this guide answers. §1 is this page's map.

## 1. How to read this guide

| If you need… | Go to |
|---|---|
| What the product does and for whom | §2.1–2.3 |
| Which roles exist and which the app must support | §2.4–2.5 |
| What each role may see and do (summary) | §2.6, then the generated matrix |
| Who can act on whom; approvals; notifications | §2.7–2.10 |
| Screens and journeys per role | §3 |
| Auth, tokens, request/response conventions, endpoints | §4 |
| What goes in the app, what stays on the web, what the backend still lacks | §5 |

**Three rules that override everything else in this guide:**

1. **Never hard-code what a role can do.** Owners customise built-in roles per company, and the
   server re-reads a person's roles on every request. Draw every tab, list, button and action from
   `GET /auth/me/access` (§4.3). The role names in this guide are for understanding and for display.
2. **The server is the authority.** Hiding a button is a courtesy; the API refuses anything the
   person may not do (403), even if the app shows it by mistake.
3. **Brand from config, never in code.** The product name, colours and logo come from
   `frontend/public/brand/config.json` (today: *OptiReach ERP*, primary `#4F46E5`). Never write
   "ERPNext" or "Frappe" anywhere a user can see.

---

## 2. Detailed application documentation

### 2.1 What the application is

OptiReach ERP is a multi-tenant, India-ready ERP for small and medium businesses, and a practice
workspace for the Chartered Accountant (CA) and Company Secretary (CS) firms that serve them. It is a
re-architecture of ERPNext's business logic on FastAPI + PostgreSQL + Vue 3. Every organisation is a
**tenant** (a "company"), isolated in the database by row-level security.

Three kinds of organisation sign up:

| Organisation type (`org_type`) | Who | What they do in the product |
|---|---|---|
| `business` | An SMB: trader, manufacturer, service company | Runs its own books, sales, purchase, stock, production, GST/TDS, income tax, assets, and (if a company) its secretarial records. Appoints a CA/CS and consents to what they may see. |
| `ca` | A CA firm | Keeps clients' books and returns: either clients it holds itself (*managed*) or businesses already on the product that consent to it (*connected*). Assigns staff per client at a level. |
| `cs` / `ca_cs` | A CS firm, or a combined firm | Keeps clients' statutory records: meetings, registers, filings, compliance calendar; can also connect to businesses. |

People outside any organisation also interact, **without an account**: company directors and members
receive board papers and circular resolutions by link; a client's contact can be given a read-only
compliance view; a business owner can answer a CA's access request from an emailed link.

### 2.2 Concepts the app must respect

| Concept | What it means for the app |
|---|---|
| **Active company** | A session is scoped to one company (`company_id` in the access token). A person can belong to several (their business, a client they visit as advisor). Switching issues a new token (`POST /auth/switch-company`). Every record you show belongs to the active company. |
| **Document lifecycle (`docstatus`)** | Transactions are *documents*: `0` Draft → `1` Submitted → `2` Cancelled. **Submit** posts to the ledgers (GL, stock) and is the "approve/post" step. **Cancel** reverses a submitted document (writes reversing entries; nothing is deleted). Submitted documents are never edited. |
| **Drafts are create-only today** | There is no API to edit or delete a draft transaction (invoices, orders, receipts, payments…). A draft is created complete, then submitted. See §5.4 gap B3. Masters (customers, items…) are editable. |
| **Follow-on documents** | Quotation → Sales Order → Delivery Note → Sales Invoice → Payment Entry, and Material Request → Purchase Order → Purchase Receipt → Purchase Invoice → Payment Entry. The next document is created by POSTing a new document whose lines carry the source line ids (`quotation_item_id`, `sales_order_item_id`, `material_request_item_id`, `purchase_order_item_id`…). The server tracks `per_delivered` / `per_billed` / outstanding. |
| **Returns** | A credit/debit note is a new invoice with `is_return: true` and `return_against_id`. |
| **Ledgers are append-only** | GL and stock ledger entries are never updated or deleted. Mistakes are cancelled and re-entered. |
| **Personal data masking** | Fields such as PAN, phone, bank account and DIN are masked unless the role holds `read_pii` (or `read_restricted` for KYC-tier). The server masks; the app shows what it gets. Owners see everything. |
| **Own documents only** | An owner can limit a member to the sales and/or purchase documents they raised. The database filters; another person's document opened by id returns **404**, exactly like another company's. `GET /auth/me/access` → `own_documents: ["selling","buying"]` tells the app to show "Showing only documents you raised". |
| **Module flags** | Manufacturing, Taxation and Secretarial can be switched off per company (`GET /settings/module-flags`). A module that is off is hidden for everyone. |
| **Naming series** | Document numbers (`SINV-2026-00012`) are assigned by the server at creation. Never generate them on the device. |
| **Money and quantities** | Decimals come back as JSON **strings** (`"grand_total": "6998.00"`); send numbers or strings. Parse with a decimal type, never a float, and compute nothing financial on the device: ask the server (`/preview` endpoints) for totals and GST. |

### 2.3 Modules and business requirements

| Module (key) | Business purpose | Main documents (submittable in bold) | Masters |
|---|---|---|---|
| Sales (`selling`) | Quote, take orders, check fulfilment and delivery dates, price and promote | **Quotation**, **Sales Order**, **Contribution Margin Plan** | Customer, Customer Group, Territory, Sales Person, Pricing Rule, Coupon, Shipping Rule… |
| Purchase (`buying`) | Request, source, order and track suppliers | **Material Request**, **Request for Quotation**, **Supplier Quotation**, **Purchase Order** | Supplier, Supplier Group |
| Inventory (`stock`) | Receive, deliver, move and count stock; serials and batches | **Delivery Note**, **Purchase Receipt**, **Stock Entry**, **Stock Reconciliation**, **Quality Inspection** | Item, Item Group, Warehouse, Price List, Item Price, Batch, Serial No, UOM |
| Manufacturing (`manufacturing`) | BOMs, production plans, work orders, shop-floor job cards, subcontracting, planning (CTP) | **BOM**, **Work Order**, **Job Card**, **Production Plan**, **Subcontract Job** | Routing, Operation, Workstation |
| Accounts (`accounting`) | Invoicing, payments, journals, banking and reconciliation, budgets, subscriptions, financial reports | **Sales Invoice**, **Purchase Invoice**, **Payment Entry**, **Journal Entry**, **Payment Request**, **Budget**, **Share Transfer** | Account (chart), Cost Center, Fiscal Year, Bank, Bank Account, Mode of Payment, Terms Templates |
| Taxation (`taxation`) | GST returns (GSTR-1, 3B, IFF, CMP-08, GSTR-4, 2B reconciliation), e-invoice/e-way bill, TDS returns, entity income tax (ITR-6 workspace) | **GST Return**, **TDS Return**, **Income Tax Computation** | Tax Template, Item Tax Template, Tax Category, Tax Withholding Category |
| Assets (`assets`) | Fixed-asset register, depreciation, disposal | **Asset** | Asset Category, Location, Asset Maintenance |
| Secretarial (`secretarial`) | Company-law compliance: entities, directors, meetings and minutes, circular resolutions, registers, filings, compliance calendar, tasks, maker-checker approvals, capital and s.186 | Meeting, Circular Resolution, Filing, Compliance Item, Task, Approval, Certified True Copy… | Entity, Person, Committee, Compliance Rule |
| Data migration (`data_migration`) | Import books from Tally / Excel / Zoho, map, dry-run, roll back, tie-out | Import runs | Mappings, source profiles |
| Practice (`practice`) | A firm's client list, onboarding checklist, staff assignment, advisor requests | Practice Client, Client Assignment | — |
| Setup (`setup`) | Company, team, roles, settings, print formats, naming, attachments | — | Company, Address, Contact, User, Role |

### 2.4 User roles

Roles are **per company**: one person can be Sales User in their employer and a Practice Staff
member somewhere else. Permissions are the **union** of the roles a person holds in the active
company. Roles come in five kinds (`roles.kind`):

#### a) Business roles (assignable by a business owner on Team)

| Role | Kind | Level | Short description | In mobile? |
|---|---|---|---|---|
| **Owner** (`System Manager`) | owner | — | Everything: records, Team, Roles, Advisors, settings. Several allowed; the last cannot be removed. | Yes |
| Sales Manager | module | manager | Sales documents incl. cancel; sales masters; sales reports | Yes |
| Sales User | module | user | Enters and submits quotations, orders, deliveries; drafts invoices | Yes |
| Purchase Manager | module | manager | Purchase documents incl. cancel; suppliers | Yes |
| Purchase User | module | user | Enters and submits material requests, RFQs, POs, receipts | Yes |
| Stock Manager | module | manager | Stock documents incl. cancel; items, warehouses, prices | Yes |
| Stock User | module | user | Receipts, deliveries, stock entries, counts; no cancel | Yes |
| Manufacturing Manager | module | manager | BOMs, plans, work orders, job cards, subcontracting, QI incl. cancel | Yes |
| Manufacturing User | module | user | Shop floor: work orders, job cards, stock entries, quality inspections; no BOM change, no cancel | Yes |
| Accounts Manager | module | manager | Accounts, banking, GST/TDS returns, income tax, assets, data import; cancel; masters | Yes |
| Accounts User | module | user | Invoices, payments, journals; no cancel, no set-up | Yes |
| Company Secretary | module | manager | Full secretarial: meetings, registers, filings, calendar, waive, CTCs | Yes |
| CS Associate | module | user | Creates and edits secretarial records; cannot waive or issue CTCs | Yes |
| CS Trainee | extra | — | Reads secretarial records, drafts | Yes (read-mostly) |
| Compliance Reviewer | extra | — | Reviews statutory content, approves compliance completion | Yes |
| Viewer | extra | — | Reads, prints and reports every business module; no secretarial, no PII, no export, changes nothing | Yes |

**Presets** (one click on Team fills a set of roles; not roles themselves): Owner, Accountant (Accounts
+ Sales + Purchase + Stock Manager), Data entry (the four User roles), Accounts assistant, Sales executive,
Purchase executive, Store keeper, Production supervisor (Manufacturing Manager + Stock User), Production
operator, Company secretary, Viewer. The mobile app shows the preset name returned by the server
(`profile`), or "Custom".

#### b) Practice (firm) roles (assignable by a partner, in the firm's own organisation)

| Role | Sees | Assigns staff | Team & settings | Per-client level |
|---|---|---|---|---|
| **Partner** (`System Manager` in a practice) | every client | yes | yes | always Full |
| Practice Manager | every client (opens one only once on its team) | yes | no | as assigned |
| Practice Staff | assigned clients only | no | no | View / Prepare / Full per client |
| Practice Article | assigned clients only | no | no | View or Prepare only |

#### c) Projected and delegated roles (never assigned by hand)

A firm person who opens a client's books receives roles **inside the client's company**, computed by the
server from the client relationship and the person's level. The app never offers these in a picker, but
must work correctly for a person holding them (they arrive through `/auth/me/access` like any other).

| Client relationship | Level View | Level Prepare | Level Full |
|---|---|---|---|
| **Managed** client (firm holds the books) | Practice Viewer | Practice Preparer (drafts; no submit/cancel/amend/delete) | Practice Accountant |
| **Connected** business (consented to the firm) | read rungs of the grant | Delegated CA Preparer + return roles | everything granted: Delegated CA Bookkeeping, Delegated GST Returns, Delegated TDS Returns, Delegated Income Tax, Delegated CS Secretarial / Observer / Facts / Reports / Ledger / Banking |
| Managed secretarial entity | CS Trainee | CS Associate | CS Associate |

The business's consent is the ceiling: a level never exceeds what the business granted.

#### d) People without an account (portal links)

| Who | How they get in | What they can do |
|---|---|---|
| Director / committee member | Emailed capability link `/p/c/:token` | View board papers, download them, acknowledge receipt |
| Director (circular resolution) | Emailed link `/p/r/:token` | Read the resolution, record consent / dissent / abstention |
| Client contact (secretarial) | Link `/p/v/:token` given by the firm | Read the company's compliance position and issued documents |
| Business owner (no account yet) | Emailed consent link `/consent?token=…` | See a CA/CS request, sign up, authorise or decline |
| Invitee | Emailed `/join?token=…`, `/practice-invite?token=…` | Accept a team invitation (set password); a practice claims a business's invitation |

#### e) Platform administrator (web only)

`System Manager` granted with no company. Verifies and suspends practices, resolves abuse reports, uses
`/users` and `/roles`. **Not in the mobile app.**

**Hidden/inactive roles** (`HR Manager`, `HR User`, `Projects Manager`, `Support Team`, `Employee`,
`Quality Manager`) exist in the database with no module; ignore them.

### 2.5 Role hierarchy and access restrictions

```
Platform admin (no company; web only)
│
├── Business (tenant)
│   └── Owner (System Manager) ─ everything; manages Team, Roles, Advisors, settings
│       ├── Module Manager (Sales / Purchase / Stock / Manufacturing / Accounts / Company Secretary)
│       │     = Module User + cancel, amend, delete, masters, module settings and reports
│       │   └── Module User (Sales / Purchase / Stock / Manufacturing / Accounts / CS Associate)
│       │         = enter and submit documents (Sales User and Purchase User cannot submit invoices)
│       ├── CS Trainee, Compliance Reviewer (secretarial extras)
│       └── Viewer (read / print / report across business modules)
│   └── Appointed advisors (firm people, via consent) ─ bounded by the grant, see §2.4c
│
└── Practice (tenant)
    └── Partner (System Manager) ─ every client, Team, settings, clients, connections
        └── Practice Manager ─ every client; assigns staff; works on clients it is on
            └── Practice Staff ─ assigned clients, View / Prepare / Full
                └── Practice Article ─ assigned clients, View / Prepare
```

The hierarchy is **not inherited**: a Manager role is a separate set of rows that happens to contain
the User role's actions (a test enforces "a User role never holds an action its Manager lacks").
Restrictions that apply regardless of role:

| Restriction | Rule | Where enforced |
|---|---|---|
| Tenant isolation | A person sees only the active company's data | PostgreSQL RLS (`app.company_id`) + services |
| Roles re-read per request | Removing a role or ending an advisor takes effect on the next request; the token's role list is ignored | `get_tenant_db` |
| Access ended | A token for a company where the person no longer holds any role → **401 `ERR_COMPANY_ACCESS_ENDED`** | `get_tenant_db` |
| Owner-only administration | Team, Roles, Advisors, access review, consent decisions: owner (or partner) only | services (`organisation.is_admin`) |
| Last owner | The last owner cannot be removed or demoted | Team service |
| Owners are never scoped | "Own documents only" cannot be applied to an owner | document scope service |
| Non-assignable roles | Delegated, projected, inactive roles are refused if assigned by hand (422) | `services/user._validate_roles` |
| Article cap | A Practice Article cannot be set above Prepare on any client | practice assignments |
| Maker ≠ checker | In secretarial approvals, the person who asked can never approve | `secretarial/approvals.py` |
| Customisation scope | Owners customise business roles only for their own company; Owner, delegated, projected and practice roles are not customisable | `role_customisation` |

### 2.6 Role-wise features and permissions

#### 2.6.1 Module level per role (defaults)

From `GET /auth/me/access` → `modules`. **manage** = can cancel, amend or delete something in the
module; **enter** = can create, edit or submit; **view** = reads its documents; **lookup** = reads only
the lists other work picks from (a store keeper reading customers for a delivery); **none**. Owner and
Partner are **full** everywhere.

| Role | Sales | Purchase | Inventory | Manufacturing | Accounts | Taxation | Assets | Secretarial | Data migration | Setup |
|---|---|---|---|---|---|---|---|---|---|---|
| Owner | full | full | full | full | full | full | full | full | full | full |
| Sales Manager | manage | — | manage | — | manage | view | — | — | view | manage |
| Sales User | enter | — | enter | — | enter | view | — | — | — | enter |
| Purchase Manager | — | manage | manage | — | manage | view | — | — | view | lookup |
| Purchase User | — | enter | enter | — | enter | view | — | — | — | lookup |
| Stock Manager | lookup | manage | manage | — | — | enter | — | — | view | lookup |
| Stock User | lookup | enter | enter | — | — | lookup | — | — | — | lookup |
| Manufacturing Manager | — | lookup | manage | manage | lookup | — | — | — | — | lookup |
| Manufacturing User | — | — | enter | enter | lookup | — | — | — | — | lookup |
| Accounts Manager | enter | enter | view | — | manage | manage | manage | manage | manage | lookup |
| Accounts User | view | view | view | — | enter | view | enter | — | view | lookup |
| Company Secretary | — | — | — | — | — | — | — | manage | — | manage |
| CS Associate | — | — | — | — | — | — | — | enter | — | enter |
| CS Trainee | — | — | — | — | — | — | — | view | — | view |
| Compliance Reviewer | — | — | — | — | — | — | — | enter | — | view |
| Viewer | view | view | view | view | view | view | view | — | — | lookup |

(`—` = none. Why Sales Manager shows *manage* in Accounts: it can cancel a Sales Invoice. Why Accounts
Manager shows *manage* in Secretarial: it maintains the Financial Facts that drive which obligations apply.)

The launcher rule the web uses, and the app should copy: **show a module's tab when its level is
`view` or higher and the module flag is on.** `lookup` does not earn a tab.

#### 2.6.2 Feature × role permission matrix (mobile-scope documents)

Codes: **R** read/view · **C** create · **W** edit · **D** delete · **S** submit (= approve/post) ·
**X** cancel (= reject/void after posting) · **A** amend · **P** print/PDF · **E** email to party ·
**Q** reports. `·` = no access. Owner: everything. Full matrix for all 123 document types and all 34
roles, including projected/delegated roles: [MOBILE_PERMISSION_MATRIX.md](MOBILE_PERMISSION_MATRIX.md).

| Feature / document | Sales Mgr | Sales User | Purch. Mgr | Purch. User | Stock Mgr | Stock User | Mfg Mgr | Mfg User | Acc. Mgr | Acc. User | Viewer |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Customer | RCWDQ | RCWQ | · | · | R | R | · | · | RCWQ | R | RQ |
| Quotation | RCWSXAPEQ | RCWSPEQ | · | · | · | · | · | · | · | · | RPQ |
| Sales Order | RCWSXAPEQ | RCWSPEQ | · | · | · | · | · | · | RQ | R | RPQ |
| Delivery Note | RCWSXAPEQ | RCWSPEQ | · | · | RCWSXAPEQ | RCWSPEQ | · | · | RQ | R | RPQ |
| Sales Invoice | RCWSXAPEQ | RCPQ | · | · | · | · | · | · | RCWSXAPEQ | RCWSPEQ | RPQ |
| Supplier | · | · | RCWDQ | RCWQ | R | R | R | · | RCWQ | R | RQ |
| Material Request | · | · | RCWSXAPEQ | RCWSPEQ | RCWSXAPEQ | RCWSPEQ | · | · | · | · | RPQ |
| Request for Quotation / Supplier Quotation | · | · | RCWSXAPEQ | RCWSPEQ | · | · | · | · | · | · | RPQ |
| Purchase Order | · | · | RCWSXAPEQ | RCWSPEQ | · | · | · | · | RQ | R | RPQ |
| Purchase Receipt | · | · | RCWSXAPEQ | RCWSPEQ | RCWSXAPEQ | RCWSPEQ | · | · | RQ | R | RPQ |
| Purchase Invoice | · | · | RCWSXAPEQ | RCPQ | · | · | · | · | RCWSXAPEQ | RCWSPEQ | RPQ |
| Item | RQ | R | RQ | R | RCWQ | RQ | R | R | R | R | RQ |
| Warehouse | R | R | R | R | RCW | R | R | R | · | · | RQ |
| Stock Entry | · | · | · | · | RCWSXAPEQ | RCWSPEQ | RCWSPEQ | RCWSPEQ | · | · | RPQ |
| Stock Reconciliation (count) | · | · | · | · | RCWSXAPEQ | RCWSPEQ | · | · | · | · | RPQ |
| Stock ledger / balance reports | RQ | · | RQ | · | RQ | RQ | · | · | · | · | RQ |
| BOM | · | · | · | · | · | · | RCWSXAPEQ | RPQ | · | · | RPQ |
| Work Order | · | · | · | · | · | · | RCWSXAPEQ | RCWSPEQ | · | · | RPQ |
| Job Card | · | · | · | · | · | · | RCWSXAPEQ | RCWSPEQ | · | · | RPQ |
| Quality Inspection (accept / reject = S) | · | · | · | · | · | · | RCWSXAPEQ | RCWSPEQ | · | · | RPQ |
| Payment Entry (receive / pay) | · | · | · | · | · | · | · | · | RCWSXAPEQ | RCWSPEQ | RPQ |
| Journal Entry | · | · | · | · | · | · | · | · | RCWSXAPEQ | RCWSPEQ | RPQ |
| Payment Request | · | · | · | · | · | · | · | · | RCWSXAPEQ | RCWSPEQ | RPQ |
| Bank Transaction (statement lines, matching) | · | · | · | · | · | · | · | · | RCWDQ | RCWQ | RQ |
| Financial reports (P&L, BS, TB, GL) | · | · | · | · | · | · | · | · | RQ | RQ | RPQ |
| GST Return | RQ | RQ | RQ | RQ | · | · | · | · | RCWSQ | RQ | RPQ |
| Asset | · | · | · | · | · | · | · | · | RCWSXQ | RCWSQ | RPQ |

Secretarial roles (Company Secretary: everything incl. delete, submit, cancel; CS Associate: R C W P Q;
CS Trainee: R Q; Compliance Reviewer: R Q, plus R W S on Compliance Item, Compliance Rule, Document and
Approval). Accounts Manager also decides secretarial approvals (R W S on Secretarial Approval) and
maintains Financial Facts.

| Secretarial feature | Company Secretary | CS Associate | CS Trainee | Compliance Reviewer | Accounts Mgr |
|---|---|---|---|---|---|
| Entities, directors (Person), members, registers | RCWDSXPEQ | RCWPQ | RQ | RQ | Entity: RQ |
| Meetings (schedule, agenda, attendance, minutes, circulate) | RCWDSXPEQ | RCWPQ | RQ | RQ | · |
| Circular resolutions (draft, circulate, ratify) | RCWDSXPEQ | RCWPQ | RQ | RQ | · |
| Compliance calendar items (update, complete, waive) | RCWDSXPEQ | RCWPQ | RQ | RWSQ | · |
| Filings | RCWDSXPEQ | RCWPQ | RQ | RQ | · |
| Tasks and checklists | RCWDSXPEQ | RCWPQ | RQ | RQ | · |
| Approvals queue (approve / reject = S) | RWSQ | RWQ | RQ | RWSQ | RWSQ |
| Certified true copies (issue = S) | RCWDSXPEQ | RCWPQ | RQ | RQ | · |

**Administration features (not in the permission matrix; owner/partner checks in the service):**

| Feature | Owner / Partner | Practice Manager | Everyone else |
|---|---|---|---|
| Team: list, add, change roles, remove, reset password, resend invite | ✓ | — | — |
| "What can they do?" for a member | ✓ (anyone) | — | own only |
| Own-documents-only switch | ✓ | — | — |
| Customise built-in roles, reset | ✓ (business owner) | — | — |
| Access review CSV | ✓ | — | — |
| Advisors: appoint, consent, change, end, certificate | ✓ (business owner; *appoint* also Accounts Manager) | — | — |
| Practice: add client, connect business, accept/decline business requests | ✓ (partner) | — | — |
| Assign staff to a client, set level | ✓ | ✓ | — |
| See every client | ✓ | ✓ | assigned only |

### 2.7 Data visibility per role

| Layer | Rule | Who it affects |
|---|---|---|
| Company | Only the active company's rows | everyone |
| Document type | Read permission on the document type | every role (matrix) |
| Own documents | Only rows whose `owner` is the person, on Quotation, Sales Order, Delivery Note, Sales Invoice (area `selling`) and Material Request, RFQ, Supplier Quotation, Purchase Order, Purchase Receipt, Purchase Invoice (area `buying`). Children follow their parent; GL, payments and stock ledgers are **not** scoped. | members an owner limited; never owners or advisors |
| Practice clients | Partner and Practice Manager see every client; Staff and Articles see assigned clients only | firm members |
| Secretarial entities | A person with entity-access rows sees only those entities; none = unrestricted | firm staff on secretarial clients, delegated CS |
| Fields | PAN, phone, email, bank, DIN etc. masked without `read_pii`; KYC tier without `read_restricted` | everyone except owners and roles granted the gate |
| Delegated reads are logged | Every successful GET a visiting firm person makes on financial surfaces is written to the client's activity log | advisors in a client's books |
| Reports | A report checks its own permission (e.g. AR aging needs `Sales Invoice: report`, P&L needs `GL Entry: report`) | every role |

### 2.8 Cross-role interaction: who can see, manage or act on whom

| Actor | Can see | Can manage / act on | Cannot |
|---|---|---|---|
| Business owner | All members, their roles and access; all advisors and each firm person's level; activity of advisors | Add/remove members, set roles and own-document scope, reset passwords, customise roles; appoint, narrow, extend, end advisors; consent to requests | Change what a firm does internally (who in the firm is assigned) |
| Business member (any module role) | Records per their permissions; owner names (on the no-access page, "ask Meera") | Documents per their permissions; documents others raised (unless own-only) | See Team, Roles, Advisors; change anyone's access |
| Accounts Manager (business) | Advisors list via appoint flow | Start an advisor appointment (owner still consents) | Consent on the owner's behalf |
| Practice partner | Every client; firm team; requests from businesses | Add clients, connect/resign businesses, accept/decline requests, manage team, set any level | Exceed what a connected business consented to |
| Practice manager | Every client; client teams | Assign/unassign staff, set levels (Article ≤ Prepare) | Team, settings, add clients, connect businesses |
| Practice staff / article | Assigned clients | Work in those clients at their level | See or open other clients |
| Firm person inside a client | Client records per projected roles | Client documents per level | Client's Team, Roles, Advisors, settings |
| Company secretary (in-house or firm) | Directors, members (people records) | Send papers and resolutions to directors; issue CTCs; give a client contact a read-only portal | Directors' own decisions (they answer via portal) |
| Director (portal, no account) | Papers and resolutions sent to them | Acknowledge, consent / dissent / abstain | Anything else |
| Platform admin | All practice profiles, abuse reports | Verify, pause practices | Read any tenant's business records through the app |

Communication channels between roles today are **email** (system-generated, §2.10) and **shared
records** (a draft one person makes, another submits). There is **no chat, comment or @mention**
feature in the product.

### 2.9 Approval workflows and dependencies

"Approve" and "reject" exist in six concrete forms. The app must treat them differently.

| # | Workflow | Approve | Reject | Who | Endpoint(s) |
|---|---|---|---|---|---|
| 1 | **Document submit / cancel** (every transaction) | Submit a draft (posts it) | Cancel a submitted document (reverses it) | holders of `submit` / `cancel` on the doctype | `POST /{doc}/{id}/submit`, `POST /{doc}/{id}/cancel` |
| 2 | **Quality Inspection** | Accept | Reject (blocks Finish / Receive) | Mfg Manager, Mfg User | `POST /quality-inspections/{id}/accept`, `/reject` |
| 3 | **Secretarial maker-checker** (opt-in per firm: CTC issue, compliance waive, share-transfer revert, filing record) | Checker approves; maker repeats the action, which then passes once | Checker rejects; maker asks again | checker ≠ maker; Company Secretary, Compliance Reviewer, Accounts Manager | Guarded action → **202 `ERR_APPROVAL_REQUIRED`** with `approval_id`; queue `GET /secretarial/approvals`; `POST /secretarial/approvals/{id}/decide`; maker `…/withdraw` |
| 4 | **Advisor consent** (business ↔ CA/CS) | Owner authorises (link, or in-app with a 6-digit emailed code); practice accepts | Owner declines with reason; practice declines; either withdraws/ends | business owner; practice partner | `/consent/*`, `/organisation/advisors/*`, `/practice/requests/*`, `/practice/access-requests/*` |
| 5 | **Compliance content review** | Advance a rule / document pack through review | — | Compliance Reviewer, Company Secretary | `POST /secretarial/compliance/rules/{id}/review`, `/secretarial/documents/packs/{id}/review` |
| 6 | **Directors' decisions** | Consent to a circular resolution; acknowledge papers | Dissent / abstain | directors via portal | `/portal/r/{token}/respond`, `/portal/c/{token}/acknowledge` |

Also: share transfers and capital events have an *approve* step that attaches the board's approval
(`/secretarial/capital/transfers/{id}/approve`, `/events/{id}/approve`, permission `submit`).

**There is no multi-level approval chain on business documents.** A generic workflow engine exists
(`app/core/workflow.py`, `/workflows` CRUD) but no document type applies it yet; do not build a
"pending my approval" inbox for invoices or orders. Separation of duties on business documents comes
from roles: e.g. a **Sales User can create a Sales Invoice but not submit it**, so an Accounts User or
Manager submits; a **Purchase User likewise drafts Purchase Invoices**. A mobile "Drafts to submit"
list (drafts the person can submit, filtered by `docstatus=0` / status `Draft`) covers this.

Dependencies between documents (the server refuses out-of-order steps):

```
Sales:      Quotation(S) → Sales Order(S) → Delivery Note(S) → Sales Invoice(S) → Payment Entry(S)
                                         ↘ Sales Invoice (direct, with update-stock)
Purchase:   Material Request(S) → [RFQ → Supplier Quotation] → Purchase Order(S)
            → Purchase Receipt(S) [→ Quality Inspection accepted] → Purchase Invoice(S) → Payment Entry(S)
Production: BOM(S) → Production Plan(S) → Work Order(S) → [transfer] → Job Card start/complete
            → Quality Inspection accepted → Finish (Manufacture Stock Entry)
Cancel:     a document can be cancelled only when nothing submitted depends on it
            (cancel the Payment Entry before the Invoice, the Invoice before the Delivery Note).
```

### 2.10 Notifications and communication requirements

**What exists today: email only.** The backend has no in-app notification feed, no push
notifications, and no device registry. A Redis-backed WebSocket manager exists in
`app/core/websocket.py` but no WebSocket route is exposed and nothing publishes to it. The workflow
engine's notification hook is a TODO.

Emails the system sends today, by recipient role:

| Recipient | Email | Trigger |
|---|---|---|
| Any new user | Confirm your email address | sign-up |
| Invited member | Team invitation (`/join` link); resent invitation | owner/partner adds member |
| Any user | Password reset link (1 hour, once) | forgot password; owner sends reset link |
| Business owner | "Action required: authorise M/s … to access your business records"; reminder after 3 days; 6-digit code for in-app consent | CA/CS requests access; business appoints an advisor |
| Business owner | Firm added people to your records; firm stopped acting; access ends on … | engagement changes |
| Practice partner | New client request; business would like you as advisor; request declined/expired; access is live; client changed your access; access ended | consent lifecycle |
| Customer (party) | Invoice/order PDF; statement of accounts; overdue reminder (dunning); payment request | Accounts user emails a document |
| Directors / members | Meeting papers; circular resolution for consent | Company secretary circulates |
| Tax contact | Advance-tax reminders | taxation calendar dispatch |

**Mobile requirements (new backend work, see §5.4):** push notifications for the events below, an
in-app notification list, and device token registration.

| Role | Push / in-app notification wanted | Priority |
|---|---|---|
| Business owner | Advisor access request awaiting consent; advisor changed/ended; member accepted invite | P1 |
| Accounts User / Manager | Draft invoices raised by sales/purchase users awaiting submit; overdue receivables; bank statement imported with unmatched lines | P1 |
| Sales User / Manager | Quotation converted / order delivered / invoice paid (own documents) | P2 |
| Stock User / Manager | Purchase Order submitted (goods expected); reorder level crossed | P2 |
| Manufacturing User | Work order released; job card assigned | P2 |
| Company Secretary / Compliance Reviewer | Secretarial approval requested of me / decided; compliance item due / overdue; director responded to a resolution | P1 |
| Practice partner / manager | Business request received; client consent given / declined; staff assignment changed | P1 |
| Practice staff / article | Assigned to / removed from a client; level changed | P1 |

---

## 3. Role-wise mobile application flow

### 3.1 Registration, onboarding and login

#### Sign-up (creates an organisation and its first owner/partner)

1. `GET /auth/signup-options` → `{open, code_required}`. If closed, show "Sign-up is by invitation".
2. Form: organisation type (business / CA / CS / CA+CS), organisation name, first and last name,
   email, mobile number, password (8–128). `mobile` is optional in the API (the web form asks for it):
   10 digits get +91, anything else must carry its country code; 422 with `field: "mobile"` otherwise.
   It is saved **unconfirmed**: to sign in with it the person confirms it once (`PUT /me/mobile`,
   `POST /me/mobile/verify`, §4.5.1). Business also: constitution, GSTIN (PAN derived), services
   (`books`, `gst`, …), how it is starting (`source_system`: Tally, Busy, Zoho, Marg, Excel, or fresh),
   sign-up code if required.
3. `POST /auth/signup` → `TokenResponse` (signed in) + refresh cookie. A confirmation email is sent.
4. Until the email is confirmed, show a banner with "Resend" (`POST /auth/verify-email/resend`). A
   practice cannot send access requests until confirmed.
5. Landing: business → **Getting started** checklist (`GET /organisation/getting-started`);
   practice → **Clients**.

The same `/auth/signup` accepts `consent_token` (owner signing up from a CA's consent email) and
`practice_invite_token` (a firm signing up from a business's invitation).

#### Joining by invitation

1. Deep link `/join?token=…` → `POST /auth/invite/resolve` → organisation, inviter, masked email,
   state (`open | accepted | expired`).
2. Set password → `POST /auth/invite/accept` → signed in.

A member added with a temporary password instead signs in normally and gets `must_change_password: true`.

#### Login

1. `POST /auth/login {email, password, company_id?}` → `TokenResponse`.
2. If `must_change_password` → force the Change password screen (`POST /auth/change-password`)
   before anything else.
3. Bootstrap (in parallel): `GET /organisation` (type, `is_practice`, `is_admin`,
   `acting_as_advisor`, `my_profile`), `GET /auth/me/access`, `GET /settings/module-flags`,
   `GET /auth/me` (profile).
4. Landing: practice member not visiting a client → **Clients**; everyone else → **Home**.

Failures: wrong credentials → 401; 5 failures for one email in 15 minutes → locked (429 `ERR_RATE_LIMITED`
with "try again in up to 15 minutes"; do not retry automatically); 10 login/refresh calls per minute per IP → 429
`ERR_RATE_LIMITED`.

#### Login with a mobile number and a one-time code (built 2026-12-28, codes simulated for now)

The number must first be confirmed on the account, once, while signed in:

1. `PUT /me/mobile {"mobile": "98123 45678"}` → a 6-digit code goes to the number.
2. `POST /me/mobile/verify {"code": "…"}` → `verified: true`.

Then, on the sign-in screen:

1. `POST /auth/otp/request {"mobile": "98123 45678"}` → `{mobile, channel, expires_in, resend_after,
   simulated, simulated_code, message}`.
2. `POST /auth/otp/verify {"mobile": "…", "code": "…", "company_id?"}` → the same `TokenResponse` as
   `/auth/login` (send `X-Client: mobile` and `X-Device-Id` as for login). Then continue as after a
   password login (step 2 above).

**Simulation (now).** No SMS or WhatsApp provider is connected yet, so on a development server
(`OTP_DELIVERY=simulated`) nothing is sent: `simulated` is `true` and the code is in `simulated_code`
(in both `/auth/otp/request` and `PUT /me/mobile`). Show it on screen with a Copy button, and let the
person paste it into the code box. When real sending is switched on, `simulated` is `false`,
`simulated_code` is always `null` and the code arrives by message; nothing else changes, so build the
code box exactly as it will be, and show the simulated code only when `simulated_code` is not null.
In simulation, a number that no active account has confirmed gets `simulated_code: null` and a message
saying so; outside simulation the answer is the same for every number.

Rules: 6 digits; lasts `expires_in` seconds (300); 3 wrong tries end the code; asking again replaces it,
at most once every `resend_after` seconds (60) and 5 times an hour per number (429 `ERR_RATE_LIMITED`).
A wrong or expired code is 401 with the same message every time; 5 failures for one number lock it like an
email. 409 `ERR_OTP_OFF` means codes cannot be sent on this server: offer email and password. Numbers
without a country code are taken as Indian (+91). Confirming a number that another account had confirmed
moves it to the person confirming it now.

#### Password and session

| Action | Flow |
|---|---|
| Forgot password | `POST /auth/forgot-password {email}` (always the same answer) → email link `/reset-password?token=…` → `POST /auth/reset-password/resolve` → `POST /auth/reset-password {token,new_password}` → sign in. Signs out everywhere. |
| Change password | `POST /auth/change-password {current_password,new_password}` → new token; other sessions revoked. |
| Switch company | Company picker (companies from `GET /companies`) → `POST /auth/switch-company {company_id}` → new token → reload access and flags → go Home. |
| Logout | `POST /auth/logout` → clear stored tokens. |
| Access ended mid-session | 401 `ERR_COMPANY_ACCESS_ENDED` → refresh → if the token returns to another company, show "Your access to this organisation has ended" and go to own Home. |

### 3.2 App shell and navigation

Build the shell from `GET /auth/me/access`:

```json
{
  "company_id": "…",
  "is_owner": false,
  "modules": {"selling": "enter", "buying": "none", "stock": "enter", "manufacturing": "none",
              "accounting": "enter", "taxation": "view", "assets": "none", "secretarial": "none",
              "data_migration": "none", "practice": "none", "setup": "enter"},
  "doctypes": {"Quotation": ["create","email","print","read","report","submit","write"], "…": []},
  "owners": ["Meera Shah"],
  "masters": {"customer": "Customer", "supplier": "Supplier", "…": "…"},
  "own_documents": ["selling"]
}
```

| Element | Rule |
|---|---|
| Bottom tabs | **Home** always; one tab per module with level ≥ `view` and flag on (max 4 + **More**); practice members: **Clients** first |
| Lists | Show a list only with `read`; "Showing only documents you raised" when its area is in `own_documents` |
| New (+) | Only with `create` on the doctype |
| Submit / Cancel | Only with `submit` / `cancel`; other state buttons (Stop, Resume, Finish, Accept, Reject…) follow the permission their endpoint checks (§4.5, index) |
| Follow-on buttons | Need `create` on the document they make: *Receive payment* → Payment Entry; *Create Sales Order* → Sales Order; *Create Delivery Note*, *Create Invoice*, *Make return* |
| Print / Share PDF | `print`; Email to party: `email` |
| No access | When a deep link lands on something the person cannot open, show "You don't have access to X. Ask: {owners}" |
| Refresh access | Reload `me/access` on sign-in, company switch, app resume and when it is older than 60 s (the web does the same), so Team changes reach the menus without signing in again |

### 3.3 Role journeys

Each journey lists the home dashboard, tabs, main tasks and what the role must **not** see.

#### Owner (business)
- **Home:** sales, receivables, payables, cash/bank, stock value, overdue; "Next step" from Getting
  started; pending advisor requests.
- **Tabs:** every enabled module; **More** → Team, Advisors, Settings (read-mostly on mobile).
- **Tasks:** approve (submit) drafts others raised; receive/pay; view reports; consent to a CA/CS
  request (in-app code flow, §3.4.4); add a member with a preset, change roles, reset password, set
  own-documents-only; end an advisor.
- **Restrictions:** none in data; Roles editor and access review stay on the web (§5.2).

#### Sales executive (Sales User)
- **Home:** my open quotations, orders to deliver, my overdue customers (if own-only, only theirs).
- **Tabs:** Sales; Inventory (deliveries); Customers.
- **Tasks:** create customer; create quotation with `/quotations/preview` for GST + totals; submit;
  check fulfilment and delivery date (`/sales-orders/{id}/delivery-estimate`); convert to sales order;
  create delivery note; **draft** a sales invoice (cannot submit: show "An accountant will submit it");
  share PDF; email to customer.
- **Restrictions:** no cancel, no delete; no payments; no purchase; sees stock only through lookups.

#### Sales Manager
- As Sales executive, plus: cancel quotations/orders/deliveries/invoices, submit invoices, manage
  sales masters (price rules, territories), sales reports (sales register, AR aging, customer ledger).

#### Purchase executive (Purchase User) / Purchase Manager
- **Tasks:** material request; RFQ → supplier quotation → purchase order (preview, submit); track
  receipts; draft purchase invoice (User cannot submit it). Manager adds cancel, supplier masters,
  AP reports.

#### Store keeper (Stock User) / Stock Manager
- **Home:** goods expected (open POs), deliveries due, low stock.
- **Tasks:** purchase receipt against a PO (scan barcode / pick lines), delivery note against an SO,
  stock entry (material transfer/issue/receipt), stock count (reconciliation), serial/batch capture,
  stock balance and ledger. Manager adds cancel, item/warehouse/price masters.
- **Restrictions:** reads customers/suppliers only to pick them; no prices beyond read; no accounts.

#### Production operator (Manufacturing User) / Production supervisor (Manufacturing Manager)
- **Home:** work orders in progress, job cards assigned/open, inspections pending.
- **Tasks (User):** start / complete job card time logs; transfer and consume materials; finish a work
  order (manufacture); quality inspection accept/reject; stock entries for production.
- **Tasks (Manager):** BOMs, production plans (create work orders and material requests from them),
  work order submit/stop/resume/cancel, subcontract jobs, manufacturing reports and planning.
- **Restrictions (User):** no BOM changes, no cancel, no plans.

#### Accounts assistant (Accounts User) / Accountant (Accounts Manager)
- **Home:** receivables and payables aging, drafts awaiting submit, bank lines unmatched.
- **Tasks (User):** submit draft invoices; create sales/purchase invoices; receive payment / pay
  (Payment Entry, with TDS/GST/discount deductions); journal entries; payment requests; email
  statements and reminders; match bank lines.
- **Tasks (Manager):** cancel; GST returns (view GSTR-1/3B, reconcile 2B), TDS returns, income-tax
  computation view; budgets; assets; financial reports (P&L, BS, TB, cash flow).
- **Restrictions (User):** no cancel; no period closing; no masters beyond read.

#### Company Secretary / CS Associate / CS Trainee / Compliance Reviewer
- **Home:** `GET /secretarial/workspace` cards: due / overdue obligations, meetings this month,
  approvals waiting for me, tasks.
- **Tasks:** compliance calendar (mark done, attach evidence; waive = Company Secretary); tasks and
  checklists (tick steps); meetings (schedule, attendance, circulate papers, see who acknowledged);
  circular resolutions (circulate, live tally); approvals queue (approve/reject, never own); filings
  log. Trainee: read only. Reviewer: review rules/content, approve compliance completion.

#### Viewer
- **Home:** read-only dashboards across business modules.
- **Tasks:** browse, search, open, print/share PDF, reports.
- **Restrictions:** no state buttons at all; no export; personal data masked; no secretarial.

#### Practice partner / Practice manager
- **Home = Clients:** each client with status (onboarding, live), kind (managed / connected), team.
- **Tasks:** open a client (`POST /practice/clients/{id}/open` → `switch-company` into the client's
  company); client checklist; assign staff and levels (`PUT /practice/clients/{id}/team`); requests
  inbox (accept/decline businesses); request access from a business; resend/withdraw requests.
  Partner only: add client, connect/resign, team, firm profile.
- **Manager restriction:** must be on a client's team before opening it ("Add yourself to this
  client's team").

#### Practice staff / Practice article
- **Home = My clients** (assigned only), each with the person's level badge (View / Prepare / Full).
- **Inside a client:** the app becomes that client's app, with tabs from `me/access` *in the client's
  company*. A permanent banner: "Working in {client} as {level} · Back to clients".
- **Restrictions:** View: no New/Submit/Cancel anywhere. Prepare: New and Save draft, no Submit/Cancel.
  Article never above Prepare.

#### Director (no account, portal links)
- Opens the emailed link in the app (deep link) or the mobile browser.
- **Papers:** list and download; **Acknowledge**. **Resolution:** read; **Consent / Dissent /
  Abstain** with optional remark. No sign-in, no other screens.

### 3.4 Cross-role workflows

#### 3.4.1 Order to cash (Sales User → Store keeper → Accounts User → Owner)
1. Sales User: Quotation (preview → create → submit) → Sales Order (lines link `quotation_item_id`) → submit.
2. Store keeper: Delivery Note from the order (lines link `sales_order_item_id`) → submit (stock out).
3. Sales User drafts the Sales Invoice from the delivery; **Accounts User submits it** (posts GL).
4. Accounts User: Payment Entry against the invoice when the customer pays → submit; invoice status
   becomes Paid / Partly Paid.
5. Owner/Manager: AR aging, collection reports. Cancel needs the Manager, in reverse order.

#### 3.4.2 Procure to pay (Store keeper / Purchase User → Purchase Manager → Store keeper → Accounts)
1. Material Request (stock shortfall or production) → submit.
2. Purchase User: RFQ → Supplier Quotations → Purchase Order → submit.
3. Store keeper: Purchase Receipt against the PO (+ Quality Inspection accept/reject if required) → submit.
4. Purchase User drafts the Purchase Invoice; Accounts User submits; Payment Entry to pay.

#### 3.4.3 Production (Supervisor → Operator → Store keeper)
1. Supervisor: Production Plan from sales orders → create Work Orders and Material Requests; submit WO.
2. Operator: transfer materials, Job Card start → complete (time logs), consume.
3. Operator/QC: Quality Inspection accept → Finish the Work Order (manufacture entry).

#### 3.4.4 Appointing a CA/CS (business owner ↔ practice)
1. **Practice-initiated:** partner `POST /practice/access-requests` (owner email, services, banking
   opt-in) → owner gets the "Action required" email.
   **Business-initiated:** owner (or Accounts Manager) → `GET /organisation/advisors/directory` /
   `POST …/lookup` (ICAI/ICSI number or email) → `POST /organisation/advisors/appointments`.
2. Owner consents: in the app → `GET /consent/app/{request_id}` → `POST …/code` (6-digit code emailed)
   → `POST …/decide` with `{decision: "authorise" or "decline", code, services, include_banking,
   declared_authority, agreed_terms, reason}` (`services` = those left ticked; both declarations true to
   authorise; `code` only to authorise). From the email link (no session):
   `/consent/resolve` → `/consent/details` → `/consent/decide`.
3. Practice accepts (business-initiated): `POST /practice/requests/{id}/accept` or `/decline`.
4. Access is live: the firm sees the client as *connected*; the owner sees the firm under Advisors with
   each person's level, can download the consent certificate, narrow services, set an end date, or
   **End access** (immediate).

#### 3.4.5 Firm staffing (partner/manager → staff/article → client)
1. Partner/manager sets the client team: `PUT /practice/clients/{id}/team {members:[{user_id, access_level}]}`.
2. Staff signs in → Clients → opens the client → works at the level. Removal takes effect on the next request.
3. For a connected business, the owner sees the person and level under Advisors.

#### 3.4.6 Secretarial maker-checker
1. CS Associate issues a CTC → API answers **202** `{code:"ERR_APPROVAL_REQUIRED", approval_id}` →
   show "Submitted for approval" (not an error).
2. Company Secretary / Compliance Reviewer opens Approvals → approve or reject (cannot approve own).
3. On approval, the maker repeats the same action; it passes once.

#### 3.4.7 Board meeting and circular resolution (CS → directors)
1. CS schedules the meeting, sets agenda and participants, generates the pack, **circulates** → each
   director receives a link.
2. Directors open, download, acknowledge (portal). CS sees per-recipient opened/acknowledged.
3. Circular resolution: draft → eligibility check → circulate → directors consent/dissent → live
   tally → outcome → ratify at the next board meeting.

### 3.5 Expected behaviour and restrictions

| Situation | Behaviour |
|---|---|
| Missing permission | Hide the control (never show a disabled button with no reason). If the server still answers 403, show its `detail`. |
| 404 on a document | Show "This document is not available" (deleted, another company, or someone else's under own-only). Do not retry. |
| 202 `ERR_APPROVAL_REQUIRED` | Success-style message "Submitted for approval", link to the approval. |
| 409 `ERR_DOCSTATUS` | The document changed state (e.g. someone submitted it). Reload it. |
| 422 `ERR_VALIDATION` with `field` | Highlight that field with `detail`. |
| Draft correction | No edit endpoint yet: until §5.4 B3 ships, tell the user to create a new document (drafts cannot be deleted either). |
| Totals and tax | Always from `/preview`; never compute GST on the device. |
| Numbers | Show the server's number; Indian grouping (12,34,567.00) and ₹ for INR. |
| Dates | ISO `YYYY-MM-DD` on the wire; display in the device locale. Financial year runs April–March. |
| Company switch | Clear every cached list and draft belonging to the previous company. |
| Firm visit | Always show the client banner; a refresh can drop the person back into their own company (`ERR_COMPANY_ACCESS_ENDED`): discard the client's unsaved data. |
| Offline | Read-only cache of recent lists; queue *new drafts* only; never queue submit/cancel. |

---

## 4. API documentation

### 4.1 Basics

| Item | Value |
|---|---|
| Base URL | `https://<host>/api/v1` (dev: `http://127.0.0.1:8000/api/v1`) |
| Spec | `GET /openapi.json`; Swagger UI at `/docs`. Every endpoint has a summary and a response model. |
| Format | JSON; UUID ids; `snake_case` fields; dates `YYYY-MM-DD`; timestamps ISO-8601 UTC |
| Liveness | `GET /health` → `{"status":"ok"}` |
| Tracing | Every response has `X-Trace-Id`; include it in bug reports |
| Full endpoint list | [MOBILE_API_REFERENCE_INDEX.md](MOBILE_API_REFERENCE_INDEX.md) (884 operations, with permissions); request and response bodies in [openapi.json](openapi.json) |

### 4.2 Authentication

**Model:** short-lived **access token** (JWT, HS256, 15 minutes) sent as `Authorization: Bearer <token>`;
long-lived **refresh token** (7 days, rotated on every use). The browser gets it in an **httpOnly
cookie** `optireach_refresh` (path `/api/v1/auth`, `SameSite=Lax`, `Secure` in production); the
mobile app gets it **in the response body** (below). Reusing a rotated refresh token revokes every
session of the account.

Access token claims: `sub` (user id), `email`, `company_id` (active company), `roles` (snapshot; the
server ignores it and re-reads roles per request), `acting_company_id` (the firm, during a client
visit), `type`, `iat`, `exp`.

**Mobile session (built, 2026-12-23).** Send `X-Client: mobile` on login, signup, refresh,
change-password, switch-company and invite accept. The response then carries `refresh_token` in the
body and **no cookie is set**; keep it in the Keychain / Keystore. Send it back in the body:
`POST /auth/refresh {"refresh_token": "…"}`, `POST /auth/logout {"refresh_token": "…"}`, and
`POST /auth/switch-company {"company_id": "…", "refresh_token": "…"}`; each returns the new one. Also send
`X-Device-Id` (a stable id per install): login and refresh rate limits are then counted per IP **and**
device, so phones behind one carrier address do not lock each other out. Without `X-Client: mobile`
nothing changes (the web keeps its cookie, `refresh_token` is `null`). Checked end to end against a
running server on 2026-12-27.

`TokenResponse` (login, signup, refresh, switch-company, change-password, invite accept):

```json
{
  "access_token": "eyJhbGciOi…",
  "token_type": "bearer",
  "expires_in": 900,
  "user_id": "3f1c…",
  "email": "sales@demo-erp.com",
  "full_name": "Sara Iyer",
  "company_id": "9a07…",
  "roles": ["Sales User", "Stock User"],
  "must_change_password": false,
  "refresh_token": "kq3…"
}
```

`refresh_token` is filled only for `X-Client: mobile` (it is `null` for the browser). `roles` lists
each role name once.

| Method | Path | Body | Notes |
|---|---|---|---|
| GET | `/auth/signup-options` | — | `{open, code_required}` |
| POST | `/auth/signup` | `SignupIn` | creates org + owner, signs in (201) |
| POST | `/auth/login` | `{email, password, company_id?}` | rate-limited; lockout after 5 failures/15 min |
| POST | `/auth/otp/request` | `{mobile}` | sign in by mobile number: sends a code (in simulation returns it as `simulated_code`); 409 `ERR_OTP_OFF` when codes are off |
| POST | `/auth/otp/verify` | `{mobile, code, company_id?}` | same answer as `/auth/login`; wrong or expired code 401 |
| POST | `/auth/refresh` | mobile: `{refresh_token}` (browser: cookie) | rotates; returns a token for the **default** company: switch back if you were elsewhere (the web client does this) |
| POST | `/auth/switch-company` | `{company_id, refresh_token?}` | 403 if no role there; mobile gets a new `refresh_token` |
| POST | `/auth/change-password` | `{current_password, new_password}` | revokes other sessions |
| POST | `/auth/logout` | mobile: `{refresh_token}` | revokes refresh token |
| GET | `/auth/me` | — | profile + `role_names` |
| GET | `/auth/me/access` | — | §4.3 |
| GET | `/auth/permissions/{doctype}` | — | `{doctype, actions[]}` for one doctype |
| POST | `/auth/verify-email`, `/auth/verify-email/resend` | `{token}` / — | email confirmation |
| POST | `/auth/forgot-password` | `{email}` | always 200 |
| POST | `/auth/reset-password/resolve`, `/auth/reset-password` | `{token}` / `{token, new_password}` | |
| POST | `/auth/invite/resolve`, `/auth/invite/accept` | `{token}` / `{token, password}` | |

Refresh algorithm (copy of `frontend/src/api/client.ts`): on a 401 from any non-`/auth/` call, run
one shared refresh (`POST /auth/refresh`); if the new token's `company_id` differs from the company
the user was in, `POST /auth/switch-company` back; if that fails, the visit has ended →
`ERR_COMPANY_ACCESS_ENDED`; else retry the original request once. If refresh itself fails → sign-in
screen.

### 4.3 Authorization

- **Engine:** Frappe-style role permissions: rows of `(role, doctype, company?)` with flags `read,
  write, create, delete, submit, cancel, amend, print, email, report, download, export` and field gates
  `read_pii`, `read_restricted`. A person's permission is the OR of their roles' rows in the active
  company. A role an owner customised uses only that company's rows. `System Manager` = everything.
- **Per route:** `require_permission(doctype, action)` (or "any of" a list). The generated index names
  the check for every route. Owner/partner-only routes check in the service; portal and sign-in routes
  are public by design.
- **For the UI:** `GET /auth/me/access` (shape in §3.2) gives, for the active company, `is_owner`,
  `modules` (level per module), `doctypes` (actions per doctype, field gates removed), `owners`
  (names to ask), `masters` (slug → doctype for `/registry/{slug}`) and `own_documents`. An owner
  gets `is_owner: true`, all modules `full` and an empty `doctypes` map: treat owner as "can do
  everything".
- **Helper the app needs:** `can(doctype, action) = is_owner || doctypes[doctype]?.includes(action)`.

### 4.4 Conventions

**Lists**: `GET /<resource>?page=1&page_size=20&…filters` → 

```json
{"items": [ {…} ], "total": 134, "page": 1, "page_size": 20}
```

`page_size` max 200. Filters are per endpoint (e.g. sales invoices: `status=Draft|Unpaid|Partly
Paid|Paid|Overdue|Cancelled|Return`, `customer_id`). Masters through the metadata engine:
`GET /registry/{slug}?search=…&<field>=<value>`; typeahead `GET /registry/{slug}/options?q=…`; form
metadata (fields, labels, links) `GET /meta/{slug}`.

**Documents**: one pattern everywhere:

| Step | Call | Permission |
|---|---|---|
| Totals/GST preview | `POST /{resource}/preview` (same body as create, nothing saved) | create |
| Create draft | `POST /{resource}` → full document, `docstatus: 0`, `name` assigned | create |
| Read | `GET /{resource}/{id}` (items, taxes, totals, status, `owner`, `docstatus`) | read |
| Submit | `POST /{resource}/{id}/submit` → `docstatus: 1` | submit |
| Cancel | `POST /{resource}/{id}/cancel` → `docstatus: 2` | cancel |
| PDF | `GET /{resource}/{id}/pdf?format=pdf` (or `html`) or `GET /print/{doctype}/{id}` | print |
| Email to party | `POST /print/{doctype}/{id}/email` `{to?, subject?, body?}` (defaults to the party's email) | email |

Every document response includes `id, name, creation, modified, docstatus, owner, modified_by`.

Example: create a sales invoice draft

```http
POST /api/v1/sales-invoices
Authorization: Bearer <access>
Content-Type: application/json

{
  "customer_id": "c2b1…",
  "posting_date": "2026-12-09",
  "due_date": "2026-12-24",
  "tax_template_id": "7d0e…",
  "items": [
    {"item_id": "a11f…", "item_name": "Mixer Grinder 750W", "qty": 2, "rate": 3499,
     "sales_order_item_id": "f0e9…"}
  ]
}
```

Response 201: the full invoice (`name: "SINV-2026-00042"`, `docstatus: 0`, `status: "Draft"`, items,
GST rows (CGST+SGST or IGST from place of supply), `grand_total`, `outstanding_amount`).

**Attachments**: `POST /attachments` with JSON `{file_name, content_base64, content_type, reference_doctype?,
reference_id?, category?, description?}` (20 MB cap; executables refused) → list by reference
`GET /attachments?reference_doctype=…&reference_id=…`; bytes `GET /attachments/{id}/download`
(permission `download`, 60/min).

**OCR**: `GET /ocr/status`; `POST /ocr/extract` turns a photographed invoice/PO into lines (needs
`create` on one of the documents it can fill).

**Errors**: every 4xx has the envelope

```json
{"detail": "Insufficient permissions: requires 'cancel' on Sales Invoice", "code": "ERR_PERMISSION_DENIED", "field": null}
```

| HTTP | `code` | Meaning / app action |
|---|---|---|
| 401 | `ERR_AUTHENTICATION`, `ERR_TOKEN_EXPIRED` | refresh once, else sign in |
| 401 | `ERR_COMPANY_ACCESS_ENDED` | the visit / membership ended; refresh and go to own company |
| 403 | `ERR_PERMISSION_DENIED` | show `detail`; reload `me/access` |
| 404 | `ERR_NOT_FOUND` | "not available" |
| 409 | `ERR_DUPLICATE`, `ERR_DOCSTATUS`, `ERR_WORKFLOW` | conflict; reload |
| 422 | `ERR_VALIDATION` (+ `field`) | field error |
| 429 | `ERR_RATE_LIMITED` | back off; do not auto-retry login |
| 202 | `ERR_APPROVAL_REQUIRED` (+ `approval_id`, `action`) | filed for approval, **not** an error |
| 5xx | — | generic error with trace id |

**Rate limits:** login, signup, refresh: 10/min per IP; per-email lockout 5 failures/15 min; email-link
endpoints and attachment download/export have their own limits.

### 4.5 Endpoints for the mobile scope

Grouped by feature. Permission = `Doctype: action` checked by the server. Everything else (and all
paths here) is in the generated index.

**Session and organisation**

| Method | Path | Permission |
|---|---|---|
| GET | `/organisation` | signed in |
| GET | `/organisation/getting-started` | signed in |
| GET | `/settings/module-flags` | signed in |
| GET | `/companies` | Company: read |
| GET | `/organisation/team` · POST · PATCH `/{member_id}` · DELETE `/{member_id}` | owner / partner |
| GET | `/organisation/access-options` (presets, module grid) | owner / partner |
| GET | `/organisation/team/{member_id}/access` | owner / partner, or self |
| PUT | `/organisation/team/{member_id}/document-scope` `{areas:["selling","buying"]}` | owner / partner |
| POST | `/organisation/team/{member_id}/reset-password` · `/send-reset-link` · `/resend-invite` | owner / partner |

**Sales**

| Method | Path | Permission |
|---|---|---|
| GET / POST | `/registry/customer`, `/registry/customer/{id}` (PATCH, DELETE) | Customer: read / create / write / delete |
| POST | `/quotations/preview` · `/quotations` | Quotation: create |
| GET | `/quotations` · `/quotations/{id}` | Quotation: read |
| POST | `/quotations/{id}/submit` · `/cancel` | Quotation: submit / cancel |
| POST | `/quotations/{id}/check-fulfillment` | Quotation: read |
| POST | `/sales-orders/preview` · `/sales-orders` | Sales Order: create |
| GET | `/sales-orders` · `/{id}` · `/{id}/delivery-estimate` | Sales Order: read |
| POST | `/sales-orders/{id}/submit` · `/cancel` | Sales Order: submit / cancel |
| GET | `/selling/workspace` | Sales Order: read |

**Purchase**

| Method | Path | Permission |
|---|---|---|
| GET / POST | `/registry/supplier…` | Supplier: … |
| POST / GET | `/material-requests`, `/{id}`, `/{id}/submit`, `/{id}/cancel` | Material Request: create / read / submit / cancel |
| POST / GET | `/rfqs…`, `/supplier-quotations…` (same pattern) | Request for Quotation / Supplier Quotation |
| POST | `/purchase-orders/preview` · `/purchase-orders` | Purchase Order: create |
| GET | `/purchase-orders` · `/{id}` | Purchase Order: read |
| POST | `/purchase-orders/{id}/submit` · `/cancel` | Purchase Order: submit / cancel |
| GET | `/buying/workspace` | Purchase Order: read |

**Inventory**

| Method | Path | Permission |
|---|---|---|
| GET / POST / PATCH | `/items`, `/items/{id}`, `/items/{id}/rate` | Item: read / create / write |
| GET | `/warehouses`, `/price-lists`, `/item-prices` | Warehouse / Price List / Item Price: read |
| POST / GET | `/purchase-receipts…`, `/delivery-notes…`, `/stock-entries…`, `/stock-reconciliations…` (create, list, get, submit, cancel) | the doctype's create / read / submit / cancel |
| GET | `/reports/stock-balance`, `/reports/stock-ledger`, `/reports/stock-ageing` | Stock Ledger Entry: report |
| GET | `/serial-nos…`, `/stock/workspace` | Serial No: read; Item: read |

**Manufacturing**

| Method | Path | Permission |
|---|---|---|
| GET | `/work-orders`, `/{id}`, `/{id}/material-availability` | Work Order: read |
| POST | `/work-orders` · `/{id}/submit` · `/{id}/cancel` | Work Order: create / submit / cancel |
| POST | `/work-orders/{id}/transfer` · `/consume` · `/finish` · `/stop` · `/resume` · `/material-request` | Work Order: write |
| GET | `/job-cards`, `/{id}` | Job Card: read |
| POST | `/job-cards/{id}/start` · `/complete` | Job Card: write |
| POST | `/job-cards/{id}/cancel` | Job Card: cancel |
| POST / GET | `/quality-inspections`, `/{id}` | Quality Inspection: create / read |
| POST | `/quality-inspections/{id}/accept` · `/reject` | Quality Inspection: submit |
| GET | `/manufacturing/workspace` | BOM: read |

**Accounts**

| Method | Path | Permission |
|---|---|---|
| POST | `/sales-invoices/preview` · `/sales-invoices` | Sales Invoice: create |
| GET | `/sales-invoices` · `/{id}` | Sales Invoice: read |
| POST | `/sales-invoices/{id}/submit` · `/cancel` | Sales Invoice: submit / cancel |
| GET | `/sales-invoices/{id}/pdf` | Sales Invoice: print |
| — | `/purchase-invoices…` (same pattern) | Purchase Invoice: … |
| POST / GET | `/payment-entries`, `/{id}`, `/{id}/submit`, `/{id}/cancel` | Payment Entry: … |
| POST / GET | `/journal-entries…` (same pattern) | Journal Entry: … |
| POST / GET | `/payment-requests`, `/{id}`, `/{id}/status` | Payment Request: create / read / write |
| GET | `/reports/accounts-receivable`, `-summary`, `/reports/accounts-payable`, `-summary` | Sales / Purchase Invoice: report |
| GET | `/reports/profit-loss`, `/balance-sheet`, `/trial-balance`, `/cash-flow`, `/general-ledger` | GL Entry: report |
| GET | `/reports/statement-of-accounts/{customer_id}` (+ `/print`), `/reports/dunning/{customer_id}` | Sales Invoice: report |
| POST | `/reports/statement-of-accounts/email`, `/reports/dunning/email` | Sales Invoice: email |
| GET | `/accounting/workspace` | Sales Invoice: read |
| GET | `/analytics/reports`, `/analytics/reports/{id}` | each report's own permission |

**Taxation (read-mostly on mobile)**

| Method | Path | Permission |
|---|---|---|
| GET | `/gst-returns/gstr-1`, `/gstr-3b`, `/iff`, `/cmp-08`, `/gstr-4` | GST Return: report |
| GET | `/taxation/workspace` | Income Tax Computation: read, or GST / TDS Return: report |
| GET | `/tax/calendar/advance-tax` | Income Tax Computation: read |

**Secretarial**

| Method | Path | Permission |
|---|---|---|
| GET | `/secretarial/workspace` | Secretarial Entity: read |
| GET / PATCH | `/secretarial/compliance/items`, `/summary`, `/items/{id}`, `/items/{id}/history` | Compliance Item: read / write |
| GET / POST / PATCH | `/secretarial/tasks`, `/counts`, `/{id}`, `/{id}/checklist`; `/secretarial/checklist-items/{id}/tick` | Secretarial Task: read / create / write |
| GET | `/secretarial/approvals` | Secretarial Approval: read |
| POST | `/secretarial/approvals/{id}/decide` `{approve, decision_note}` (note required to reject) | Secretarial Approval: submit |
| POST | `/secretarial/approvals/{id}/withdraw` | Secretarial Approval: write |
| GET / POST / PATCH | `/secretarial/meetings`, `/{id}`, `/{id}/agenda`, `/{id}/attendance` | Secretarial Meeting: read / create / write |
| POST | `/secretarial/meetings/{id}/circulate`, `/transition` | Secretarial Meeting: submit |
| GET | `/secretarial/meetings/circulations/{id}/recipients` | Secretarial Meeting: read |
| GET / POST | `/secretarial/circulars`, `/{id}`, `/{id}/tally`, `/{id}/responses`; `/{id}/circulate` | Circular Resolution: read; submit |
| GET | `/secretarial/filings` | Secretarial Filing: read |

**Practice and advisors**

| Method | Path | Permission |
|---|---|---|
| GET | `/practice/clients`, `/{id}`, `/{id}/checklist`, `/{id}/team` | Practice Client: read (staff see assigned only) |
| POST | `/practice/clients/{id}/open` (then `/auth/switch-company`) | Practice Client: read + assignment |
| PUT | `/practice/clients/{id}/team` `{members:[{user_id, access_level}]}` | Practice Client: write + partner/manager |
| GET / POST | `/practice/requests`, `/{id}/accept`, `/{id}/decline` | partner |
| GET / POST | `/practice/access-requests`, `/{id}/resend`, `/{id}/withdraw` | partner |
| GET | `/organisation/advisors`, `/pending`, `/appointments` | owner |
| GET / POST | `/consent/app/{request_id}`, `/code`, `/decide` | owner |
| PATCH / POST | `/organisation/advisors/{engagement_id}`, `/end` | owner |

**No-login portal (directors) and links**

| Method | Path | |
|---|---|---|
| GET / POST | `/portal/c/{token}`, `/documents/{doc_id}`, `/acknowledge` | board papers |
| GET / POST | `/portal/r/{token}`, `/respond` | circular resolution |
| GET | `/portal/v/{token}`, `/documents`, `/documents/{doc_id}` | client compliance view |
| POST | `/consent/resolve`, `/details`, `/decide`, `/report` | consent by link |
| POST | `/practice-invites/resolve`, `/claim` | practice invitation |

### 4.5.1 Added for the mobile app (December 2026)

Built after this guide was first written. Shapes and examples are in the linked documents and in
[openapi.json](openapi.json); status and open items are in
[MOBILE_BACKEND_REQUIREMENTS_STATUS.md](MOBILE_BACKEND_REQUIREMENTS_STATUS.md).

| Feature | Endpoints | Permission | Detail |
|---|---|---|---|
| Home cards | `GET /dashboard?period=today\|month\|fy&compare=` | each card needs read on the documents behind it | [DASHBOARD_API.md](DASHBOARD_API.md) |
| Waiting for approval | `GET /me/pending`, `GET /me/pending/count` | Submit on each document type | status doc §2.3 |
| Edit a draft | `PUT /{collection}/{id}` (body = the create body) for quotations, sales-orders, sales-invoices, delivery-notes, purchase-orders, purchase-invoices, purchase-receipts, payment-entries, journal-entries, stock-entries, material-requests, stock-reconciliations | Write (own drafts only for an own-documents grant) | status doc §2.4 |
| Delete a draft | `DELETE /{collection}/{id}`, same 12 collections | Delete | status doc §2.4 |
| Barcode / serial / batch scan | `GET /stock/scan?code=` | Item: read | status doc §2.1 |
| Visiting cards and document capture | `POST/GET /captures`, `GET/PATCH /captures/{id}`, `/validate`, `/approve`, `/save-contact`, `/retry`, `/reject`, `/image` | Document Capture | [DOCUMENT_CAPTURE_API.md](DOCUMENT_CAPTURE_API.md) |
| Contacts list | `GET/POST /business-contacts`, `GET/PATCH/DELETE /business-contacts/{id}` | Business Contact | [DOCUMENT_CAPTURE_API.md](DOCUMENT_CAPTURE_API.md) §6 |
| Phone registration | `POST /devices`, `DELETE /devices?token=` | signed in | push sending is not switched on yet |
| Alerts | `GET /notifications`, `/unread-count`, `/companies`, `POST /notifications/{id}/read`, `/unread`, `/snooze`, `/mute`, `/read-all`, `GET /notifications/{id}/group`, `/why` | signed in (own alerts) | [REMINDERS_AND_NOTIFICATIONS_PLAN.md](REMINDERS_AND_NOTIFICATIONS_PLAN.md) §9 |
| My reminder settings | `GET /me/reminders`, `PUT/DELETE /me/reminders/types/{key}`, `PUT /me/reminders/general`, mutes, `PUT /me/mobile`, `POST /me/mobile/verify` | signed in | same, §9.4 |
| Sign in by mobile number | `POST /auth/otp/request`, `POST /auth/otp/verify`; confirm the number first with `PUT /me/mobile`, `POST /me/mobile/verify` | public (the number must be confirmed on an active account) | §3.1 "Login with a mobile number"; codes are simulated (shown on screen) until a provider is chosen |
| Returns filed | `GET /compliance/returns-filed`, `POST /compliance/filing-marks`, `DELETE /compliance/filing-marks/{id}` | GST / TDS Return: submit or write | marks a GST or TDS return filed; stops its reminders and its "overdue" on Home |

### 4.6 Role-based API access

The API does not take a role parameter: the same endpoint serves every role and refuses those
without the permission. To know which roles can call an endpoint, read its permission in the index and
look it up in the matrix; to know whether the signed-in person can, use `can()` from §4.3. The roles
customisable per company make the matrix a *default*, not a guarantee.

Typical default reach (summary; details in the matrix):

| Endpoint family | Owner | Managers | Users | Viewer | Firm person (Full / Prepare / View) |
|---|---|---|---|---|---|
| Lists and reads in own module | ✓ | ✓ | ✓ | ✓ | ✓ / ✓ / ✓ |
| Create drafts | ✓ | ✓ | ✓ | — | ✓ / ✓ / — |
| Submit | ✓ | ✓ | ✓ (not Sales/Purchase User on invoices) | — | ✓ / — / — |
| Cancel, amend, delete | ✓ | ✓ | — | — | ✓ (no delete) / — / — |
| Reports | ✓ | ✓ | some | ✓ | ✓ / ✓ / ✓ |
| Team, Roles, Advisors, consent | ✓ | — | — | — | — |

---

## 5. Mobile application scope

### 5.1 In the mobile app

| Area | Phase 1 (MVP) | Phase 2 |
|---|---|---|
| Account | Sign-up, login, invite accept, forgot/reset/change password, verify email, company switch, logout | Biometric unlock, MFA when the backend has it |
| Home | Role dashboard from workspace endpoints; Getting started "next step" (read) | Push notification centre |
| Sales | Customers (list, create, edit), quotations, sales orders, delivery estimate, fulfilment check, PDF share, email to customer | CM plan view, promotions |
| Purchase | Suppliers, material requests, purchase orders, RFQ/supplier quotations (view) | Create RFQ |
| Inventory | Items (list, view, create), stock balance, purchase receipts, delivery notes, stock entries, stock count with barcode scan, serial/batch capture | Item photos, reorder alerts |
| Manufacturing | Work orders (progress, transfer, consume, finish), job cards (start/complete), quality inspections (accept/reject) | Production plan view |
| Accounts | Sales/purchase invoices (create, view, submit, PDF), receive/pay (payment entry), AR/AP aging, customer statement and reminder email, P&L / BS / cash summary | Journal entries, bank line matching on phone |
| Taxation | GSTR-1 / 3B summaries, advance-tax calendar (read) | — |
| Secretarial | Compliance calendar, tasks and checklists, approvals (approve/reject), meetings (view, attendance, circulate, acknowledgements), circular resolutions (tally), filings (read) | Generate packs |
| Practice | Client list, open client, client checklist (read), assign staff + level, requests inbox (accept/decline), request access from a business | Tie-out results view |
| Advisors (owner) | Advisors list with people and levels, consent in-app (code), end access, consent certificate PDF | Narrow/extend services |
| Team (owner/partner) | Member list, add with preset, change preset, own-documents switch, reset password / send link, remove, "What can they do?" | — |
| Attachments | Camera / gallery upload to any document; view | OCR capture → draft invoice/PO lines |
| Portal | Director papers + acknowledge, resolution consent, consent link, all as deep links | — |

### 5.2 Web-exclusive (keep on the web)

| Feature | Why web only |
|---|---|
| Data migration (Tally/Excel import, mapping wizard, dry run, rollback, tie-out upload) | Large files, multi-step mapping grids, long-running jobs |
| Chart of accounts, tax templates, naming series, print formats, workflows, system settings | One-time set-up, dense forms, high error cost |
| Role customisation editor; access review CSV | Permission grid with prerequisites; an audit artefact |
| Bank statement import (CSV/Excel/MT940) and the full reconciliation workbench; settlement control | Wide tables, split matching |
| Income-tax workspace (ITR-6 computation, adjustments, MAT, set-off); GST/TDS return preparation and JSON export; e-invoice/e-way bill generation | Statutory work done at a desk; files uploaded to portals |
| BOM editor, routing/operations, production planning dashboard, CTP / what-if, subcontracting set-up | Tree editing and planning boards |
| Budgets, period closing, subscriptions, share transfers, contribution-margin planning | Finance controller work |
| Secretarial set-up: entities, registers, capital and s.186, document templates, rule review, MCA import, CTC composition, hand-over offers | Statutory records editing |
| Practice firm profile, add client wizard, platform administration (`/platform/*`, `/users`, `/roles`) | Low frequency; platform admin is not a tenant user |
| Bulk export, analytics report Excel/PDF export | Desktop artefacts (view-only versions can come to mobile) |

### 5.3 Mobile-specific requirements

| # | Requirement |
|---|---|
| M1 | **Secure storage:** access token in memory; refresh cookie jar (or refresh token after B1) encrypted in Keychain / Android Keystore. Never log tokens. |
| M2 | **Deep links / universal links** for `/join`, `/reset-password`, `/verify-email`, `/consent`, `/consent/request/:id`, `/practice-invite`, `/p/c/:token`, `/p/r/:token`, `/p/v/:token`; fall back to the web page when the app is not installed. Needs `PUBLIC_BASE_URL` links to be app-claimable (B6). |
| M3 | **Camera:** document photo → attachment; barcode/QR scan for items, serials, batches; OCR capture when enabled. Compress images; respect 20 MB. |
| M4 | **PDF:** fetch with the bearer header (no plain URLs: the web had to do the same), open in the native viewer, share sheet. |
| M5 | **Offline:** cache last-viewed lists per company for reading; allow composing a draft offline and send on reconnect (create only); block submit/cancel offline; show sync state. |
| M6 | **Permission-driven UI** from `/auth/me/access`; refresh on resume and every 60 s in the foreground. |
| M7 | **Company context** always visible; client-visit banner for firm users; wipe per-company caches on switch. |
| M8 | **Localisation:** English first; Indian number grouping, ₹, DD-MMM-YYYY display; financial year April–March; GSTIN/PAN input validation (server is final). |
| M9 | **Branding** from `brand/config.json` (name, colours, logo) fetched at start or bundled per build. |
| M10 | **Push notifications** (after B2/B3): FCM/APNs, per-role events in §2.10; tapping opens the document in the right company (switch if needed). |
| M11 | **Accessibility:** dynamic type, screen-reader labels on all actions, 44 pt targets. |
| M12 | **Network:** handle 429 with back-off; carrier NAT means many users share an IP, so login rate limits per IP may bite (B7). |
| M13 | **Session security:** auto-lock after inactivity (configurable), biometric re-auth before Submit/Cancel of financial documents (recommended). |

### 5.4 Backend gaps to close for the mobile app

Status on 2026-12-27. The full list of the mobile developer's requests, with what is left, is in
[MOBILE_BACKEND_REQUIREMENTS_STATUS.md](MOBILE_BACKEND_REQUIREMENTS_STATUS.md).

| # | Gap | Change | Status |
|---|---|---|---|
| B1 | Refresh token only in an httpOnly cookie | Accept/return the refresh token in the body for `X-Client: mobile`, same rotation and reuse detection | **Built** (§4.2) |
| B2 | No push infrastructure | `device_tokens` table; `POST/DELETE /devices`; FCM/APNs sender | **Half built**: phones register; nothing is sent until a push provider (Firebase) is set up |
| B3 | No notification feed | `notifications` + `GET /notifications`, mark read, fed by events | **Built**: reminders and event alerts (approvals, consent, client team, role change, client uploads, invite accepted) write to it |
| B4 | No edit or delete for draft transactions | `PUT` and `DELETE /{collection}/{id}` while a draft | **Built** for 12 document types (§4.5.1) |
| B5 | No "drafts awaiting my submit" query across doctypes | `GET /me/pending` | **Built** |
| B6 | Email links point at the web origin | Universal-link domains (apple-app-site-association, assetlinks.json) on `PUBLIC_BASE_URL` | Open |
| B7 | Rate limits per IP | Login limits on IP + device id for mobile, keep per-email lockout | **Built** (`X-Device-Id`) |
| B8 | No MFA (security audit item) | TOTP for owners/partners at least | Open |
| B9 | WebSocket manager unused | Expose `/ws` if live updates are wanted; otherwise remove | Open (the app polls every 60 s) |
| B10 | CORS / cookie flags tuned for the browser | Only for a webview/PWA build: origins, `SameSite=None; Secure` | Open, not needed for a native app |

### 5.5 Decisions for the product owner

| # | Decision | Recommendation |
|---|---|---|
| D1 | Native (Swift/Kotlin), cross-platform (Flutter / React Native), or PWA | Cross-platform; the web is Vue/TypeScript, so React Native + TypeScript shares the most types (`frontend/src/types`) |
| D2 | Which roles get the app in Phase 1 | Owner, Sales User/Manager, Stock User/Manager, Accounts User/Manager, Manufacturing User, Company Secretary/Compliance Reviewer, Practice partner/staff |
| D3 | Offline drafts | Yes for create; no for submit/cancel |
| D4 | Biometric confirmation before Submit / Cancel on financial documents | Yes |
| D5 | Ship B1, B2–B5 before the MVP | B1, B4, B5 before MVP; B2–B3 for Phase 2 |

---

## Appendix A: demo logins for testing each role

Seeded by `scripts.seed_access_demo` and `scripts.seed_practice_levels_demo` (see
[ACCESS_MANAGEMENT_DEMO_GUIDE.md](ACCESS_MANAGEMENT_DEMO_GUIDE.md)). Dev only.

| Person | Role(s) | Login | Password |
|---|---|---|---|
| Meera | Owner, Mango Appliances Demo | `owner@demo-erp.com` | `Demo!Pass123` |
| Maya | Accounts + Stock + Purchase + Sales Manager | `manager@demo-erp.com` | `Demo!Pass123` |
| Arun | Accounts User | `books@demo-erp.com` | `Demo!Pass123` |
| Sara | Sales User + Stock User | `sales@demo-erp.com` | `Demo!Pass123` |
| Karan | Sales User, own sales documents only | `rep@demo-erp.com` | `Demo!Pass123` |
| Suresh | Stock User | `store@demo-erp.com` | `Demo!Pass123` |
| Priya | Manufacturing Manager | `production@demo-erp.com` | `Demo!Pass123` |
| Ravi | Manufacturing User | `floor@demo-erp.com` | `Demo!Pass123` |
| Neha | Viewer | `auditor@demo-erp.com` | `Demo!Pass123` |
| Vikram | Practice partner, Verma & Co Demo | `partner@verma.example.com` | `Demo@12345` |
| Kavya | Practice manager | `manager@verma.example.com` | `Demo@12345` |
| Rahul | Practice staff (Lotus: View, Rose: Full) | `staff@verma.example.com` | `Demo@12345` |
| Anil | Practice article (Prepare) | `article@verma.example.com` | `Demo@12345` |
| Rosa | Owner of a connected business (Rose Bakery) | `owner@rosebakery.example.com` | `Demo@12345` |

Advisor consent scenarios and secretarial logins: [ADVISOR_CONSENT_DEMO_GUIDE.md](ADVISOR_CONSENT_DEMO_GUIDE.md),
[SECRETARIAL_VERIFY.md](SECRETARIAL_VERIFY.md). Remember the login rate limit (10/min per IP) when
switching between many demo users quickly.

## Appendix B: glossary

| Term | Meaning |
|---|---|
| Doctype | A document or master type (e.g. *Sales Invoice*); the unit permissions are granted on |
| docstatus | 0 Draft, 1 Submitted, 2 Cancelled |
| Submit | Finalise and post a draft; the app's "approve" |
| Cancel | Reverse a submitted document; the app's "reject/void" after posting |
| Amend | Permission flag kept from ERPNext; no amend endpoint today (create a new document) |
| Owner | `System Manager` in a business; *Partner* in a practice |
| Managed / connected client | A firm holds the client's books / the business runs its own books and consented to the firm |
| Level | View / Prepare / Full for a firm person on one client |
| Own documents only | Member limited to documents they created, per area |
| GSTIN / PAN / DIN / CIN | GST registration / income-tax id / director id / company id |
| CTC | Certified true copy of a board/shareholder resolution |
| Maker-checker | Second person must approve certain secretarial actions |
