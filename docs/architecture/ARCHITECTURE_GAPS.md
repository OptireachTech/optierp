# Architecture Gaps & Discrepancies

> Phase 16 of the Archify architecture visualisation. Compares the documentation with the
> repository at `d1a3e2f` (`feat/secretarial-complete`). The diagrams in [`archify/`](archify/)
> show the architecture **as built** — nothing below has been "fixed" in them.
>
> **Evidence levels.** *Confirmed* = traced end-to-end in source, with file:line.
> *Plausible* = the code path is clear but depends on runtime conditions (concurrency,
> deployment) that were not executed. **No finding here was reproduced against a running
> system**; each one names the test that would settle it.

## 1. Security boundaries (ranked)

### S1 — CRITICAL · User management is not tenant-scoped · *Confirmed*

| Link in the chain | Evidence |
|---|---|
| `users` and `user_roles` carry no RLS policy | no `CREATE POLICY … ON users/user_roles` in any migration; `user_roles` is one of six `company_id` tables outside `CompanyScopedMixin` |
| `list_users` selects every user in the database | `backend/app/services/user.py:86-95` (`select(User)`, no company filter) |
| `get_user` / `update_user` fetch any user by id | `backend/app/services/user.py:77-83`, `:98-125` |
| `create_user` trusts `payload.default_company_id`; omitting it writes **global** role rows | `backend/app/services/user.py:29-48`; `UserCreate.default_company_id` optional (`schemas/core.py:107`) |
| Every company creator is System Manager of that company, which short-circuits `has_permission` | `backend/app/services/company.py:117`, `backend/app/core/permissions.py:62-63` |

**Consequence.** Any tenant admin can (a) list every user of every tenant (emails are Tier-2 PII),
(b) `PATCH /users/{id}` a user in another tenant — including `password` — i.e. account takeover,
(c) create a user with `default_company_id` = another tenant, or omitted, with role `System
Manager`, which is a superuser inside that tenant or in *every* tenant (see S2).
**Settle it with** a `tests/rls` case: two tenants, tenant-A admin calls `GET /users` and
`PATCH /users/{tenant-B-user}`.

### S2 — HIGH · `/auth/login` mints a token for any `company_id` · *Confirmed*

`login` uses `payload.company_id or user.default_company_id` and never checks the user holds a
role there (`backend/app/api/v1/auth.py:65`), unlike `/auth/switch-company` (`:139-141`).
- A user with any **global** role row (seeded admin, system actor, or anyone created per S1(c))
  gets those roles inside any tenant they name.
- An ordinary user gets a role-less token for the foreign tenant. `require_permission` then
  denies almost everything, but two endpoints authenticate with `get_current_user` only and run
  in that tenant's RLS context: `POST /ocr/extract` (matches against the tenant's item master,
  `api/v1/core/ocr.py:38-50`) and `GET /system-settings/module-flags`.

### S3 — HIGH · Background work that never sets the tenant GUC · *Confirmed by reading; outcome Plausible*

Under `FORCE ROW LEVEL SECURITY` as `erp_app`, an unset GUC matches zero rows and rejects
inserts — the exact failure `backend/app/jobs/assets.py:1-25` records as already fixed for
depreciation and subscriptions. Three paths still have it:

| Path | Evidence | Effect |
|---|---|---|
| `tax_reminders.process_tax_reminders` | `jobs/tax_reminders.py:12-17` → `services/taxation/calendar.py:181-210` | advance-tax reminders silently never sent |
| `reap_stale_runs` (every 10 min + startup) | `services/migration/background.py:114-146` | stuck imports never retired |
| `_mark_failed` (crash backstop) | `services/migration/background.py:88-102` | a crashed import stays "Importing" forever |

Integration tests cannot see this (their schema has no RLS policies — `tests/rls/conftest.py:1-26`).
**Settle it with** the RLS harness: run each job against a migrated DB as `erp_app`.

### S4 — MEDIUM · No row locks on voucher submission · *Plausible*

`submit_sales_invoice` (`services/sales_invoice.py:495-563`) and `submit_payment_entry`
(`services/payment_entry.py:347-385`) read the document and invoice outstanding without
`SELECT … FOR UPDATE`. Two concurrent submits can both pass `require_draft` and post GL twice
(each set is balanced, so the deferred balance trigger does not object); two concurrent payments
can both pass `allocated ≤ outstanding`. Locks exist only in stock bins, trees and secretarial
services. **Settle it with** a concurrent double-submit test.

### S5 — MEDIUM · Tables outside RLS rely on the application filter alone · *Confirmed*

- Child/line tables (`*_items`, `*_taxes`, `journal_entry_accounts`, `payment_entry_references`…)
  are "scoped through their parent" (`migrations/versions/0002_accounts.py:491`).
- Six tables that do carry `company_id` have no policy: `audit_logs`, `system_settings`,
  `user_roles`, `role_permissions`, `user_permissions`, `workflow_action_logs`.
  `tests/unit/test_rls_coverage.py:46-51` only checks `CompanyScopedMixin` tables, so it passes.

