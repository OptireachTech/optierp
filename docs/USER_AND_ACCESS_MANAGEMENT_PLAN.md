# User and access management: built-in roles, customisable per company

> **Status:** every recommendation in §12 was taken (2026-12-08). **Phase 0 built** 2026-12-08 (§14,
> migration 0129). **Phase 1 built** 2026-12-08 (§15, migration 0130). **Phase 2 built** 2026-12-08 (§16, no migration). **Phase 3 built** 2026-12-08 (§17, migration 0131). **Phase 4 built** 2026-12-08 (§18, migration 0132). **Phase 5 built** 2026-12-09 (§19, no migration). **Phase 6 built** 2026-12-09 (§20, migration 0133): every phase of §11 is built. **Role preview built** 2026-12-11 (§21, migration 0134): whoever gives roles sees what they add up to before saving. Test and demo steps with every login:
> [ACCESS_MANAGEMENT_DEMO_GUIDE.md](ACCESS_MANAGEMENT_DEMO_GUIDE.md).
> **Revised 2026-12-08** after review: the product is for small and medium businesses, so the plan
> centres on a good set of **built-in roles that each company can customise**. Fully custom
> (newly named) roles, delegated admins and branch/warehouse limits move to §10 (later).
> Builds on the RBAC engine in `backend/app/core/permissions.py`, the access profiles of
> [CA_CS_CLIENT_ONBOARDING_PLAN.md](CA_CS_CLIENT_ONBOARDING_PLAN.md) §12, the consent-governed
> delegation of [CA_CS_ADVISOR_CONSENT_PLAN.md](CA_CS_ADVISOR_CONSENT_PLAN.md), and the
> field-level tiers of [DATA_PRIVACY_ARCHITECTURE.md](DATA_PRIVACY_ARCHITECTURE.md) §4.

## 1. Goal

| Persona | Must be able to |
|---|---|
| **Business owner** | Add employees and give each one access to only the modules they work in (Sales, Purchase, Inventory, Manufacturing, Accounts, Secretarial), at the right level, by picking from built-in roles. Adjust what a built-in role allows *for their company* when the default doesn't fit ("our sales staff may not give discounts / cancel invoices"). |
| **CA firm** | Run its team with built-in firm roles; decide which staff work on which client and at what level, within what each client consented to. |
| **CS firm** | The same, for secretarial work across client entities. |

Target: a 3-person shop is set up in two minutes without seeing a permission grid; a 100-person
business adjusts a few built-in roles once and then just assigns them.

## 2. What exists today

| Piece | Where | What it does today |
|---|---|---|
| Permission engine | `app/core/permissions.py` | Frappe-style: `role_permissions` rows (role × doctype × 12 action flags + `if_owner`, plus `can_read_pii` / `can_read_restricted`). `has_permission()` ORs every matching row of the user's roles. `System Manager` is superuser. |
| Enforcement | `require_permission(doctype, action)` | 723 API routes; 59 doctypes gated directly, 89 more through the metadata registry (`descriptor.permission_name`), reports per report. |
| Built-in roles | `data/seeds/roles.json` (32 roles), permissions in `scripts/seed.py` + migrations | Module pairs exist: Sales Manager/User, Purchase Manager/User, Stock Manager/User, Accounts Manager/User (Accounts also covers Banking, Taxation, Assets). Manufacturing has a Manager only. Secretarial has Company Secretary / CS Associate / CS Trainee / Compliance Reviewer. HR Manager/User, Projects Manager, Support Team, Employee, Quality Manager are seeded but have no module or no permissions. 13 more are delegated/projected roles for CA/CS access. |
| Role assignment | `user_roles (user, role, company_id)` | Per company; a user can hold many roles; permissions are the union. |
| Per-company permission rows | `role_permissions.company_id` | `has_permission` reads them, but only **adds** them to the global rows (OR). A company can widen a built-in role but never narrow it. |
| Access profiles | `services/organisation.py` | Six hard-coded bundles of built-in roles. Business: Owner (System Manager), Accountant (all four Manager roles), Data entry (all four User roles), Company secretary. Practice: Partner, Staff. The Team screen offers only these, one per person. |
| Core user/role screens | `/users`, `/roles` | Platform-era CRUD. `/roles` lists all 32 roles; no permission editor in the UI. `/users` accepts any role name, including projected ones. |
| Practice staff | `services/practice/assignments.py` | Partner sees every client; staff see assigned clients. Staff on a connected client get **the full** role set the engagement projects. |
| Delegation to CA/CS | `services/secretarial/engagement.py` | `roles_for(engagement)` projects fixed delegated roles into the client's tenant after the client consents. |
| Module visibility | `services/module_flags.py`, `LauncherView.vue`, `AppShell.vue` | Company-wide on/off for manufacturing, taxation, secretarial. Otherwise every user sees every module and menu item. |
| Front-end checks | `composables/usePermissions.ts` | `hasRole()` and per-doctype `GET /auth/permissions/{doctype}`; used by 5 screens. |
| Token | `core/security.py` | 15-minute access token carries role names, but `get_tenant_db` re-reads the roles from `user_roles` on every request and refuses a company the user no longer holds a role in (found while building Phase 0; the first draft of this plan said otherwise). |

## 3. Gaps for a small or medium business

| # | Gap | Consequence |
|---|---|---|
| G1 | One profile per person, from six bundles. | A sales person who also receives goods, or an accountant who should not touch purchase, can't be expressed. "Accountant" silently includes Sales, Purchase and Stock Manager. |
| G2 | Built-in roles can't be adjusted per company (rows only widen). | "Sales User, but cannot cancel" is impossible. |
| G3 | No permission editor; doctypes have no module grouping and no prerequisites. | Even an engineer adjusting a role forgets that creating a Sales Invoice needs read on Customer, Item, Address, Price List, Tax Template… (migration 0126 fixed exactly this for two roles). |
| G4 | Holes in the built-in set. | No shop-floor Manufacturing role; no read-only role for a partner, investor or internal auditor; dead roles (HR, Projects, Support, Employee) clutter every list. |
| G5 | Navigation ignores permissions. | A data-entry clerk sees Manufacturing, clicks in, gets 403s. |
| G6 | Projected roles can be assigned by hand through `/users`. | A hand-assigned `Delegated CA Bookkeeping` is unexplained by any engagement and is silently deleted at the next resync. |
| G7 | ~~Roles in the JWT.~~ Not a gap: roles are re-read per request (§2). Only a closed account's sessions were left open. | Fixed in Phase 0: removing someone's last organisation revokes their sessions. |
| G8 | Firm staff on one client all get the same access; firm roles are Partner / Staff only. | An article can post and file like a manager. |
| G9 | No "what can this person do" view. | An owner can't check what they gave someone. |

