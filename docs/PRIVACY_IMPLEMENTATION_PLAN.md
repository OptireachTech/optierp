# Privacy Implementation Plan

> Execution plan for [DATA_PRIVACY_ARCHITECTURE.md](DATA_PRIVACY_ARCHITECTURE.md). Turns the
> approved architecture into shipped controls and a standing engineering practice — every future
> module, API, integration, document workflow, AI capability and database change is expected to
> pass through the same gates.

**Scope boundary.** This plan builds and enforces the *engineering* controls that support a
DPDP-compliant posture — isolation, classification, access control, audit, retention, AI
governance. It is not itself legal compliance. Consent/notice content, the Data Protection
Officer decision, breach-notification runbooks and grievance-process ownership are legal/
organisational decisions, marked **\*** throughout rather than assumed.

## 1. The missing foundation: CI

> **Status: shipped 2026-09-15.** `.github/workflows/ci.yml` now runs on every PR/push into
> `main`/`develop`: provisions Postgres + Redis, applies the Alembic migration chain (catches a
> broken migration before merge), runs `ruff check .`, then the full `pytest` suite — unit *and*
> integration, not just the DB-free unit tests, since ~50 integration test files self-skip without
> a real Postgres and would otherwise let CI report green while quietly skipping most of the suite.

Every guard test below only enforces anything if something runs it on every pull request and
blocks the merge on failure. That something didn't exist: there was no `.github/workflows/`
directory and no pre-commit config anywhere in the repo. `ruff` and `pytest` both ran — only when
a developer remembered to run them locally. Everything else in this plan assumes CI now exists.

## 2. Execution workstreams

The architecture's seven phases, expanded into a definition of done and an automated guard, plus
one new phase this exercise surfaced. Effort is sized relatively (S/M/L) — calendar mapping
depends on team capacity, which this plan doesn't guess at.

| Phase | Deliverable | Definition of done | Automated guard | Effort |
|---|---|---|---|---|
| Foundation ✅ | CI pipeline | every PR runs lint + full test suite; merge blocked on red | `.github/workflows/ci.yml` | S |
| 0 ✅ | Isolation & session integrity | all 22 gap tables carry a policy + `FORCE RLS` (148 tables total now forced); refresh tokens revocable; `/auth/login`+`/auth/refresh` rate-limited | `test_rls_coverage.py` | M |
| 1 ✅ | Classification & field-level RBAC | every field touching known-sensitive data carries a tier; `can_read_pii`/`can_read_restricted` enforced; audit snapshot redacted | `test_sensitivity_coverage.py`, `test_audit_redaction.py` | M |
| 2 ✅ | Document storage | `Attachment` model generalized off `SecretarialFile`; bytes in object storage; view/download/export are separate, rate-limited permissions | manual review — no automated guard for storage-migration correctness | L |
| 3 🟡 | OCR/AI pipeline on stored documents | **Deferred, interface only** — `ai_gateway.py`'s Tier-3 hard-block + vendor gate ship now; the actual `upload → store → extract → review → evidence-linked` flow waits on a separate, externally-owned OCR module | `test_ai_call_sites.py` | M |
| 4 🟡 | Service identity, credentials, AI gateway | **Service identity done**: background jobs use a scoped, seeded system-actor account, not a borrowed human. **Vendor keys in a secret manager: not started** — a deployment-target decision (which secret manager) this plan doesn't guess at. `ai_gateway.py` module itself seeded in Phase 3 | `test_ai_call_sites.py` | L |
| 5 ✅ | CA/CS delegation, generalized | `Engagement` (scope: secretarial/accounting/both) replaces the secretarial-only model with no loss of ladder guarantees, plus one deliberate new capability: a write-capable rung for real CA bookkeeping | new `tests/integration/test_engagements.py` — no prior automated suite existed to extend | M |
| 6 | Envelope encryption, Tier 2/3 | per-tenant KMS-wrapped keys live; blind-index search works for exact-match fields; crypto-shred verified end-to-end | integration test — key rotation + shred against a real KMS sandbox | L |
| **7 — new** | Data principal rights | a verified requester can retrieve, correct, or request erasure of their own data footprint (§4) | manual review — identity-verification policy is a prerequisite, not a test | L |

### Foundation + Phase 0 — completion report (2026-09-15)

**Changed:**

- `.github/workflows/ci.yml` — new. Postgres + Redis services, migration apply, `ruff check`, full `pytest`.
- `backend/migrations/versions/0103_rls_coverage.py` — new. `company_isolation` policy on the 22
  gap tables (re-scanned down from an original estimate of 59, then a first-pass migration of 47 —
  see the correction note below and `docs/DATA_PRIVACY_ARCHITECTURE.md` §2); `FORCE ROW LEVEL
  SECURITY` on all 148.
