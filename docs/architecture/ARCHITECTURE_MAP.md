# OptiReach ERP — Repository Architecture Map

> Phase 1 deliverable of the Archify architecture visualisation. Every diagram in
> [`archify/`](archify/) is drawn from this map; if a later phase corrects a fact, it is
> corrected here first. Facts are taken from the code at commit
> `d1a3e2faabfe4fa9c7ca3def7582fdac054dcd89` (`feat/secretarial-complete`), not from the docs.
> Where a doc and the code disagree, the code wins and the disagreement is listed in
> [`ARCHITECTURE_GAPS.md`](ARCHITECTURE_GAPS.md).

## 0. Terminology used in every diagram

| Term | Means | Code |
|---|---|---|
| **Tenant** | A `companies` row. Company = tenant. | `app/models/core.py` |
| **Tenant GUC** | Transaction-local Postgres setting `app.company_id`, read by every RLS policy | `app/core/database.py:92` |
| **Tenant session** | `AsyncSession` with the GUC armed (`get_tenant_db`) | `app/core/security.py:152` |
| **Service** | A module in `app/services/` — owns all business logic *and* all queries | — |
| **Engine** | The metadata engine: descriptor-driven generic CRUD (`/registry/{slug}`) | `app/registry/`, `app/services/registry.py` |
| **Delegation** | A firm (CS/CA practice) acting inside a client tenant via an `engagements` row | `app/services/secretarial/engagement.py` |
| **Acting firm** | `acting_company_id` JWT claim — set only for delegated sessions | `app/core/security.py:71` |
| **System actor** | Seeded service identity used by scheduled jobs | `app/services/system_actor.py` |

## 1. Repository structure

```
optierp-mig/
├── backend/                      FastAPI service (Python 3.12, async)
│   ├── app/
│   │   ├── main.py               app factory, middleware, exception handlers, lifespan
│   │   ├── core/                 cross-cutting: config, database, security(JWT), permissions(RBAC),
│   │   │                         rate_limit, sensitivity, scheduler, websocket, notifications,
│   │   │                         exceptions, logging, naming, workflow, portal(token auth), pdf
│   │   ├── api/v1/               thin routers, one package per module (accounts, stock, buying,
│   │   │                         selling, manufacturing, assets, compliance, tax, migration,
│   │   │                         secretarial, core) + auth.py, portal.py, registry.py, attachments.py
│   │   ├── schemas/              Pydantic request/response models (sensitivity-tagged fields)
│   │   ├── services/             ALL business logic and ALL data access (no repository layer)
│   │   ├── models/               SQLAlchemy 2.0 ORM (249 tables; 163 carry company_id)
│   │   ├── registry/             metadata-engine descriptors (DocTypeDescriptor/FieldSpec)
│   │   └── jobs/                 APScheduler job functions
│   ├── migrations/versions/      117 hand-written Alembic revisions (0001 → 0116)
│   ├── scripts/                  seed / demo / statutory loaders (run as erp_owner at boot)
│   ├── print_formats/            Jinja print templates → WeasyPrint PDF
│   └── tests/                    unit (static guards), integration (no RLS), rls (real RLS)
├── frontend/                     Vue 3 + Pinia + Vue Router + axios SPA (Vite, Tailwind)
├── e2e/                          Playwright capture/diagnostic scripts
├── infra/init-db.sql             creates roles erp_owner / erp_app, databases erp / erp_test
└── docker-compose.yml            postgres16, redis7, mailhog, minio, backend, frontend(nginx)
```

**Layering actually enforced:** `api → services → models`, with `schemas` at the API edge and
`core` used by all. There is **no `repositories/` package and no base repository**. Services
build SQLAlchemy `select()` statements directly on the injected `AsyncSession`. The only
generic data-access component is the metadata engine (`services/registry.py`), which plays
the role of a generic repository for ~36 descriptor-served masters.

## 2. Runtime components

| Component | Present? | Where | Notes |
|---|---|---|---|
| Vue 3 SPA | ✅ | `frontend/src` | axios client injects Bearer, single-flight refresh on 401 (`api/client.ts`) |
| Mobile app | ❌ | — | none |
| FastAPI app | ✅ | `app/main.py` | single process; APScheduler runs **inside** it |
| PostgreSQL 16 | ✅ | compose `postgres` | UUID PKs, `ltree`, RLS, GL/SLE triggers |
| Redis 7 | ✅ | compose `redis` | **only** rate-limit counters + an unused pub/sub manager |
| MinIO / S3 | ✅ | `services/storage.py` | attachments; presigned GET only |
| SMTP (Mailhog dev) | ✅ | `core/notifications.py` | awaited inline, failures logged to `email_logs` |
| OpenAI-compatible vision | ✅ optional | `services/ocr.py` | `httpx`, timeout, no retry, nothing persisted |
| Message broker / queue | ❌ | — | none (no Celery/RQ/Kafka/SQS) |
| Background workers | ⚠️ in-process | `core/scheduler.py`, `services/migration/background.py` | APScheduler cron + `asyncio.create_task` |
| GSP / IRP / NIC (GST) | ⚠️ stub | `services/gsp.py` | `NullProvider` only — JSON generation, no live push |
| MCA (company law) | ⚠️ seam | `services/secretarial/mca.py` | spreadsheet/manual snapshots; no API |
| PAN/KYC, banking API, payment gateway | ❌ | — | not implemented |
| AI gateway | ⚠️ interface | `services/ai_gateway.py` | not wired; OCR is a registered exception |