Also, small: `POST /ocr/extract` needs only a signed-in user; 73 of 723 routes have no permission
dependency (most are correctly public or owner-only, but nothing stops the list growing).

## 4. Design principles

1. **One enforcement path.** Everything compiles to `role_permissions` rows and `user_roles`
   grants, checked by `has_permission()`. No second permission system.
2. **Built-in roles first.** People get built-in roles. The owner never has to design a role.
3. **Customise, don't fork.** A company adjusts a built-in role in place, for its own company only.
   It keeps the name, can be reset to the default, and keeps receiving new screens as the product
   grows.
4. **Module-first UI.** The owner thinks "Ravi: Sales as a user, Inventory as a manager". The Team
   screen is a module × level grid; the permission grid is one click deeper and only needed to
   customise.
5. **Grants carry their prerequisites.** Allowing "create Sales Invoice" keeps read on what that
   screen needs. Declared once, in a catalogue, tested.
6. **Consent bounds delegation.** Delegated and projected roles (the CA/CS ladder) are never
   customisable and never assignable by hand: the client's consent letter names exactly what they
   do. A firm only decides which of its people get how much of what the client granted.
7. **What you see is what you can do.** The front end hides modules, menu items and buttons the
   user cannot use. The server stays the authority.

## 5. Built-in role set

Each role gets a `module` and `kind` in `roles` (§7.1) so screens can group, filter and protect them.

### 5.1 Business roles

| Module | Manager role | User role | Notes |
|---|---|---|---|
| Sales | Sales Manager | Sales User | exists |
| Purchase | Purchase Manager | Purchase User | exists |
| Inventory | Stock Manager | Stock User | exists |
| Manufacturing | Manufacturing Manager | **Manufacturing User** (new) | User: job cards, work-order progress, stock entries for production, quality inspections; no BOM changes, no cancel. |
| Accounts | Accounts Manager | Accounts User | exists; includes Banking, GST/TDS returns, income tax and Assets as today |
| Secretarial | Company Secretary | CS Associate | exists; CS Trainee and Compliance Reviewer stay as extra secretarial roles |

| Cross-module role | What it allows |
|---|---|
| **Owner** (System Manager) | Everything, including team, advisors and settings. Several owners allowed; last-owner guard as today. |
| **Viewer** (new) | Read, report and print across every enabled module. No PII-restricted fields, no export, no team/settings. For a partner, investor or internal auditor. |

**Manager vs User** is the same rule everywhere: User enters and submits documents; Manager also
cancels, amends, deletes, manages masters and settings for the module, and sees module reports.
This is already roughly how the pairs are seeded; Phase 1 checks every pair against it and fixes
the outliers.

**Hidden from pickers** (kept in the database, `assignable = false`): HR Manager, HR User, Projects
Manager, Support Team, Employee, Quality Manager — until a module exists for them.

**Never assignable or customisable** (`kind = delegated | projected`): the 10 delegated CA/CS roles,
Practice Accountant, and the new practice level roles in §8.

### 5.2 Presets

Today's profiles become **presets**: one click fills the module grid, which the owner can then
change per person. Presets are code, not roles.

| Preset | Sales | Purchase | Inventory | Manufacturing | Accounts | Secretarial |
|---|---|---|---|---|---|---|
| Owner | all (System Manager) | | | | | |
| Accountant | — | — | — | — | Manager | — |
| Accounts assistant | — | — | — | — | User | — |
| Sales executive | User | — | View* | — | — | — |
| Purchase executive | — | User | View* | — | — | — |
| Store keeper | — | — | User | — | — | — |
| Production supervisor | — | — | User | Manager | — | — |
| Company secretary | — | — | — | — | — | Manager |
| Viewer | Viewer | | | | | |

\* "View" in a module is supplied by prerequisites (§6.2) where the role needs it (a sales executive
must see stock levels); there is no separate "Stock Viewer" role. Final preset list is decision D4.

Note the change from today: **Accountant** no longer silently includes Sales, Purchase and Stock
Manager. Existing members keep exactly the roles they hold (§9).

*As built (§15):* the **Accountant** and **Data entry** presets keep today's four roles each. They are
what existing members hold, advisor appointments check for Accounts Manager, and the grid now shows
exactly what they give, so nothing is silent any more. The narrower presets were added beside them.

## 6. Customising a built-in role

### 6.1 Semantics: copy-on-write per company

The first time an owner edits, say, *Sales User*, the company gets its own copy of that role's
permission rows; from then on **its copy replaces the default for that company**. Other companies
are untouched. "Reset to default" deletes the copy.

Storage:

- `role_permissions` rows with `company_id = <company>` hold the copy (the unique key
  `(role, doctype, company_id)` already allows this).
- New table `company_role_customisations`:

| Column | Notes |
|---|---|
| `company_id`, `role` | PK. Present = this company uses its own copy of this role. |
| `seen_doctypes` | JSONB list of the doctypes the default had when the copy was made or last synced (§6.3). |
| `customised_by`, `customised_at`, `note` | Audit and "why". |

`has_permission()` change, one query: for each role the user holds, use the company rows if the
role is customised in the active company, else the global rows. The set of customised roles for the
company is loaded once per request and cached with the user's roles (§7.3).

This replaces today's OR-on-top behaviour for company rows on built-in roles. Any existing
company-scoped rows on built-in roles are migrated into a full copy (global rows ∪ company rows) and
marked customised, so nobody's access changes. Count them before writing the migration.
*As built (§17): no conversion. Company rows without a customisation keep their widen-only meaning,
so nothing changes for existing data; a copy made later starts from the role's current access
(defaults plus those rows).*

Rejected alternatives: keep OR and add "deny" rows (two semantics in the permission check, hard to
explain); fork into a newly named role (loses "Sales User" everywhere, needs the role-identity work
in §10).

### 6.2 Permission catalogue and prerequisites

A backend-owned catalogue (`app/core/permission_catalogue.py`), read by the editor, the
navigation and the tests:

| Per doctype | Purpose |
|---|---|
| `module` | Sales, Purchase, Inventory, Manufacturing, Accounts, Banking, Taxation, Assets, Secretarial, Data Migration, Reports, Administration. Exactly one each. |
| `actions` | Which of the 12 actions apply (masters have no submit/cancel). The editor hides the rest. |
| `needs_read` | Prerequisites. `Sales Invoice` → Customer, Item, Address, Contact, Price List, Tax Template, Terms Template, UOM, Warehouse, Company, Currency. |
| `sensitive` | Whether the PII / restricted toggles apply. |