### S6 — MEDIUM · Client IP behind nginx · *Plausible (deployment-dependent)*

`frontend/nginx.conf:7-11` proxies `/api/` to the backend, and uvicorn is started without
`--proxy-headers`/`--forwarded-allow-ips` (`docker-compose.yml` backend command). `request.client.host`
is then the proxy's address, so per-IP login/refresh/portal/invitation rate limits share one
bucket for all users, and `audit_logs.ip_address` records the proxy.

### S7 — LOW · RBAC mechanisms that never take effect · *Confirmed*

- `if_owner` rows never grant: no caller passes `doc_owner` to `has_permission`.
- `user_permissions` is defined but read by no service.
- Roles are frozen into the 15-minute access token; no permission version or cache invalidation.
- `/auth/refresh` re-issues for `default_company_id`, ending a delegated/switched session (`api/v1/auth.py:88`).

## 2. Documentation vs implementation

| Claim (where) | Reality |
|---|---|
| **MongoDB** architecture (request premise) | No MongoDB reference exists in code or docs. PostgreSQL 16 since `0001_core_setup`. Nothing to migrate. |
| "FOS" (request premise) | The term comes from `docs/plans/integration_architecture.plan.md` ("Financial Operating System") — a plan, not built. |
| Layering includes **repositories** (request premise) | No repository layer; services query the session directly. See diagram 08. |
| `PROJECT.md` §2: branch `feat/ocr`, head `0102_data_migration_rename` | Branch `feat/secretarial-complete`, head `0116_csr2_applicability_from_figures` (117 revisions). |
| `PROJECT.md` §2: secretarial "Phase 6 (tasks, maker–checker, DOCX, client portal) not started" | Implemented: `0110_practice_tasks_approvals`, `0113_client_portal`, `services/secretarial/approvals.py`, `render_docx.py`. |
| `core/notifications.py:4`: `send_email` is "fire-and-forget via FastAPI BackgroundTasks" | `BackgroundTasks` is used nowhere; every send is awaited inline. |
| `core/config.py:46`, `core/websocket.py`: Redis "websocket pub/sub" for realtime | `ws_manager.publish` has no callers, no WebSocket route exists, the SPA opens no socket. |
| `integration_architecture.plan.md`: cites `services/itr_efile.py` provider | File does not exist; ITR e-file is `efile_sandbox` in `services/taxation/filings.py:298`, producing a fake `SANDBOX-ACK`. |
| `app/main.py:61-62` API description: "CRM, manufacturing, projects, assets, quality and support" | CRM, Projects, Support not implemented (README status agrees). |
| `CompanyScopedMixin` docstring: every tenant-owned table gets RLS | True for the mixin; false for the six `company_id` tables in S5. |
| `migrations/env.py:12-25` imports 11 model packages for autogenerate | secretarial, migration, cm_planning, tax_* and attachments are not imported — autogenerate would propose dropping them. Migrations are hand-written, so this is latent. |

### Implemented but documented only in code

- `after_begin` listener that re-arms the tenant GUC after every COMMIT (`core/database.py:73-89`).
- `get_isolated_db` and why `Depends(get_db)` silently returns the tenant-scoped session (`core/database.py:54-70`).
- Post-response delegated-read audit middleware and its `request.state` vs contextvar constraint (`main.py:84-124`).
- `ApprovalRequired` → HTTP **202** contract (`main.py:130-152`).
- The `tests/rls` harness and why integration tests cannot detect RLS bugs.

## 3. Patterns, duplication and boundaries

- **Tenant filter is hand-written** in every service's `get_<doc>`/`list_<doc>`; correctness rests on
  RLS as the backstop. The metadata engine is the only shared implementation.
- **Transaction boundaries live inside services** (337 `db.commit()` call sites). Services cannot be
  composed into one atomic unit; cases that commit before raising (approval guard → 202, Tier-3
  read logging) are deliberate but easy to copy wrongly.
- **Database errors are unmapped** outside the engine: an `IntegrityError` (including the GL
  balance trigger) becomes a bare 500 with no envelope and no `X-Trace-Id`; 4xx `AppError`s are
  not logged.
- **Scheduler runs in every API process.** Safe today only because each job is idempotent;
  scaling the API scales job executions.
- **No retry anywhere** (SMTP, OCR, jobs); failures are logged or recorded (`email_logs`).
- **Contextvar-based enforcement** (`current_user_var` for entity scope, `acting_company_var` for
  audit) is invisible at call sites; background tasks inherit or lack it depending on how they start.

## 4. Planned vs built (do not read the diagrams as roadmap)

| Planned in docs | Status |
|---|---|
| Transactional outbox + domain events (integration plan P0) | not built |
| Durable worker separate from API (P2) | not built |
| Connector SDK, webhooks in/out, sync cursors | not built |
| Live GSP/IRP push | `NullProvider` only |
| AI gateway on every outbound AI call | interface only; OCR is a registered exception |
| SaaS layer: onboarding, billing, API keys, feature-flag middleware | not built (module flags exist as settings) |