## 3. Request path (authenticated)

1. **CORSMiddleware** → **`request_context`** HTTP middleware (`main.py:75`): trace id, client IP
   into `request_ip_var`.
2. Router (`api/v1/...`) declares two dependencies:
   - `require_permission(doctype, action)` (`core/permissions.py:110`) → depends on
     `get_current_user` (decode Bearer JWT, **no DB hit**) and `get_tenant_db`.
   - `get_tenant_db` (`core/security.py:152`) → depends on `get_db` (new `AsyncSession` from the
     pool) → publishes `current_user_var`, `acting_company_var`, `request.state.*` →
     `set_company_context` (`SELECT set_config('app.company_id', :cid, true)`) and arms an
     `after_begin` listener so every later transaction in the session re-applies the GUC.
   - FastAPI caches the dependency per request, so the permission check and the handler
     share **one** session.
3. `has_permission` queries `role_permissions` for the JWT's roles (System Manager short-circuits).
4. Handler calls one service function. The service filters `company_id == user.company_id`
   explicitly (defense in depth) **and** RLS filters again.
5. Service mutates ORM objects, `flush()`es, calls `log_audit()` (adds an `audit_logs` row to the
   same session), then **`await db.commit()`** itself. Transactions are **service-scoped,
   explicitly committed**; `get_db` never commits. An exception before commit leaves the
   transaction open and `async with async_session_factory()` closes it → implicit ROLLBACK.
6. After the response, middleware `_record_delegated_read` (`main.py:84`) writes a coarse READ
   audit row in a **separate** session when a delegated firm GETs a financial surface.
7. Exception handlers (`main.py:126–167`): `AppError` → `{detail, code, field}`;
   `ApprovalRequired` → **202**; `RequestValidationError` → 422. No handler for SQLAlchemy
   errors → a DB constraint/trigger violation becomes a bare 500.

## 4. Authentication

- Passwords: bcrypt (`core/security.py:46`). `user.authenticate` (`services/user.py:64`).
- Access token: HS256, 15 min, body; claims `sub, email, company_id, roles[], acting_company_id, type`.
- Refresh token: 7 days, httpOnly cookie on `/api/v1/auth`, carries `jti` stored in
  `refresh_tokens` (no RLS — global table). **Rotation with reuse detection**: a revoked jti
  presented again revokes every token for the user (`services/auth_sessions.py:38`).
- `/auth/login` and `/auth/refresh` rate-limited per IP in Redis (fail-open).
- `/auth/switch-company` checks the user has roles in the target, sets the GUC to the target,
  resolves `acting_firm_for` (delegation), rotates the refresh token, mints a new access token.
- `/auth/refresh` always re-issues for `default_company_id` (drops a switched company / acting firm).
- Second auth path: **director portal capability tokens** (`core/portal.py`) — SHA-256 hashed,
  looked up unscoped, then GUC set from the token's company; rate-limited per token + IP.

## 5. Authorization (RBAC)

- Tables: `roles`, `user_roles(user_id, role, company_id NULL = global)`,
  `role_permissions(role, doctype, company_id NULL = all, can_read…can_export, if_owner,
  can_read_pii, can_read_restricted)`, `user_permissions`.
- Roles are **snapshotted into the JWT** at login/switch; `has_permission` re-reads
  `role_permissions` per request but trusts the role list in the token. No permission cache
  and no version counter: a role change takes effect at the next token (≤15 min).
- Field level: `get_field_clearance` → `serialize_document(..., clearance)` nulls Tier-2/3
  fields; Tier-3 reads write `log_read` audit rows. `redact_for_audit` strips Tier-2/3 values
  from audit snapshots.
- Delegation: an `engagement` projects company-scoped `user_roles` into the client tenant
  (`roles_for`/`_resync_roles`); `user_entity_access` narrows a delegated user to specific
  secretarial entities (`services/secretarial/common.py` — via `current_user_var`).
- Maker–checker: `approvals.guard` raises `ApprovalRequired` (HTTP 202) for opted-in actions;
  checker ≠ maker; approval is spent once.