Rules in the editor: granting an action adds read on its prerequisites; removing read on a
prerequisite while a dependent is still granted is refused with the reason ("Sales Invoice needs
Customer"). **Guard test** (like `test_rls_coverage.py`): every doctype used by `require_permission`,
`has_permission`, a registry descriptor or a report is in the catalogue exactly once, and every
`needs_read` target exists.

### 6.3 New releases and customised roles

When a release adds a screen to a built-in role (a new doctype row on the default), a company that
customised the role should get it, or the new screen is broken for them. On migrate/seed:

- doctype in the default but **not** in `seen_doctypes` → new in this release: copy its default row
  into the company's copy, add it to `seen_doctypes`, and flag it "New" in the editor;
- doctype in `seen_doctypes` but absent from the company copy → the owner removed it on purpose:
  leave it removed.

Changes to *actions* on an existing doctype of the default are not pushed into copies; the editor
shows "differs from default" per row with a one-click "use default".

### 6.4 What can be customised

| Role kind | Customisable? |
|---|---|
| Module Manager / User roles, Secretarial roles, Viewer | Yes |
| Owner (System Manager) | No (always everything) |
| Delegated / projected CA/CS roles | No (consent, principle 6) |
| Hidden roles | No (not offered) |

Who can customise: owners only (D5). A customised role may include doctypes from other modules
(e.g. Sales User allowed to read stock levels or create Delivery Notes): the editor shows the role's
own module open and others collapsed.

**Known limitation, by design for now:** customising changes the role for *everyone in the company*
who holds it. One person can get more by holding an extra role (roles add up), but one person
cannot get *less* than a role allows without a new, separately named role — the "Duplicate as new
role" feature in §10. For SMBs this is usually fine: the owner customises *Sales User* for the team.

### 6.5 The editor

Settings → Roles:

- List of assignable built-in roles grouped by module, each with a badge *Default* or *Customised*,
  and the number of people holding it in this company.
- Open a role → grid of doctypes for its module (others collapsed), action checkboxes, sensitive
  toggles. Each row shows whether it differs from the default. A summary in plain words above the
  grid ("Can create and submit quotations, orders and invoices. Cannot cancel. Can view customers and
  stock levels").
- Save shows who is affected ("4 people hold Sales User"). Reset to default with confirmation.
- Every change is audited (`log_audit`, doctype `Role Permission`, before/after, company).

## 7. Platform changes behind it

### 7.1 `roles` columns

| Column | Values | Use |
|---|---|---|
| `kind` | `owner` \| `module` \| `cross` \| `secretarial` \| `practice` \| `delegated` \| `projected` | Protection rules (§6.4), pickers |
| `module` | Sales, Purchase, … or null | Team grid column |
| `level` | `manager` \| `user` \| null | Team grid cell |
| `assignable` | bool | Hide HR/Projects/Support/Employee/Quality Manager and every delegated/projected role from pickers; refuse them in `/users` and Team (G6) |

Roles stay global and keep their names; no role-identity change is needed for built-in roles.

### 7.2 One way to assign roles

The Team screen (`/organisation/team`) becomes the only tenant path to assign roles, and takes a set
of roles instead of one profile. `/users` and `/roles` stay for the platform admin only (D8). The
service refuses non-assignable roles and roles outside the active company.

### 7.3 Access takes effect immediately

`get_tenant_db` already re-reads the user's roles once per request; Phase 3 adds the company's
customised-role set to the same read. Removing a member whose account then belongs to no
organisation closes it and revokes its refresh tokens (`auth_sessions.revoke_all_for_user`, as
password reset does). Someone who also works for another organisation keeps that access.

### 7.4 Front end

| Piece | Change |
|---|---|
| `GET /auth/me/access` (new) | For the active company: `is_owner`, per-module level, per-doctype actions. Loaded at sign-in, switch-company and refresh. Replaces the per-doctype calls. |
| Launcher | A tile shows only if the user can read something in its module and the module flag is on. |
| Sidebars (`config/workspaces.ts`) | Each item gets `doctype`; hidden without read. Cards likewise. |
| Router | `meta.doctype` on routes; no access → a page saying so and naming the owner(s) to ask. |
| Buttons | `can(doctype, action)` on New / Submit / Cancel / Delete / Export, main transaction screens first. |
| **Team** | Member list with role chips. Add / edit member: preset dropdown, then a module × level grid (No access / User / Manager), plus Owner and Viewer switches. Roles that don't fit the grid (Compliance Reviewer, CS Trainee) under "Other roles". Invitations as today. |
| **What can they do** | Per member: plain-language summary per module, from their roles (customised where applicable). Answers G9. |
| **Roles** | §6.5. |

## 8. CA and CS firms (built-in roles too)

**Firm's own tenant — built-in firm roles** replacing Partner / Staff:

| Role | All clients | Assign staff | Team & settings | Client work |
|---|---|---|---|---|
| Partner (System Manager) | ✓ | ✓ | ✓ | full |
| **Practice Manager** (new) | ✓ | ✓ | — | as assigned |
| Practice Staff (exists) | assigned only | — | — | as assigned |
| **Practice Article** (new) | assigned only | — | — | as assigned; View or Prepare only |

"All clients" and "assign staff" become permissions on two new pseudo-doctypes (`All Practice
Clients`, `Client Assignment`) instead of being hard-wired to System Manager, so Practice Manager
works through the ordinary matrix. Firms can customise Practice Manager / Staff / Article like any
built-in role (§6), within the practice doctypes.

**Per-client level** — `practice_client_members.access_level`, chosen when assigning:

| Level | Connected client (bounded by consent) | Managed client (firm keeps the books) | Secretarial entity |
|---|---|---|---|
| **View** | read rungs of what was granted (Facts / Reports / Ledger read) | `Practice Viewer` (new, projected) | `CS Trainee` |
| **Prepare** | read rungs + `Delegated CA Preparer` (new: bookkeeping minus submit/cancel/amend) | `Practice Preparer` (new, projected) | `CS Associate` |
| **Full** | everything the engagement grants (today's behaviour) | `Practice Accountant` | delegated secretarial write |

- `roles_for(engagement)` stays the ceiling; a new `roles_for_member(engagement, level)` returns a
  subset, never more. Unit test over every engagement shape × level.
- `_resync_roles` projects per user; the union over live grants (invariant 1 of `engagement.py`)
  holds per (user, company).
- New delegated/projected roles are mirrored like `Delegated CA Bookkeeping` (`_mirror_role`), and
  are not customisable.
- The business's Advisors page lists each firm person with their level. Consent text unchanged.
- Existing assignments become `full`.

## 9. Compatibility and migration

- Every existing grant keeps working. Existing members keep their exact roles; only the Team screen
  shows them as a grid instead of a profile name.
- Company-scoped rows on built-in roles are converted to customised copies (§6.1) with identical
  effect.
- New roles (Manufacturing User, Viewer, Practice Manager, Practice Article, Practice Viewer,
  Practice Preparer, Delegated CA Preparer): rows in both a migration and `scripts/seed.py`, as the
  consent plan requires. Schema starts at **0129** (0128 is the uncommitted settlement migration).
- `roles`, `user_roles`, `role_permissions` carry no RLS policy (identity tables scoped in the
  service). Customisations are per company, so `tests/rls` gets two-company tests: company A's
  customised Sales User must not change company B's.
- Update `PRACTICE_POC_TESTER_GUIDE.md` and `ADVISOR_CONSENT_DEMO_GUIDE.md` when Team and firm roles
  change.

## 10. Later (not in this plan's phases)

| Item | Why later |
|---|---|
| **Duplicate as new role** (newly named custom roles) | Needs per-company role names: keep `roles.name` as an opaque global key (`c_<hex>`) with a per-company label. Only needed when one person must get less than a built-in role. |
| Delegated admins (HR/IT admin without superuser) + no-escalation rule | SMBs manage with one or two owners. |
| Data scopes: warehouse, cost centre (branch), territory | Large change to every list/report. ("Own documents only" was built in Phase 6, §20, as row-level security on the document tables; the same mechanism can carry these later.) |
| Same roles across group companies, bulk invite, time-bound access | Medium/large. |
| MFA for owners (security audit H3) | — (the access review export was built in Phase 5, §19) |

## 11. Phases

| Phase | Scope | Size | Done when |
|---|---|---|---|
| **0. Groundwork** | Permission catalogue + guard test; route-gating test with an allowlist; gate `/ocr/extract`; `roles.kind/module/level/assignable` (0129); refuse non-assignable roles in `/users` and Team; roles resolved per request + session revoke on removal. | M | Tests green; no change for existing users. |
| **1. Built-in role set and Team grid** | Add Manufacturing User and Viewer; check every Manager/User pair against the rule in §5.1; hide dead roles; presets; Team screen with module × level grid and multiple roles; "what can they do" page. | M | Owner gives one person Sales User + Stock Manager in two clicks, and that is exactly what they can do. |
| **2. Permission-aware UI** | `/auth/me/access`; launcher, sidebars, cards, route guard, no-access page; buttons on main transaction screens. | M | A restricted user sees only their modules and actions; no 403 pages in normal use. |
| **3. Customise built-in roles** | `company_role_customisations`; `has_permission` change; migration of existing company rows; Roles editor with prerequisites, plain-language summary, diff from default, reset; release sync (§6.3); audit; two-company `tests/rls` tests. | L | Owner turns off "cancel" for Sales User; their sales staff cannot cancel, another company's can. |
| **4. CA/CS firm roles and client levels** | Practice Manager / Article; `All Practice Clients`, `Client Assignment`; `access_level` on assignments; Practice Viewer / Preparer, Delegated CA Preparer; per-user projection; levels on the Advisors page; demo guides. | L | An article at *Prepare* on a connected client can draft but not post; the client sees the level. |
| **5. Close the access gaps** | Submit / Cancel / Amend and follow-on buttons inside documents; reports and settings pages by role (financial reports listed per report); access review export (from §10). | M | A viewer opens an invoice and sees no Submit or Cancel; a sales user's reports page lists only the reports they may run; an owner downloads who can do what. |
| **6. Own documents only** | Per person, per area (sales documents, purchase documents): see and change only the documents they raised. Enforced by a restrictive RLS policy on each document table; Team switch; shown on lists, *What can they do?* and the access review. | M | A sales executive set to *own documents* lists, opens and reports on only their own quotations, orders, deliveries and invoices; a colleague and the owner still see all. |

Phases 1 and 2 deliver most of the value for an SMB owner and are independent of 3. Each phase
ships with unit, integration and (where tenant isolation matters) `tests/rls` tests, and is checked
against a running app.

## 12. Decisions for review

| # | Decision | Recommendation | Alternative |
|---|---|---|---|
| D1 | How a company customises a built-in role | Copy-on-write: its copy replaces the default for that company, resettable (§6.1) | Keep OR and add deny rows; or fork into a newly named role |
| D2 | New screens in later releases vs a customised role | Added automatically unless the owner removed that screen (§6.3) | Freeze customised roles; owner adds new screens by hand |
| D3 | When removed access stops working | Immediately (roles resolved per request) | Within 15 min (token roles + session revoke) |
| D4 | Built-in set | Add Manufacturing User and Viewer; hide HR/Projects/Support/Employee/Quality Manager; presets as §5.2 | Also split Taxation (GST/TDS) or Banking out of Accounts into their own roles |
| D5 | Who can customise roles | Owners only | Owners and Accounts Manager |
| D6 | Firm staff per-client access | Three fixed levels bounded by consent (§8) | Leave as today (full for everyone assigned) |
| D7 | Can a customised role reach into other modules? | Yes (collapsed in the editor) | Only its own module |
| D8 | Old `/users` and `/roles` screens for companies | Platform admin only; companies use Team and Roles | Keep both |
| D9 | Order | 0 → 1 → 2 → 3 → 4 | Firms (4) before customisation (3) if firms are the next demo |

## 13. Out of scope

SSO / SAML / SCIM, IP allow-lists, field-level permissions beyond the existing PII / restricted
tiers, approval-chain design (built-in roles already plug into `Workflow` transitions by name),
per-seat billing.

## 14. Phase 0: built (2026-12-08)

Migration `0129_role_classification`. Applied to the dev database `erp` (and tested on a fresh
database from 0001, downgrade and upgrade included).

| Piece | Where | What it does |
|---|---|---|
| Permission catalogue | `app/core/permission_catalogue.py` | 121 doctypes in 11 modules, each with `submittable`, `needs_read` (the masters its form picks from) and `sensitive`. `BASELINE_READ = ("Company",)`. |
| Catalogue guard | `tests/unit/test_permission_catalogue.py` | Every doctype checked by a route (read from the dependency closures, so constants count), a `has_permission` call, a registry descriptor, a report or the seed is catalogued; none is stale; every built-in role that can change a document reads its prerequisites; every assignable role reads the company; submit/cancel/amend only on submittable doctypes. |
| Route guard | `tests/unit/test_route_gating.py` | The 73 routes with no permission check are each listed with a reason (public link, self, owner-only, platform admin, helper). A new unchecked route, or a stale entry, fails. |
| Role classification | `roles.kind / module / level / assignable` (0129, `data/seeds/roles.json`, `scripts/seed.py` keeps existing rows in step) | 11 module roles (Sales, Purchase, Inventory, Accounts, Secretarial Manager/User; Manufacturing Manager), 2 extra (CS Trainee, Compliance Reviewer), owner, practice, 10 delegated, 1 projected, 6 inactive. `tests/unit/test_role_classification.py` keeps the seed and 0129 in step. |
| Refusing roles by hand | `services/user._validate_roles` | Delegated, projected, inactive and disabled roles are refused by `/users` and Team (422 with the reason). The Users form lists only assignable roles. |
| Prerequisite reads | 0129 + `scripts/seed.py` `_PREREQUISITE_READS` | Found by the guard: Stock User/Manager could not read Customer, Supplier, Address, Contact (Delivery Note, Purchase Receipt); Manufacturing Manager could not read Item, Warehouse, Supplier, Account (BOM, Work Order, Subcontract Job); Accounts Manager could not read Customer Group, Territory, Supplier Group; 12 assignable roles could not read Company. All read-only; PII stays masked. |
| OCR gate | `api/v1/core/ocr.py` | `POST /ocr/extract` needs create on a document the scan fills (invoices, orders, quotations, delivery notes, receipts). |
| Closing removed accounts | `services/organisation.remove_member` | Revokes the sessions of an account left with no organisation. |
| Demo logins | `scripts/seed_access_demo.py` | Suresh (Stock User), Priya (Manufacturing Manager) in Mango; marks Mango a business when it has no organisation type. |

Also fixed: migration 0126 failed on a fresh database (it granted rows to roles that are only seeded
after migrating), so `alembic upgrade head` from empty, as CI runs it, stopped at 0126. It now inserts
only for roles that exist; databases that already ran it are unaffected.

Tests: 13 guard tests; full unit suite (819 + new) green except one pre-existing failure from the
uncommitted settlement work (`seed_settlement_demo.py` does not call `refuse_demo_seed`); integration
`test_module01_flow` and `test_field_sensitivity_masking`; RLS `test_rls_organisations`,
`test_rls_onboarding_smoothing`, `test_rls_tenant_admin`, `test_rls_practice` (37) and the new
`test_rls_access_management` (4). Live on the dev data: every scenario in the demo guide.

## 15. Phase 1: built (2026-12-08)

Migration `0130_builtin_role_set`. Applied to the dev database `erp`; tested on the scratch database
(upgrade, downgrade, upgrade; the rows it writes equal the seed's, flag for flag).

| Piece | Where | What it does |
|---|---|---|
| Manufacturing User | 0130, `roles.json`, `scripts/seed.py` `_MANUFACTURING_USER_PERMISSIONS` | Enters and submits Work Orders, Job Cards, Stock Entries and Quality Inspections; reads BOMs, Production Plans, Subcontract Jobs, Routings, Operations, Workstations, and the items, warehouses and accounts they pick from. No cancel, amend or set-up. |
| Viewer | 0130, `scripts/seed.py` `viewer_permissions()` | Read and report on every doctype of sales, purchase, stock, manufacturing, accounts, taxation and assets (print on documents), plus Company, Currency, Address, Contact. PII masked, no export, nothing secretarial, practice or admin. Generated from the catalogue on new databases; existing ones need a migration when a business doctype is added. |
| Pair rule | `tests/unit/test_role_classification.py` | Every module with a Manager has a User; a User role never holds an action its Manager lacks; a User cannot cancel, amend or delete a submittable document. All six pairs pass. |
| Presets | `services/organisation.BUSINESS_PROFILES` | Owner, Accountant, Data entry (unchanged, see §5.2), and new: Accounts assistant, Sales executive, Purchase executive, Store keeper, Production supervisor (Manufacturing Manager + Stock User), Production operator, Company secretary, Viewer. Practice presets unchanged (partner, staff). |
| Team API | `api/v1/organisation.py` | `GET /organisation/access-options` (module grid from the roles' classification, extra roles, presets; a practice gets presets only). Add / change take `profile` **or** `roles`; Team shows the preset matched exactly, `owner` for anyone holding System Manager, else `custom`. Change replaces only the roles Team manages (assignable, not delegated; in a practice, not the CS Associate its assignments project). Owner is stored alone. Last-owner guard kept. |
| What can they do | `GET /organisation/team/{id}/access`, `core/permissions.effective_permissions`, `services/organisation.module_level` | Per module: none, lookup (reads only the lists other work picks from), view, enter, manage, full; each doctype with its actions; doctypes with unmasked personal data. Owner or partner, or the member about themselves. |
| Team screen | `components/organisation/AccessGrid.vue`, `views/organisation/TeamView.vue` | Business: a preset dropdown, an Owner switch, one row per module (No access / User / Manager; a module switched off in Settings is shown dimmed), extra roles; the same grid in Add member and Change; "What can they do?" per member. Practice: the profile dropdown as before. |
| Demo logins | `scripts/seed_access_demo.py` | Adds Meera (owner of Mango), Ravi (Manufacturing User), Neha (Viewer). |

Tests: guard and new unit tests (`test_role_classification` 10, `test_team_access` 13); full unit suite
840 green with the same single pre-existing failure as Phase 0; new RLS `test_rls_team_grid` (5); RLS
regressions over every suite that touches Team, profiles, advisors or practice (access_management,
advisor_appointments, advisor_consent, advisor_hardening, advisor_services, migration_roles,
onboarding_smoothing, organisations, settings_scope, tenant_admin, practice: 77 passed). Live on the dev data: every Phase 1
scenario in the demo guide, including the done-when check (Suresh given Sales User + Stock Manager:
quotations, sales orders, deliveries and stock counts open; payments and purchase invoices refused).

## 16. Phase 2: built (2026-12-08)

No schema change.

| Piece | Where | What it does |
|---|---|---|
| `GET /auth/me/access` | `api/v1/auth.py`, `services/organisation.my_access` | For the open company, from the roles re-read for the request: `is_owner`, each module's level (as on Team), each doctype's actions, the owners' names (whom to ask), and the master screens (`/m/{slug}`) with their doctypes. |
| Access store | `frontend/src/stores/access.ts` | Loaded per user and company, re-checked when a minute old, so a Team change reaches the menus without signing in again. `can(doctype, action)`, `showsModule`, `canOpen(path)`. While access is unknown everything shows, as before. |
| Route map | `frontend/src/config/routeAccess.ts` | Screen → doctype and action, taken from the API each list calls; module workspaces → module. `tests/unit/test_route_access_map.py` checks every entry against the backend's own permission dependency. Unlisted screens (reports, settings) are not guarded. |
| Launcher | `views/dashboard/LauncherView.vue` | A module tile shows when the person works with the module's own documents (level view or above), not when they only look up its lists. Setup for owners and anyone who can open Users, Roles or Attachments; Reports for anyone working in a business module. |
| Menus and cards | `layouts/AppShell.vue`, `views/ModuleWorkspace.vue` | Side menus and workspace "Reports & Masters" links leave out screens the person cannot open; an empty card goes. |
| Router and no-access page | `router/index.ts`, `views/core/NoAccessView.vue` | A screen (or its `/new`) the person cannot open goes to a page that says what is missing and names the owners to ask. |
| New buttons | 24 list views (invoices, orders, quotations, deliveries, receipts, payments, journals, stock, manufacturing, assets, budgets, subscriptions, tax templates, generic masters, the home dashboard) | Shown only with create on the doctype. |

Not done in this phase (next to pick up): the in-document buttons (Submit, Cancel, Amend, Delete,
Export); reports and settings screens are not hidden; *Getting started* still shows to every member.

Tests: `test_route_access_map` (3), `test_route_gating` (the new route listed as self); RLS
`test_rls_access_ui` (2); full unit suite 843 green with the same pre-existing failure. Live on the
dev data, in Edge: launcher, menus, deep links and New buttons for Suresh, Ravi, Neha and Meera; a
CA partner's Practice and Team unchanged.

## 17. Phase 3: built (2026-12-08)

Migration **0131_company_role_customisations** (next free number: 0132).

| Piece | Where | What it does |
|---|---|---|
| `company_role_customisations` | `models/core.CompanyRoleCustomisation`, migration 0131 | One row per (company, role) the company has customised: `seen_doctypes` (the default's doctypes when the copy was made or last synced), `new_doctypes` (added by a release, not yet reviewed), `note`. `company_isolation` with FORCE; the downgrade deletes the copies' `role_permissions` rows with the table. |
| Permission check | `core/permissions.applicable_rows` | For a role customised in the active company, only that company's rows; for any other role, the global rows plus any company rows (which only widen, as before). One `NOT EXISTS` in the same query, used by `has_permission`, `effective_permissions` and `get_field_clearance`, so menus, "What can they do?" and field masking follow the copy too. |
| Rules | `services/role_customisation.check` | Unknown doctype; owner-only doctypes (User, Role, System Settings, Workflow, Naming Series); practice doctypes (they come from client assignments, Phase 4); actions the doctype lacks; any action brings read; create / write / submit / amend bring read on the form's `needs_read`; read on Company stays. Every shipped default passes unchanged (a test). |
| Save, reset, audit | `save`, `reset` | Owners only. Save replaces the company's rows with the new set and upserts the customisation (seen = the default now, new cleared); reset deletes both. Each is one `log_audit` entry, doctype *Role Permission*, with the grants before and after. |
| Release sync (§6.3) | `sync_company`, `sync_all`; run at the end of `scripts/seed.py` | A doctype the default gained since the copy was made is added to the copy with the default's actions and listed in `new_doctypes`; one the owner removed stays removed. |
| API | `GET/PUT/DELETE /organisation/roles`, `/organisation/roles/{role}` | List (Default / Customised, holders, new count); detail (summary in plain words, rows by module with actions, current, default, `needs_read`, new); save; reset. |
| Editor | `views/core/RoleListView.vue`, `views/core/RoleEditView.vue` (Setup → Roles, `/roles/:name`) | Roles grouped by module; per role, every module (its own and any it uses open), a checkbox per action the doctype has, rows that differ from the default highlighted with *use default*, the same rules as the server with the reason shown, a confirmation naming how many people hold the role, Reset to default. A non-owner keeps the plain role table. |

Differences from §6: the editor lives at Setup → Roles; customisations are found with a subquery
per check rather than cached per request; release sync runs with the seed (which every deploy runs
after migrating), not inside a migration; the table has the usual `id` and `owner` / `modified`
columns instead of `customised_by` / `customised_at`; the editor shows twelve actions (download and
the restricted-field tier are kept as they are, not shown).

`scripts/seed_access_demo.py` also returns Mango's customised roles to the default, so the demo
can be repeated.

Tests: `tests/unit/test_role_customisation_rules.py` (23); RLS `test_rls_role_customisation` (3: one
company only, reset, audit; rules and owner-only; release sync), and the Phase 0–2 and consent RLS
suites again: 100 passed (17 of them re-run after raising the test cluster's `max_locks_per_transaction`: truncating every table while another suite ran on the same cluster ran out of lock slots); integration `test_field_sensitivity_masking` and `test_module01_flow` pass. Unit suite 866 green with the same pre-existing failure
(`test_every_demo_seed_script_calls_the_guard`, from `seed_settlement_demo.py`). Live on the dev
data, in Edge: Meera turned off Quotation create / edit / submit for Sales User; Sara lost *New
Quotation* and `/quotations/new` went to the no-access page; Reset brought both back. The
prerequisite and company rules refuse in the editor with their reason.

## 18. Phase 4: built (2026-12-08)

Migration **0132_practice_roles_levels** (next free number: 0133).

| Piece | Where | What it does |
|---|---|---|
| Firm roles | 0132, `scripts/seed.py` `_PRACTICE_FIRM_PERMISSIONS`, `services/organisation.PRACTICE_PROFILES` | **Practice Manager** (`All Practice Clients` read, `Client Assignment` read/write, Practice Client read/write/report) and **Practice Article** (as Staff). Team profiles: Partner, Practice manager, Staff, Article. |
| Who sees and assigns | `services/practice/assignments.can_see_all`, `can_assign`; `clients.list_clients`, `open_targets` | Partners or the two permission-only doctypes, through the ordinary matrix. A manager sees every client but opens one only once on its team (*Add yourself to this client's team…*). Adding clients, connecting businesses and Team stay with partners. |
| Levels | `practice_client_members.access_level` (view / prepare / full; existing rows full) | Chosen per person per client; an Article's highest is Prepare (`max_level`), refused otherwise. |
| Managed books | `assignments.BOOKS_ROLES` | View → **Practice Viewer**, Prepare → **Practice Preparer**, Full → Practice Accountant. Both new roles mirror the accounting managers like Practice Accountant (`_ROLE_MIRRORS`): Viewer reads, prints, reports; Preparer drafts without submit, cancel, amend or delete. |
| Managed secretarial | `assignments.CS_ROLES` | View → CS Trainee, Prepare and Full → CS Associate, plus the entity rows as before. The role is the practice's, so the strongest level across a person's entities applies (same limitation as `engagement._resync_roles`). |
| Connected business | `engagements.member_levels`; `engagement.roles_for_member`, `member_level`; `_resync_roles` per person | `roles_for` stays the ceiling. Full = the grant; Prepare = bookkeeping becomes **Delegated CA Preparer** (bookkeeping mirror without submit, cancel, amend), return services and secretarial write kept; View = read rungs only, secretarial read-only. The union over live grants still holds, per person. |
| API | `PUT /practice/clients/{id}/team` | `members: [{user_id, access_level}]`, or the older `user_ids` (keeps each level; new people get their highest). `GET …/team` returns `access_level` and `max_level`. `GET /organisation/advisors` returns `team` with each person's level. |
| Screens | `PracticeClientView.vue`, `AdvisorsView.vue`, `AppShell.vue` | Level picker per assigned person (partners and managers may change it); the business's Advisors page shows each person's level; Team is no longer in a practice member's menu; *Open books* shows why it cannot open instead of failing silently. |

Differences from §8: Practice Staff keeps its name and meaning (assigned clients, any level), so
nothing existing changes; *Practice Manager*'s own client work follows its assignments rather than
all clients; the practice's own roles are not customisable (Phase 3 covers business roles; levels
are how a practice narrows access); at Prepare a connected business's return services stay (an
article prepares returns; the income-tax role can finalise its computation). Also fixed on the way:
the client Details tab showed its edit form under the read-only details for anyone but a partner of
a connected client (a `v-else` paired with the wrong element).

Demo: `scripts/seed_practice_levels_demo.py` (Verma & Co Demo, Lotus Garments Demo managed, Rose
Bakery Demo connected); scenarios A18–A22 in the demo guide.

Tests: `tests/unit/test_member_levels.py` (11: every grant shape × level within the grant, View
changes nothing, Prepare posts nothing, preparer roles ⊆ full roles, article cap, request forms);
`test_role_classification` (0132 roles and mirrors match the seed); RLS `test_rls_practice_levels`
(3) and the practice, advisor, access and onboarding RLS suites again: 157 of 158 pass (after `test_rls_team_grid` learned the four firm presets); integration suites for engagements, transfers, the client portal, practice secretarial, masking, analytics and attachments: 79 pass. The one failure in both, `test_the_portal_has_no_way_to_change_anything`, predates this work: the installed FastAPI keeps included routers as `_IncludedRouter`, so the test's scan of `app.routes` finds no portal routes at all. Unit suite 878
green with the same pre-existing failure. Live on the dev data, in Edge: Kavya sees both clients,
has no Team, is told to join a team before opening, and re-levels Rahul; Rahul at View has no New
buttons in Lotus's books, Anil at Prepare has New Invoice and New Journal Entry; Rosa's Advisors
page shows each person's level.

## 19. Phase 5: built (2026-12-09)

No migration. Closes the gaps Phase 2 left (§16: buttons inside documents, reports and settings
pages) and adds the access review export from §10.

| Piece | Where | What it does |
|---|---|---|
| Buttons inside documents | `InvoiceFormView`, `OrderFormView`, `FulfilmentView`, Stock Entry / Material Request / Stock Reconciliation, BOM, Work Order, Job Card, Quality Inspection, Subcontract Job, Asset, the income-tax workspace, the generic master form | Submit, Cancel and the other state changes (Stop, Resume, Finish, Activate, Move, Revalue, Dispose…) show only with the action their API checks. Follow-on buttons need create on what they make: *Receive Payment / Pay* (Payment Entry), *Create Sales Order*, *Create Delivery Note / Receipt*, *Create Invoice*, *Make Return*, *Order → PO*, *Create Service Credit*. On a master, Save needs write and Delete needs delete. |
| Reports and settings pages | `config/routeAccess.ts` (`ROUTE_DOCTYPES`, `API_PATH_FOR`, new `ROUTE_ANY_OF`), `stores/access.ts` | Statements, dunning, stock balance, reorder, asset and manufacturing reports, manufacturing and CM-planning settings, chart of accounts, bank statement import, payment reconciliation, settlement control, sourcing (RFQs) and the income-tax home each need what the API they open with checks, so menus, workspace cards and the router follow. The financial reports page and GST settings need any one of several (`ROUTE_ANY_OF`). |
| Financial reports by report | `financialReportCatalog.ts` (`api`, `needs` per report), `ReportsView.vue` | The menu lists only reports the person may run; if the requested report is not one of them, the first that is opens. A sales user sees the six sales-invoice reports, not the P&L or trial balance. |
| Access review | `services/access_review.py`, `GET /organisation/access-review`, Team → *Download access review* | CSV of everyone on the team and every active advisor: roles here, which of them this company customised, last sign-in, documents whose personal data they see unmasked, assigned clients (practice), and the level in each module in Team's words. Owners and partners only; each download is audited (doctype *Access Review*, action `EXPORT`); text a spreadsheet would run as a formula is quoted. |

Found and fixed on the way: the invoice, order, delivery, receipt, item, warehouse, service-credit
and stock document screens loaded their lookup lists with `Promise.all`, so one list the person may
not read (a sales user and the chart of accounts) stopped the document from loading and the empty
*new* form showed instead; the financial reports page had the same fault. They now load each list
independently.

Tests: `tests/unit/test_document_action_buttons.py` (every Submit / Cancel / Amend button on any
screen is shown under a permission check; the scan finds the 13 main document screens);
`test_route_access_map.py` (the new entries, `ROUTE_ANY_OF`, and every financial report's `needs`
against what its API checks); `test_route_gating.py` (the export is owner-only);
`test_access_review_cells.py`; RLS `test_rls_access_review.py` (2: a business with a customised
role and an advisor, module columns equal to *What can they do?*, owners only, audited, another
company never listed; a practice with assigned clients). Live in Edge on the Mango demo data: Arun
(Accounts User) gets *Receive Payment* but no *Cancel* on an unpaid invoice and *Submit* on a draft,
and no Budget Variance report; Sara (Sales User) gets *Create Sales Order* on a quotation but no
Cancel, no Submit on a draft invoice, and six sales-invoice reports, opening on Customer Ledger;
Neha (Viewer) gets no state buttons at all; Suresh (Stock User) is sent to the no-access page from
the financial reports but opens Stock Balance; Meera downloads the review.

Known limits: buttons are hidden, never disabled with a reason; the analytics *Business Reports*
page filters its own catalogue server-side and is not in the route map; settings pages follow the
read their GET checks (saving is still refused by the server for someone who may only read).

## 20. Phase 6: own documents only (built, 2026-12-09)

The first data scope from §10. A small business with several sales executives (or buyers) often
wants each to see only their own quotations, orders and invoices, while the owner and the sales
manager see everyone's.

**What the owner sets.** On Team, for a member who is not an owner: *Sales documents: only the ones
they raised* and *Purchase documents: only the ones they raised*. Off by default; nothing changes
for anyone until an owner switches it on.

| Area | Documents (tables) |
|---|---|
| Sales | Quotation, Sales Order, Delivery Note, Sales Invoice (`quotations`, `sales_orders`, `delivery_notes`, `sales_invoices`) |
| Purchase | Material Request, Request for Quotation, Supplier Quotation, Purchase Order, Purchase Receipt, Purchase Invoice |

"Raised" means the document's `owner`: who created it (every create path sets it; converting a
quotation into an order makes the converter the order's owner).

**How it is enforced.** In the database, like company isolation, so lists, document pages, links,
"get items from", reports and exports all follow without each query knowing:

* `member_document_scopes(company_id, user_id, area)`, `company_isolation` with FORCE.
* Each request (`get_tenant_db`) reads the person's areas and sets two transaction-local settings,
  `app.user_id` and `app.own_only` (the scoped tables), re-armed on every transaction like
  `app.company_id`.
* On each scoped table, a **restrictive** policy for SELECT, UPDATE and DELETE: the row passes if
  the table is not in `app.own_only` or its `owner` is `app.user_id`. Restrictive policies are
  ANDed with `company_isolation`, so they can only narrow. Inserts are not restricted (a document
  someone creates is theirs).
* Owners (System Manager) cannot be scoped; outside advisors are not (they are governed by their
  grant); background jobs and sign-in run without the setting and see everything as before.

**What people see.** Lists of those documents carry a line *Showing only documents you raised*;
*What can they do?* and the access review say *own documents only*; `/auth/me/access` returns the
areas. Another person's document opened by its address is *not found*, as for another company's.

**Decisions taken (recommendations, per §12's standing approval):** areas rather than per-doctype
switches (simple for an owner); enforcement in RLS rather than in each service (nothing can forget
it); no reassigning of documents between people yet (a later item when someone leaves).

**Limits:** child rows (items) are reached through their parent and not filtered separately;
GL entries, payments and stock ledgers are not scoped (a sales executive does not hold their
reports); a document created by an import or the system has no owner and is hidden from scoped
people.

**As built.** Migration **0133_own_document_scopes** (next free number: 0134):
`member_document_scopes` and 30 restrictive policies (10 tables × select, update, delete).

| Piece | Where |
|---|---|
| Area map, setting format | `app/core/document_scopes.py` (`OWN_DOCUMENT_AREAS`, `own_only_setting`) |
| Per-request settings | `core/security._apply_document_scope` (after the tenant), `core/database.set_document_scope`; `_arm_company_context` re-arms `app.user_id` and `app.own_only` on each transaction |
| Setting it | `services/document_scope.set_member_scope`; `PUT /organisation/team/{id}/document-scope` `{areas}` (business owners and partners; never an owner; audited as *Member Document Scope*) |
| Showing it | `own_documents` on `GET /organisation/team`, `…/team/{id}/access`, `GET /auth/me/access`; the access review's *Own documents only* column; Team's change dialog (*Only the documents they raised*), a badge on the member's row, a line in *What can they do?*; `OwnDocumentsNote` on the quotation, order, invoice, delivery, receipt, material request and RFQ lists |
| Demo | `seed_access_demo`: Karan (`rep@demo-erp.com`, Sales User, own sales documents only); each run limits Karan alone |

Also fixed: the invoice and order screens showed the empty *new* form when a document could not be
loaded (missing, another company's, or now someone else's); they now say *This document is not
available*.

Tests: `tests/unit/test_document_scopes.py` (4); RLS `test_rls_own_documents.py` (2). Live in Edge
on the Mango data: Karan's quotation and invoice lists show only his (with the note); another
person's invoice by its address is *not available*; Sara (unlimited) lists all three quotations;
Meera ticks *Sales documents* for Sara on Team and Sara's list narrows on her next click; the badge
and *What can they do?* line show.

## 21. See what roles allow before giving them (built, 2026-12-11)

**The problem.** The New User form (Setup → Users) listed nineteen roles as bare checkboxes in one
grid: business roles, a practice's roles and the owner role side by side, with no word on what any
of them does. The descriptions behind them were too thin to choose by (*Manage sales*), and one
was wrong (CS Trainee: *draft entries*; the role only reads). Team's grid showed levels, but what a
mix of roles adds up to was visible only after saving, under *What can they do?*.

**What it does.** As roles are ticked, a panel beside them says what this person will be able to do
in this company, worked out by the server exactly as it will enforce it (this company's own copy of
a role included):

* **Each module** with its level (Manage, Enter, View, Looks up) and what the level means, which
  ticked roles give it, and sentences built from the documents: *Creates and submits* …,
  *Drafts only, cannot submit* … (a Sales User's invoices), *Can cancel, amend or delete* …,
  *Only views* …, then the lists they add to or read. Open a module for a table of every action,
  documents apart from lists and settings, with only the columns someone in it has.
* **What they cannot open** (*No access to: …*) and whether personal details stay masked.
* **Role by role**: each ticked role's plain-words summary (the Roles editor's), marked
  *changed for this company* when customised, and *adds nothing* when the others already cover it.
* **Warnings** before saving: a role that adds nothing (*Sales User adds nothing: Sales Manager
  already allows everything it does*); System Manager with other roles; a practice's role in a
  business or a module role in a practice; a module switched off for this company.
* **System Manager** gets its own notice: everything, including people, roles, settings and
  personal details.

The form also groups the roles: *Runs the business* (owner), *By module* (Manager beside User per
module, with the rule that a Manager also cancels, amends and deletes), *Extra roles*, and *For a
CA or CS practice's own team* (folded away, since it opens nothing in a business). Each role shows
its description. The same panel sits under the grid in Team's *Add a team member* and *Change*
dialogs.

**Decisions taken (recommendations, per §12's standing approval):** the server works the preview
out (one rule, no second copy in the browser that could drift); the company record every role reads
is left out (it would put Setup at View for everyone); descriptions say who the role is for, in
words checked against each role's default grants, and are shipped like the classification (seed
and migration agree, a test checks it).

**As built.** Migration **0134_role_descriptions** (next free number: 0135) rewrites the sixteen
built-in role descriptions (the old text is kept for downgrade); `scripts/seed.py` now keeps a
built-in role's description in step with `data/seeds/roles.json`, as it does the classification.

| Piece | Where |
|---|---|
| Preview | `app/services/access_preview.preview`; `POST /organisation/access-preview` `{roles}` (owners and partners; saves nothing) → `AccessPreviewOut`: `modules` (level, `doctypes` with `document`, `from_roles`, `enabled`), `no_access`, `sees_personal_data`, `roles` (summary, `customised`, `adds_nothing`), `warnings` |
| Documents vs lists | `document` on each row of `…/team/{id}/access` too (`CATALOGUE[d].submittable`) |
| Panel | `components/organisation/RoleAccessPreview.vue` (asks 200 ms after the last tick; the latest answer wins) |
| Screens | `views/core/UserFormView.vue` (grouped roles, panel alongside, sticky on wide screens); `views/organisation/TeamView.vue` (under the grid in the add and change dialogs) |
| Words | `data/seeds/roles.json`, migration 0134 |

Tests: `tests/unit/test_role_descriptions.py` (3: the migration and the seed agree; every role a
person can be given has a reviewed description; CS Trainee is not described as drafting);
RLS `test_rls_access_preview.py` (3: levels, documents and drafts, and that saving the same roles
gives the same levels on *What can they do?*; *adds nothing*, owner and practice warnings; a
customised role previewed as this company has it and not as another's; owners and partners only, a
practice's warning). Live in Edge on the Mango data as Meera: Sales User shows Sales, Inventory,
Accounts and Setup at Enter and Taxation at View, with *Drafts only, cannot submit: Sales Invoice*;
adding Sales Manager warns that Sales User adds nothing; System Manager shows the owner notice;
Practice Staff warns it opens nothing in a business; Team's add dialog shows the panel under the
grid.