- `backend/migrations/versions/0104_refresh_tokens.py` — new. `refresh_tokens` table.
- `backend/app/models/core.py` — new `RefreshToken` model.
- `backend/app/services/auth_sessions.py` — new. Issue/rotate/revoke refresh tokens; reuse detection.
- `backend/app/core/security.py` — `create_refresh_token` now embeds and returns a `jti`.
- `backend/app/core/rate_limit.py` — new. Redis-backed fixed-window limiter, fails open.
- `backend/app/core/config.py` — `auth_rate_limit_enabled/attempts/window_seconds`.
- `backend/app/core/exceptions.py` — new `RateLimitedError` (429, `ERR_RATE_LIMITED`).
- `backend/app/api/v1/auth.py` — `login`/`refresh`/`logout`/`switch-company` wired to the above;
  rate limiting on `login`+`refresh`; `switch-company` now rotates the refresh token instead of
  minting a second concurrently-valid one.
- `backend/tests/unit/test_rls_coverage.py` — new guard test (introspection-only, no DB).
- `backend/tests/integration/test_refresh_token_reuse.py`, `test_login_rate_limit.py` — new.
- `backend/tests/conftest.py` — `AUTH_RATE_LIMIT_ENABLED=false` test default (avoids the shared
  `ctx` fixture's logins tripping the limiter once Redis is live in CI).

**Tests run:** full unit suite (`pytest tests/unit`, no DB required) — 455 passed, including the 3
new RLS-coverage assertions. `ruff check` — clean. The 4 new integration tests self-skip in this
environment (no local Postgres/Redis) and need the CI run above, or a local
`docker compose up -d postgres redis`, to actually execute — see the architecture doc's residual-gap
note in §2 for what they do and don't prove.

**Correction, found by the first real CI run:** the PR opened for this work failed migration
`0103` with `DuplicateObjectError: policy "company_isolation" for table "cm_cost_rates" already
exists`. Root cause: the coverage scan (and the guard test built on it) only recognised two of the
three ways this codebase grants RLS — a literal `op.execute` and the `for table in (...):` loop —
and missed a third: several migrations (the tax module and contribution-margin planning,
specifically) define their own `_rls(table)` or `_enable_rls(table)` helper function and call it
per table instead of inlining `op.execute`. 25 of the original 47 "gap" tables already had a
policy through one of those helpers; the migration tried to create a second `company_isolation`
policy on each and Postgres correctly refused. Fix: `test_rls_coverage.py` now detects any
file-local single-argument function whose body issues an ENABLE/FORCE statement, and treats a
literal-argument call to it the same as a direct statement. Re-scanning with that fixed found the
real gap: 22 tables, not 47. `0103_rls_coverage.py` was rewritten with the corrected lists — see
its own docstring for the full account. This is exactly the failure mode CI exists to catch before
merge, not after a manual review; it did.

**Second correction, same CI run:** the fix above hit a *different* failure on the next run —
`UndefinedTableError: relation "tax_adjustment_provisions" does not exist`. Four tables had been
RLS'd via `_rls()` in migration `0084_tax_adjustment_engine.py` and later dropped outright by
`0092_drop_legacy_itr.py` (a clean-break tax-module rewrite); the scan accumulates every mention
across all of migration history with no notion of "then it was deleted", so it kept treating them
as covered and the migration tried to `FORCE ROW LEVEL SECURITY` on tables Postgres no longer had.
Fix: `_scan_migrations()` now intersects its result against `Base.metadata.tables` — the ORM's
live table set — before returning, so a dropped table can never reappear as "already covered".
The real already-covered count dropped from 133 to 129; the 22-table gap itself was unaffected.

**Known limitation carried forward, not fixed here:** the integration test fixture builds its schema
via `Base.metadata.create_all`, which doesn't run Alembic's `CREATE POLICY` SQL — so RLS enforcement
itself still has no live-database test proving a second tenant is actually blocked. `test_rls_coverage.py`
proves configuration, not runtime enforcement. Flagged, not scheduled to a phase yet.

### Phase 1 — completion report (2026-09-17)

**Changed:**

- `backend/app/core/sensitivity.py` — new. The three-tier `Sensitivity` type, `classify_field_name()`
  (the name-pattern fallback both the Pydantic-schema guard and audit redaction use), and
  `pii_field()` / `restricted_field()` / `standard_field()` — `Field()` wrappers that tag a Pydantic
  field's tier via `json_schema_extra`.
- `backend/app/registry/base.py` — `FieldSpec.sensitivity: Sensitivity`, **no default**: every one of
  the 262 existing `FieldSpec(...)` call sites in `descriptors.py` had to declare a tier to keep
  importing. 12 came back `"pii"` (email/phone/address-line/pincode/bank-name/account-number/
  iban/swift fields on Address, Bank, Bank Account, Contact, Customer, Supplier); the rest are
  `"standard"` — no registry-served master currently carries a `"restricted"` field.
- `backend/migrations/versions/0106_field_sensitivity_rbac.py` — new. `can_read_pii`,
  `can_read_restricted` booleans on `role_permissions`, both default false.
- `backend/app/models/core.py` — `RolePermission.can_read_pii` / `can_read_restricted`.
- `backend/app/schemas/core.py` — same two flags added to `RolePermissionUpsert` (inherited by
  `RolePermissionResponse`) — without this, nothing could actually grant the new flags through the
  existing role-permission management endpoint.
- `backend/app/core/permissions.py` — new `get_field_clearance()`: `(can_read_pii, can_read_restricted)`
  for a user × doctype, OR'd across matching role rows, superuser always `(True, True)` — the same
  shape as the existing `has_permission()`.
- `backend/app/services/audit.py` — `serialize_document()` gained optional `sensitivity_map` +
  `clearance` params (masks Tier-2/3 columns to `None` when given; unmasked when omitted, so every
  existing caller keeps its current behaviour); new `redact_for_audit()` (Tier-2/3 values →
  `"[REDACTED]"`, registry `FieldSpec` as the source of truth, `classify_field_name` as the fallback
  for the ~140 doctypes outside the registry); `log_audit()` now calls `redact_for_audit()`
  internally on `data_before`/`data_after`, so none of its ~140 existing call sites needed to
  change; new `log_read()` for the Tier-3 mandatory-read-audit row.
- `backend/app/services/registry.py`, `backend/app/api/v1/registry.py` — `list_documents()` /
  `get_document()` (and the create/update response path) now compute the caller's clearance and
  mask the response through `serialize_document()`; a GET that would expose a restricted field logs
  a `READ` audit row and commits it explicitly (a GET request has no other commit point in this
  code path).
- Eight `app/schemas/*.py` files (`accounts/masters.py`, `accounts/payments.py`, `accounts/reports.py`,
  `auth.py`, `compliance.py`, `core.py`, `printing.py`, `secretarial.py`, `secretarial_governance.py`,
  `taxation.py`) — every bespoke Pydantic field matching the known-sensitive vocabulary
  (email/phone/pan/bank/iban/din/dob/kyc/address/...) tagged explicitly, ~90 real Tier-2/3 fields
  and ~10 heuristic false positives (`send_email: bool`, `can_email: bool`, a `bank: BankDetails`
  container, dropdown-option lists, address *labels* like `address_title`) deliberately tagged
  `"standard"` rather than left silently untagged.
- `backend/tests/unit/test_sensitivity_coverage.py`, `backend/tests/unit/test_audit_redaction.py` —
  new guard tests (introspection-only, no DB).
- `backend/tests/integration/test_field_sensitivity_masking.py` — new. Two non-superuser roles
  (`can_read_pii` false/true) against a real Contact record over the actual HTTP API.

**Tests run:** full suite against a real Postgres + Redis (`docker compose up -d postgres redis`,
then `pip install -e ".[dev]"` fresh, matching CI's own install step) — **731 passed, 3 skipped, 0
failed**, unit and integration together; `ruff check .` clean under the pinned 0.15.22; `alembic
upgrade head` applied cleanly end to end. The unit-only subset alone is 478 passed (455 pre-existing
+ 23 new).

**Correction, found while running the above:** the first pass at this verification (unit tests only,
no DB) reported all green — but that was a false negative, not proof of coverage. Running the full
suite against a real Postgres surfaced two failures in the *existing* `test_rls_coverage.py`
(unrelated to this phase's own changes): `quality_inspections` — a `CompanyScopedMixin` table added
by migration `0075_quality_inspection` — had **no RLS policy at all**, a live cross-tenant gap that
had gone undetected since that migration shipped. Root cause: `app/models/__init__.py` (the module
`migrations/env.py` and the guard tests rely on to fully populate `Base.metadata`/
`Base.registry.mappers`) never imported `app.models.quality`, so `test_rls_coverage.py`'s
`_scoped_tables()` never saw the table — meaning the guard test only catches a coverage gap when the
*entire* model graph has actually been imported into the process, which unit-only runs don't
guarantee (a self-skipping integration fixture bails out of its `pytest.skip()` before reaching the
`from app.main import app` line that would otherwise pull everything in). Fixed in two places:
`app/models/__init__.py` now imports `quality` (closes the blind spot for every future run, not just
this table), and `backend/migrations/versions/0105_quality_inspection_rls.py` (new) grants
`quality_inspections` the same `company_isolation` policy + `FORCE ROW LEVEL SECURITY` every other
scoped table carries. Re-ran the full suite after the fix: clean, 731 passed / 3 skipped / 0 failed.
**Practical takeaway:** a green unit-only run of `test_rls_coverage.py` is not sufficient evidence of
RLS coverage — only a run where the full app has actually been imported (i.e. an integration run, or
CI) is. Worth keeping in mind for any future guard test built the same way.

**Deliberately out of scope for this phase, carried forward:**

- **Tier-3 enforcement has no live example yet.** No registry-served master currently declares a
  `"restricted"` field (DIN/DOB/KYC live on the hand-written secretarial routes, not the generic
  engine — see below), so `get_field_clearance`'s restricted half and `log_read()` are exercised by
  the unit tests but not by any real request today. The mechanism is in place for the next
  registry-served doctype — or a future secretarial migration — that needs it.
- **The secretarial module's DIN/DOB/KYC fields are tagged but not yet masked.** `PersonBase` and
  friends (`backend/app/schemas/secretarial.py`) now carry explicit `restricted_field()`/`pii_field()`
  tags — satisfying the classification guard — but the secretarial API routes are hand-written, not
  registry-served, so they don't yet call `serialize_document(..., clearance=...)` the way
  `app/services/registry.py` does. Masking these is Phase 2/3 work (`SecretarialFile` generalization
  and the OCR/AI pipeline already touch this code) rather than a Phase 1 retrofit of every bespoke
  route.
  **Done 29 Dec 2026** (docs/RBAC_SIMULATION_2026-12-29.md, F2): `app/core/field_masking.py` masks
  tagged fields on every hand-written route, secretarial ones included, from the clearance of the
  route's permission dependency. Company Secretary and Delegated CS Secretarial hold `can_read_pii`
  and `can_read_restricted` on the secretarial doctypes (migration 0156); the other secretarial roles
  see DIN, date of birth, KYC, PAN and contact details masked. Routes that answer plain dicts (the
  KYC tracker, the statutory registers and their export, client requests, MCA captures, certified-copy
  signatories, visiting-card captures) name their personal keys with `masked_as` / `MaskedAs` /
  `masked_in_route`; `tests/unit/test_field_masking.py` lists the rest with reasons. Documents
  (invoice PDFs, e-invoice JSON, the income-tax return, meeting papers) print in full.
- **`redact_for_audit`'s fallback is a name heuristic**, not a full audit of all ~140 `log_audit()`
  call sites' doctype strings against every field they might carry. It's deliberately conservative
  (matches the architecture's own §4 vocabulary) — a doctype/field combination it misses fails open
  (stored unredacted), so this is a coverage floor, not a guarantee for every possible field name.

### Phase 2 — completion report (2026-09-18)

**Changed:**

- `backend/app/services/storage.py` — new. Thin async `aioboto3` wrapper: `put_object`,
  `delete_object`, `presigned_get_url` (signed against a separate public-facing endpoint from the
  one the backend itself uses, so a browser outside the Docker network can actually reach it),
  `ensure_bucket`. Path-style S3 addressing — a custom endpoint like MinIO's Docker-network hostname
  has no DNS entry for virtual-hosted-style URLs.
- `backend/app/models/attachments.py` — new `Attachment(Base, DocumentMixin, CompanyScopedMixin)`,
  replacing `SecretarialFile`. `entity_id` folded into the already-generic
  `reference_doctype`/`reference_id` pair rather than carried forward as a secretarial-specific FK.
- `backend/migrations/versions/0107_attachments.py` — new. Renames `secretarial_files` →
  `attachments` (RLS policy + `FORCE ROW LEVEL SECURITY` carry over automatically across a rename),
  migrates `entity_id` data into `reference_doctype`/`reference_id`, adds `role_permissions.can_download`/
  `can_export`.
- `backend/app/core/permissions.py`, `backend/app/schemas/core.py` — `ACTIONS` and
  `RolePermissionUpsert` gain `download`/`export`, splitting the single `read` permission the old
  download route used into three (view metadata / download bytes / bulk-export bytes).
- `backend/app/core/rate_limit.py`, `backend/app/core/config.py` — `rate_limit_attachment_download`/
  `_export`, keyed by user id (authenticated routes, not anonymous traffic). Export capped
  meaningfully tighter than download (20/60s vs. 60/60s) — closes two of the four rate-limiting gaps
  `docs/DATA_PRIVACY_ARCHITECTURE.md` §5's own table explicitly deferred to "the phase that ships
  the surface it protects".
- `backend/app/services/attachments.py`, `backend/app/api/v1/attachments.py`,
  `backend/app/schemas/attachments.py` — new CRUD + download + export routes. Upload stays
  base64-in-JSON-body (unchanged UX); bytes go to object storage, never a DB column, for new
  uploads. `/download` and `/export` return short-lived (5 min) presigned URLs, never a durable
  bucket URL — `/export` hard-caps at 100 items per call regardless of role grants, bounding the
  blast radius of one request.
- `docker-compose.yml`, `.github/workflows/ci.yml` — new `minio` service (`quay.io/minio/minio` —
  removed from Docker Hub Oct 2025, a real gotcha hit live) for local dev and CI.
- `frontend/src/views/core/AttachmentsView.vue`, `frontend/src/types/attachments.ts` — new page
  (`/attachments`): upload/view/download/export/delete, a live presigned-URL countdown, a
  "delete then re-check the same link" demo proving storage revokes access immediately rather than
  waiting for the signature's natural expiry, and a live rate-limit tester that fires real
  concurrent requests and shows the pass/429 split.
- `backend/scripts/seed.py` — fixed a real gap found during manual verification: the new
  `Attachment` doctype had never been seeded any role permissions (its predecessor,
  `Secretarial File`, had been); a non-superuser role got a 403 that looked like a bug until traced
  to the seed script, not the permission check itself.

**Tests run:** full suite against real Postgres + Redis + MinIO (`docker compose up -d`, fresh
`pip install -e ".[dev]"`) — **740 passed, 3 skipped, 0 failed**. `ruff check .` clean. Manual
verification: upload → download (presigned URL fetched the real bytes back, confirmed via `curl`
independent of the browser) → delete → confirmed both the DB row (404) and the MinIO object
(`AccessDenied`/404 on the old presigned URL) were actually gone, plus the natural 5-minute expiry
and the per-user rate limits, all exercised live through the new frontend page.

**Correction, found during manual verification:** a presigned URL fetched from inside my own
`docker compose run` verification container failed with `httpx.ConnectError`, that looked like a
bug in `presigned_get_url` itself. Root cause: `docker-compose.yml`'s `backend` service already sets
`OBJECT_STORAGE_PUBLIC_ENDPOINT_URL=http://localhost:9000` for the real use case (a browser on the
host) — inside my own verification container, "localhost" resolves to the container itself, not the
host. Not a code bug; fixed by overriding that one env var for verification commands specifically.

**Deliberately out of scope, carried forward:** presigned **PUT** (direct browser→S3 upload —
upload stays proxied through the backend, unchanged UX); bulk-migrating existing `db`-backend rows
into object storage (a data migration shouldn't need live object storage reachable *during*
`alembic upgrade head`; `storage_backend` stays a real discriminator the read path branches on, so
this is a clean follow-up, not a blocker).

### Phase 3 — completion report (2026-09-18) — deferred, interface only

**Why deferred:** the OCR feature this phase gates (`backend/app/services/ocr.py`, invoice
line-item extraction via a vision API) is owned and actively developed by another engineer, outside
this privacy work's scope. Reimplementing or refactoring it here would collide with in-flight work
that isn't this plan's to change. Rather than block on that or silently skip the phase, what ships
now is the extension point the architecture doc already calls for, so integration later is a
call-site change in `ocr.py`, not a redesign of either module.

**Changed:**

- `backend/app/services/ai_gateway.py` — new. `gated(complete, *, vendor, sensitivity, ...)` wraps
  a `ChatComplete`-shaped completer (structurally identical to `ocr.py`'s own protocol of the same
  shape, duplicated rather than imported — the dependency direction is `ocr.py` → this module, once
  wired up, not the reverse) with: an approved-vendor gate (`APPROVED_AI_VENDORS`, matching this
  codebase's existing `ocr_provider` vocabulary), and a hard Tier-3 block — `sensitivity="restricted"`
  refuses unconditionally regardless of vendor, and the refusal itself is logged via the Phase 1
  `log_read()` primitive as a Tier-3 access *attempt*, not only a successful read. Tier-1/2 document
  calls are the architecture's own named-exception carve-out (a scanned page can't be aliased the
  way a structured field can) and pass through once the vendor check clears. The **structured-call**
  path (allow-list/alias real fields before they leave — architecture §6) has no consumer yet and
  isn't built here; a separate extension point for whenever one exists, not implied by this module's
  current shape.
- `backend/tests/unit/test_ai_call_sites.py` — new guard. Static scan (introspection only, same
  idiom as `test_rls_coverage.py`): any module besides `ai_gateway.py` that imports `httpx` and
  looks AI-shaped (vendor-name/API-shape heuristics) fails the build — with `ocr.py` as one tracked,
  named, dated exception, not a silent gap. Verified live: a probe file mimicking a new direct AI
  call was added and confirmed the test fails and correctly names the offending file, then removed.
- `backend/tests/unit/test_ai_gateway.py` — new. Tier-1/2 pass-through, Tier-3 hard block
  (regardless of vendor), the refusal's audit-log call, and unapproved-vendor refusal — all against
  a fake completer and a fake session, no DB or network.
- `docs/AI_EXCEPTIONS_REGISTER.md` — new. The one new artifact §5 calls for: a short, living log of
  deliberate deviations from "every AI call goes through the gateway". One row today (`ocr.py`),
  with why it's excepted, since when, and what removes it.

**Tests run:** `ruff check .` clean. `pytest tests/unit -q` (excluding `test_storage.py`, which
needs `aioboto3` not installed in this host Python — a pre-existing Phase 2 environment gap,
unrelated to today's change and already verified passing inside Docker) — **486 passed, 0 failed**,
including the 8 new tests above. Not run against the full Docker integration suite: this phase adds
no DB, migration, route, or model — the introspection/unit tier these guards already live in is the
right one, matching `test_rls_coverage.py`/`test_sensitivity_coverage.py`'s own stated scope.

**Deliberately out of scope, carried forward — the actual Phase 3 work:**

- The `upload → store → extract → review → evidence-linked` flow itself: a real OCR-extraction
  request against a stored `Attachment`, a human-review step, and evidence-linking the reviewed
  result back to the attachment record. Needs the external OCR module to land first.
- Wiring `ocr.py`'s `extract_document()` to actually call through `ai_gateway.gated(...)` instead of
  `openai_complete` directly — the one-line integration this phase's design is built around, but
  still a change to a file this work isn't touching today.
- A real sensitivity source for document calls: today's gateway takes `sensitivity` as a caller-
  supplied argument: whoever wires the integration decides how a given attachment's tier is derived
  (its `category`, a future document-type classification, or otherwise) — deliberately left open
  rather than guessed at here.
- Vendor-approval paperwork (no-training terms, DPA, retention confirmation) — a legal/procurement
  sign-off, not an engineering default; tracked as "pending" in the exceptions register, not blocked
  on by the technical control, which is already live.

### Phase 4 — completion report (2026-09-18) — service identity done, secret manager not started

**Why partial:** "vendor keys in a secret manager" is a deployment-target decision (AWS Secrets
Manager, Vault, Azure Key Vault, or something else entirely) this plan doesn't have visibility into
and shouldn't guess at — out of scope until that's decided. Service identity for background jobs had
no such dependency and turned out to hide a second, more serious bug once actually inspected —
both are done.

**What was found, not just what was built:** inspecting `app/jobs/assets.py` (nightly depreciation)
and `app/jobs/subscription.py` (nightly billing) for the "borrowed superuser identity" gap the
architecture doc names surfaced something worse. Both jobs open their DB session directly
(`async_session_factory()`), never calling `set_company_context()` — the only place that arms the
RLS tenant GUC (`app.company_id`), otherwise armed exclusively by `get_tenant_db()` for interactive
requests. Verified live against the real, RLS-enforced Postgres (not the integration-test fixture —
see below): with no company context set, a company-scoped SELECT silently returns **zero rows** and
an INSERT is flatly rejected (`InsufficientPrivilegeError: new row violates row-level security
policy`). Since both jobs' first query scans for due work *across all companies* with no context set
at all, **`process_depreciation()` and `process_subscriptions()` were silently processing zero items
on every scheduled run** — not erroring, not alerting, just quietly doing nothing while logging
`posted: 0` / `generated: 0`, indistinguishable from "nothing was due today." Confirmed against real
data: after the fix, one live run of `process_depreciation()` posted **168** real, previously-stuck
depreciation entries across existing companies in this environment.

**Changed:**

- `backend/app/services/system_actor.py` — new. `resolve_system_actor(db, company_id)`: a
  `CurrentUser` for one seeded, dedicated account (`system@optireach.internal`, "System (Scheduled
  Jobs)"), scoped to whichever company is asking. Replaces the old `_resolve_actor_user()` (company
  owner → any user with a role in the company → **any System Manager in the entire database, no
  company filter** as a last resort) — that fallback was a live cross-tenant identity-leak path, not
  just an audit-honesty problem.
- `backend/scripts/seed.py` — `seed_system_actor()`: idempotent creation of that account (unguessable
  random password, `is_active=False`, global `System Manager` grant — same shape as `seed_admin`'s
  own grant), wired into `main()` so it self-heals on every container start like the rest of
  bootstrap.
- `backend/app/jobs/assets.py`, `backend/app/jobs/subscription.py` — restructured from "one
  cross-company query, then resolve an actor per company" to "list companies (not itself RLS-scoped,
  so safe to query first), then per company: `set_company_context()`, query *that* company's due
  items, resolve the system actor, process." Deleted the duplicated `_resolve_actor_user()` from
  both files.
- Both files' exception handlers now log the id captured *before* the call (a plain UUID) instead of
  re-reading `asset.id`/`sub.id` off the ORM object afterward — found live, while running the
  verification above: `depreciate_due()`'s own internal handler does exactly the latter, and a
  failure that leaves the session's connection unusable turns a routine "log and skip this one bad
  row" into an unhandled crash that takes the rest of the batch down with it (`MissingGreenlet` from
  an implicit lazy-reload attempted on a broken connection, while handling the *original* exception).
  This is a real, separate, pre-existing bug in `app/services/asset.py`'s own error path
  (`_post_journal`/`depreciate_due`, not touched here) — flagged below, not fixed, since it's outside
  this phase and outside a file this work has reason to change; fixing it only in the two call sites
  this phase already touches is what makes the batch actually resilient to it today.
- `backend/tests/unit/test_system_actor.py` — new. `resolve_system_actor` against a fake session:
  scoped correctly, returns `None` (not a raised error) when the account is missing.

**Tests run:** `ruff check .` clean. `pytest tests/unit -q` (same `test_storage.py` exclusion as
Phase 3, same pre-existing/unrelated reason) — **488 passed, 0 failed** (2 new). **Live verification
against the real Postgres** (not the integration-test fixture — see below for why that matters):
seeded the system actor for real; created a throwaway company + submitted asset with due schedule
rows via the real running API; ran `process_depreciation()` directly; confirmed posted rows went
from 0 → 5, and the resulting Journal Entry's `owner` exactly matched the seeded system actor's user
id (not a human). The one genuinely bad asset the run also encountered (a leftover, unrelated
fiscal-year mismatch from an earlier verification attempt) was caught and logged without crashing
the batch — confirming the exception-handling fix above, live, not just in theory. Cleanup removed
the throwaway company where possible; one is left in place (`Phase4 RLS Verify Co 2`) because it now
holds real, posted GL entries — `gl_entries` is append-only by design (a trigger rejects any DELETE),
correctly refusing to let a throwaway test silently erase a posted ledger row.

**Correction, why the standard integration-test fixture couldn't have caught this:**
`tests/integration/conftest.py`'s `ctx` fixture builds its schema via `Base.metadata.create_all` for
speed (~230 tests share it) — this creates tables, not RLS policies, since `CREATE POLICY` is raw
SQL inside Alembic migrations that `create_all` never runs. This is the exact "known limitation
carried forward, not fixed here" the Foundation+Phase 0 report already flagged: RLS coverage is
proven at the configuration level (`test_rls_coverage.py`), never at the runtime-enforcement level,
by anything in the standard suite. Not fixed here either — a genuine fix (running real migrations
against a scratch schema) is a bigger, separate change to shared test infrastructure ~230 tests
depend on, not something to bolt onto this phase. This is exactly why the verification above ran
against the real, migrated database directly instead of trusting a green `pytest` run.

**Deliberately out of scope, carried forward:**

- Vendor keys in a secret manager — needs a deployment-target decision first (§ above).
- `app/services/asset.py`'s own exception-logging bug (`depreciate_due`, around its `except
  Exception:` block) — real, found live, not fixed: outside this phase's two files, and worth its
  own look rather than a drive-by edit to a shared service module.
- RLS runtime enforcement still has no automated regression test (the pre-existing gap above) — this
  phase's live verification proved the fix by hand, once, not as a guard future changes benefit from.

## 3. The enforcement layer

Not a project that ends — a standing practice every future change is measured against, in order
of how early each mechanism catches a problem.

### 3.1 Fail at registration time, not at test time

The strongest guarantee is one a developer can't skip by forgetting to run a test.
`FieldSpec.sensitivity` (`app/registry/base.py`) should carry **no default** — registering a
descriptor without deciding a field's tier becomes a Python-level error at import time, the same
moment `test_descriptor_drift.py` already catches a descriptor that has drifted from its model.
That existing test — its own docstring calls it "the single most important safeguard for the
engine" — is the pattern to extend, not replace.

### 3.2 Automated guards on every pull request

| Guard | What it checks | Lives in |
|---|---|---|
| `test_rls_coverage.py` | every model using `CompanyScopedMixin` has a matching `company_isolation` policy and `FORCE ROW LEVEL SECURITY` across the migrations — introspection only, no database, same idiom as the existing descriptor-drift guard | `tests/unit` |
| `test_sensitivity_coverage.py` | every bespoke Pydantic schema field matching a known-sensitive name (email, phone, pan, bank, iban, din, dob, kyc, address…) carries an explicit tier — the safety net for fields outside the metadata engine that §3.1 can't reach | `tests/unit` |
| `test_audit_redaction.py` | a fixture row with a Tier-2/3 field set, run through `serialize_document`/`redact_for_audit`, never surfaces the raw value | `tests/unit` |
| `test_ai_call_sites.py` | static scan — the only module importing `httpx` to call an external AI-shaped host is `app/services/ai_gateway.py`; a new file making its own outbound AI call fails the build | `tests/unit` |
| `test_login_rate_limit.py`, `test_refresh_token_reuse.py` | `/auth/login` throttles after N attempts; replaying a spent refresh-token `jti` is rejected and kills the session | `tests/integration` |

### 3.3 A human gate for what a test can't judge

Coverage and redaction are checkable mechanically; whether a *new* integration, AI feature, or
export capability is a good idea is not. The team already runs a `/security-review` pass over
pending changes — a `/privacy-review` pass (or an extension of that skill) should run the same
way, triggered whenever a PR:

- adds a table or column holding personal or business-identifying data
- calls a new external service, or adds a new named exception through the AI gateway
- adds a new document-view, download or export surface
- changes what a CA/CS engagement rung can see

**Pipeline:** PR opens → automated guards (§3.2) run in CI → if the PR trips one of the four
triggers above, a Data Protection Design Review is required before merge; otherwise it merges once
guards are green → a quarterly audit (§5) reviews vendor terms, access grants and coverage drift,
opening follow-up PRs as needed.

### 3.4 The five questions every change answers

1. **Does this touch personal or business-sensitive data?** Classify it before merge — §3.1 forces
   this for engine-served fields.
2. **Does this add a company-scoped table?** The RLS policy and `FORCE ROW LEVEL SECURITY` ship in
   the same migration, not a follow-up.
3. **Does this call an external service?** AI calls go through the gateway; anything else joins the
   approved vendor register before it's wired in.
4. **Does this expose a way to view, download, or export data?** Rate limiting and audit logging
   apply — export gets the tightest limit of the three.
5. **Does this touch a Tier-2/3 field or a KYC document?** Confirm the RBAC flag exists and reads
   are logged, not just writes.

## 4. Data principal rights — access, correction, erasure

The one capability the architecture didn't plan for, and the part of "DPDP by design" that's a
product workflow, not a database control.

**Who's actually responsible for what.** For data a tenant business enters about its own
customers, vendors or employees, that tenant is the data fiduciary — OptiReach provides the tool,
it doesn't stand between the tenant and their customer. A central OptiReach support queue actioning
every tenant's customer requests would be both operationally unworkable and the wrong party
answering. The exception is OptiReach's own platform-level data (login accounts, platform admin
records), where OptiReach itself is the fiduciary. The design follows from that split: this ships
as **tenant-facing self-service tooling**, not a central request queue.

- **Look up a data footprint.** A tenant admin searches by name, email, phone or PAN (via the
  Tier-2 blind index from Phase 6) and gets back every record referencing that person — Customer,
  Contact, SecretarialPerson, uploaded documents referencing them — tagged by tier.
- **Access.** Export a plain report of what's held about that person.
- **Correction.** Routes to the normal edit permission on each underlying record — no new write
  path, just a guided entry point.
- **Erasure.** Runs against the retention rules already designed (architecture §7): a record tied
  to a live statutory obligation is reported back with that basis stated, not silently refused; a
  standalone record with no statutory tie is actually deleted, or crypto-shredded if it's Tier 2/3
  material under a per-tenant key.
- **Identity verification of the requester\*** — a policy decision for legal/product to set before
  this ships, not an engineering default. The tool supports whatever verification step is decided,
  rather than assuming one.

## 5. Ongoing governance & ownership

| Owns | Primary owner type | Cadence |
|---|---|---|
| Guard tests passing, classification coverage, RLS coverage | engineering — a named privacy/data-protection lead | continuous (CI) + quarterly report |
| Vendor register — no-training terms, DPA status, retention | engineering lead + procurement/legal sign-off | quarterly re-confirmation |
| Active CA/CS engagements and their access rung | engineering lead, flagged to account owners | quarterly — flag anything at `ledger_read`/banking that looks stale |
| Named AI-gateway exceptions (document OCR and any future ones) | engineering lead — logged in an exceptions register | quarterly — still needed, still approved? |
| Consent/notice content, DPO designation\*, breach runbook\*, grievance process\* | legal/compliance | set once, reviewed on any DPDP rule change |

**Exceptions register** — the one new artifact this introduces beyond code: a short, living log,
one line per named exception (`document OCR sends Tier-1/2 images to Vendor X, approved by
[name] on [date]`), so every deliberate deviation from default-deny is visible and reviewable
instead of buried in a code comment nobody revisits.

## 6. DPDP alignment map

What the engineering controls support, and what still needs a legal/organisational decision —
kept as separate columns on purpose.

| Principle | Engineering control | Status | Still needs legal/org work\* |
|---|---|---|---|
| Purpose limitation & data minimisation | tiered classification; AI gateway allow-list; internal services operate on identifiers, not identity | designed — Phases 1, 4 | confirm documented processing purpose per feature |
| Security safeguards | RLS, field-level RBAC, envelope encryption (Tier 2/3), credential lifecycle, rate limiting | designed — Phases 0, 1, 4, 6 | — |
| Storage limitation / retention | tier-specific retention; statutory-record carve-out; crypto-shred path | designed — architecture §7 | tenant-configurable retention periods need sign-off per data class |
| Data principal rights — access, correction, erasure | tenant-facing lookup, export, correction routing, tiered erasure | planned — §4 above | requester identity-verification policy |
| Notice & consent | — | not an engineering control | notice content and consent capture — product/legal workstream |
| Grievance redressal | audit trail supports investigating any complaint | partially supported | a named contact and process |
| Breach notification | audit trail + mandatory Tier-3 read logging gives the forensic basis | partially supported | notification timelines and runbook |
| Data Protection Officer / significant-fiduciary obligations | — | N/A | whether these apply, and who holds the role, is a legal/org determination |
| Cross-border transfer | object-storage vendor's stated data-residency region | partially addressed — vendor register | confirm any restricted-transfer scenarios |

---

Published artifact (with diagrams): [Privacy Implementation Plan](https://claude.ai/code/artifact/cb925aa8-4cb2-4b6a-a7fa-54e7a864cb89)