## 6. Multi-tenant isolation

- Roles: `erp_owner` owns the schema and runs Alembic + seeds; `erp_app` (non-owner) serves the API.
- 157 `CompanyScopedMixin` tables: `ENABLE` + `FORCE ROW LEVEL SECURITY` +
  `company_isolation USING (company_id = NULLIF(current_setting('app.company_id', true),'')::uuid)`.
  Guarded by `tests/unit/test_rls_coverage.py`.
- Special policies: `engagement_parties` (client OR firm), `content_pack_visibility` /
  `rule_visibility` (system rows NULL company), `portal_token_lookup`, `engagement_invitation_lookup`,
  `entity_transfer_offer_lookup` (unscoped lookup by hash), `entity_transfer_in/out`.
- **Not under RLS:** child/line tables (`*_items`, `*_taxes`, `journal_entry_accounts`, …: "scoped
  through their parent"), global tables (`companies`, `users`, `roles`, `refresh_tokens`), and six
  tables that *do* carry `company_id` but are not `CompanyScopedMixin`: `audit_logs`,
  `system_settings`, `user_roles`, `role_permissions`, `user_permissions`, `workflow_action_logs`.
- Explicit `company_id` filters in services on top of RLS (defense in depth).
- Background work arms the GUC itself, per tenant (`set_company_context`).

## 7. Data model highlights

- `DocumentMixin` on every table: `id uuid`, `creation`, `modified`, `docstatus 0/1/2`, `owner`, `modified_by`.
- Accounting: `accounts` (ltree tree) ← `gl_entries` (append-only trigger; deferred balance
  constraint trigger per voucher) → `fiscal_years`, `cost_centers`. Vouchers: `sales_invoices`
  (+`_items`, `_taxes`), `purchase_invoices`, `payment_entries`(+`_references`),
  `journal_entries`(+`_accounts`), `period_closing_vouchers`.
- Stock: `items`, `warehouses`, `stock_ledger_entries` (append-only trigger), `bins` (unique item×warehouse).
- Security: `users`, `user_roles`, `roles`, `role_permissions`, `refresh_tokens`, `audit_logs`,
  `engagements`, `engagement_invitations`, `user_entity_access`, `secretarial_approvals`, `attachments`.

## 8. Asynchronous work

| Job | Trigger | Tenant context | Idempotency |
|---|---|---|---|
| `subscription.process_subscriptions` | cron 02:00 | per company ✅ | cursor advance in same txn |
| `assets.process_depreciation` | cron 03:00 | per company ✅ | row flagged in same txn |
| `tax_reminders.process_tax_reminders` | cron 07:00 | **none ❌** | unique reminder log |
| `secretarial_reminders.run_nightly` | cron 08:00 | per tenant ✅ | unique (item, offset) |
| `migration_reaper.run_reaper` | every 10 min (+ at startup) | **none ❌** | status filter |
| Migration import run | `POST /migration/imports/{id}/run` → `asyncio.create_task` | per run ✅ (crash backstop `_mark_failed`: none ❌) | dedupe on imported-doc index; heartbeat |

No event bus, outbox, domain events, retries, or dead-letter queue. `ws_manager.publish` exists
but has no caller and the frontend opens no WebSocket.

## 9. Corrections found in later phases (propagated to the diagrams)

| Found in | Correction to this map | Diagrams affected |
|---|---|---|
| Phase 5 | `if_owner` never takes effect (no caller passes `doc_owner`); `user_permissions` is read by nothing | 05, 07b |
| Phase 5 | `/auth/login` does not check the user holds roles in the requested `company_id` | 04, gaps S2 |
| Phase 8 | Commit count measured: 337 `db.commit()` call sites across services, routers and jobs | 08, 09 |
| Phase 12 | `tax_reminders`, `reap_stale_runs` and `_mark_failed` open sessions without the tenant GUC | 12, 15c, gaps S3 |
| Phase 15 | Payment allocation and voucher submit read without row locks | 10, 15a, gaps S4 |
| Phase 16 | `users` / `user_roles` have no RLS and user services apply no tenant filter | 06, 07b, gaps S1 |
| Phase 16 | nginx proxy hides the client IP from rate limiting and audit unless uvicorn trusts forwarded headers | gaps S6 |

## 10. Tests

- `tests/unit` — pure logic + static guards (`test_rls_coverage`, `test_sensitivity_coverage`,
  `test_ai_call_sites`, `test_descriptor_drift`).
- `tests/integration` — HTTP via `httpx.ASGITransport`; schema built by `create_all` **as owner,
  so no RLS policy exists**.
- `tests/rls` — `alembic upgrade head` as owner, app connects as non-owner; covers secretarial,
  delegation, client portal, ownership transfer. Skipped unless `RLS_OWNER_URL`/`RLS_APP_URL` set.
