# Security audit — 2026-11-13

Scope: backend (`backend/app`), frontend (`frontend/src`), deploy config (`docker-compose.yml`,
`frontend/nginx.conf`, `infra/`), git history. Method: code reading plus `npm audit`,
`pip-audit` and the existing RLS coverage guard (`tests/unit/test_rls_coverage.py`, passes).
**Nothing was reproduced against a running instance** and nothing was fixed. Each Critical and
High item needs a failing test in `tests/rls` (run as `erp_app` against a migrated DB) before the fix.

Earlier findings S1 and S2 (`docs/architecture/ARCHITECTURE_GAPS.md`) are still present and
appear below as part of C1–C3.

## Status

| Item | Status (2026-11-13) |
|---|---|
| C1, C2, C3 | **Fixed** (uncommitted). Reproduced live on a running backend before the fix, blocked after. Covered by `backend/tests/rls/test_rls_tenant_admin.py` (12 tests, 10 failed before the fix). Full RLS suite: 331 passed; integration: 571 passed, 7 skipped; unit: 589 passed (plus the known `test_storage` fixture error). |
| H1 | **Fixed 2026-11-20** (branch `feat/practice-onboarding`, uncommitted). Three layers: the schema accepts only `data:image/(png\|jpeg\|webp\|gif);base64,…`; a stored profile drops just its unsafe image fields on read (the rest of the profile survives); `html_to_pdf` passes `safe_url_fetcher`, which refuses every non-`data:` URL, and WeasyPrint ≥ 69's own `URLFetcher(allowed_protocols={"data"})` underneath. Tests: `tests/unit/test_pdf_fetcher.py`, `tests/rls/test_rls_settings_scope.py`. Reproduced live before/after on own uvicorn ports. **Not yet exercised against real WeasyPrint** (no GTK locally, Docker was down). Re-check in the container: a stored `http://` logo must produce a PDF and a "Refusing to fetch" warning, with no outbound request. SVG logos stored before the fix stop printing; users re-upload as PNG/JPEG. |
| S4 (new, 2026-11-20) | **Fixed with H1.** Found while fixing it: `PUT /settings` stored whatever `company_id` the body named, and `GET /settings/{key}?company_id=` read any company. `system_settings` has no RLS (M4), so a company admin could write the **instance-wide** `print_settings` every company inherits (turning H1 into SSRF that every tenant triggers), overwrite another company's settings, or read its bank details. Same class as C2. Now confined via `admin_scope`: a non-platform admin's write lands in their own company, another company → 403, reading another company → 404. 5 RLS tests (3 failed before); reproduced live before/after. |
| H2 | **Fixed 2026-11-20** (branch `feat/practice-onboarding`). (1) `TRUSTED_PROXY_IPS` installs uvicorn's `ProxyHeadersMiddleware` as the outermost layer, so the limiters, audit trail and portal logs see the real client; empty = trust no one. Compose gives nginx a fixed address (`172.28.0.10` on a fixed `172.28.0.0/24` network) and trusts only that, so a request to the published `:8000` cannot spoof its IP. Changing the subnet on an existing stack needs one `docker compose down`. (2) Per-account lockout: 5 failed sign-ins per email (any IP) in 15 min lock that email; unknown emails behave identically; the email is hashed in the key; success clears it. (3) Redis down now falls back to an in-process counter instead of allowing everything, and the Redis client has 0.5 s timeouts so a hung Redis cannot stall sign-in. Tests: `tests/unit/test_rate_limit_h2.py` (15), `tests/rls/test_rls_login_lockout.py` (3). Live before/after on own uvicorn ports: before, no lockout and (Redis down) no limit at all; after, account locked, one IP throttled, eleven different clients independent; with `TRUSTED_PROXY_IPS` unset those eleven shared one bucket and were all refused, which is the site-wide lockout. Not yet run behind the real nginx container (Docker was down). |
| M1 | **Fixed 2026-11-20** (branch `feat/practice-onboarding`). `app/core/production_guard.py`: with `ENVIRONMENT=production` or `staging`, `create_app()` refuses to start and lists every problem at once. It checks: a published or placeholder `SECRET_KEY`; DB DSNs with a published, missing or username-equal password; Redis without a password; MinIO/SMTP published defaults; `REFRESH_COOKIE_SECURE=false`; `DEBUG`; `TRUSTED_PROXY_IPS=*`; localhost `PUBLIC_BASE_URL`/`ALLOWED_ORIGINS`. Messages name the setting, never the value. All 14 demo seeders refuse to run in production (D4: pilot data becomes production data), and `scripts.seed` refuses a default or < 12-character admin password; a unit test fails if a new `seed_*.py` lacks the guard. Compose binds Postgres, Redis, Mailhog and MinIO to `127.0.0.1` (backend 8000 and frontend 8080 stay on all interfaces for device testing). Tests: `tests/unit/test_production_guard.py` (35). Live: HEAD started normally with `ENVIRONMENT=production` and the dev `.env`; the fix refused with 7 problems listed; `seed_showcase`, `seed_demo`, `seed_secretarial_deep` and a default-password `seed` all refused. Not covered: the hard-coded dev passwords in `infra/init-db.sql` (dev bootstrap only; a production DB is provisioned separately and its DSN is checked). |
| S5 (new, 2026-11-20) | **Fixed** (branch `feat/practice-onboarding`). Found in the onboarding walkthrough: `GET /companies` gave every company's System Manager the whole list (`"System Manager" in user.roles`, the C1–C3 pattern), so a newly signed-up business saw every other organisation's name and GSTIN, and `GET`/`PATCH /companies/{id}` and `/companies/{id}/chart-of-accounts` took any id: a business owner could rename or re-key another tenant's company. `companies` has no RLS (it is the tenant table). Now `is_platform_admin` gates the full list, and `company.get_company_for` answers 404 to anyone without a role in that company. `tests/rls/test_rls_onboarding_smoothing.py::test_one_organisation_cannot_see_or_change_anothers_company` fails on the old code. Same pass: self-service password change, forced change of temporary passwords (migration 0121) and owner/partner reset for their own team (docs/CA_CS_CLIENT_ONBOARDING_PLAN.md §13). |
| Everything else | Open |

How the fix works: `core/permissions.py` adds `is_platform_admin` (a `System Manager` row with
`company_id IS NULL`, checked in the DB because tokens merge global and company roles) and
`admin_scope`. Everyone except the platform admin is confined to the company in their token:
- New users and roles go to that company. Any other company gets a 403.
- Users outside it return 404.
- Password, `is_active` and `default_company_id` can't be changed for a user who also belongs
  elsewhere (403).
- Permission rows always carry that company.
- Login refuses a company the user holds no role in. A stale default company falls back to none.

## Critical

### C1. A tenant admin can become a global superuser, then enter any tenant
1. Whoever creates a company gets `System Manager` scoped to that company
   (`services/company.py:117`). That role passes every `require_permission` check, including
   `User:create`.
2. `POST /api/v1/users` accepts `default_company_id: null` and any role name
   (`schemas/core.py:107`). Role rows are written with `company_id=payload.default_company_id`
   (`services/user.py:46`), so this creates a **global** `System Manager`. `PATCH /users/{id}`
   does the same through `update_user` (`services/user.py:117`).
3. `POST /auth/login` uses `payload.company_id` without checking access (`api/v1/auth.py:64`).
   `get_user_roles` always includes global roles, so the new user receives a token scoped to the
   victim tenant, holding `System Manager`. RLS then applies the victim's `company_id`.

Result: full read and write access to every tenant's books.

Fix: only an existing *global* `System Manager` may grant a role with `company_id IS NULL`.
Otherwise, force `company_id = current_user.company_id`. Login must call `get_user_roles`, and
reject the request if the user holds no role for the requested company (the same check
`switch_company` already makes). Consider restricting which role names a tenant may grant.

### C2. Any tenant can rewrite the permission matrix for all tenants
`RolePermissionUpsert.company_id` defaults to `None` (`schemas/core.py:180`), and
`upsert_role_permission` uses it as given (`services/settings.py:81`). `role_permissions` has no
RLS. A user with `Role:write` in tenant A therefore changes the **global** row that every tenant
falls back to. For example, they can grant `can_read` on Sales Invoice to everyone, or revoke
access across the product. `list_role_permissions` also returns every tenant's rows.

Fix: ignore the client-supplied `company_id` unless the caller is a global System Manager. Set it
to `current_user.company_id` otherwise, and filter the list endpoint the same way.

### C3. User admin endpoints are not tenant-scoped (S1)
`list_users`, `get_user` and `update_user` (`services/user.py`) have no `company_id` filter, and
`users`/`user_roles` have no RLS. Any tenant admin can list every user on the platform
(emails and names) and `PATCH /users/{id}` **another tenant's user**, setting a new
`password`, `is_active` or `roles`. That is account takeover across tenants.

Fix: limit the queries to users holding a `user_roles` row for `current_user.company_id`.
Return 404 otherwise.

## High

### H1. SSRF and local file reads through PDF rendering
`PrintProfile.logo_data_uri` and `signature_data_uri` (`schemas/printing.py:39,45`) are only
length-checked. They are written into `<img src="…">` (`print_formats/base/layout.html:76,104`),
and WeasyPrint's default URL fetcher follows `http(s)://` and `file://`
(`core/pdf.py:47`). A user who can edit print settings can make the server request internal
hosts (`minio:9000`, `redis`, cloud metadata `169.254.169.254`) on every PDF render.

Fix: validate `^data:image/(png|jpeg|webp|gif);base64,`. Also pass a `url_fetcher` to
`HTML(...)` that refuses everything except `data:` URLs.

### H2. Rate limiting stops working behind nginx
The limiter keys on `request.client.host` (`core/rate_limit.py:63`). Uvicorn runs without
`--proxy-headers --forwarded-allow-ips`, so behind nginx every request comes from the nginx
container's IP. The login limit (10/min) is therefore **site-wide**: one script can lock out
every user, and per-IP protection against credential stuffing is gone. The audit trail's
`request_ip` is always nginx. The limiter also allows every request if Redis is down, and there
is no per-account lockout.

Fix: run uvicorn with `--proxy-headers --forwarded-allow-ips=<nginx network>`, and add a
per-email failure counter on login.

### H3. No multi-factor authentication
There is no TOTP or WebAuthn anywhere. The app holds financial, tax and statutory data, and
admins have powers like the ones in C1–C3. Add TOTP at least for `System Manager` and for
delegated (CA/CS firm) users.

## Medium

### M1. Default credentials with no production guard
- `SECRET_KEY=local-dev-secret-key-change-in-production-0001` is in `docker-compose.yml:57`
  and `backend/.env.example`. It satisfies `min_length=32`, and nothing refuses it when
  `ENVIRONMENT=production`. Anyone who has read the repo can forge tokens for a deployment that
  kept it.
- `postgres/postgres`, `minioadmin/minioadmin`, `ADMIN_PASSWORD` default `ChangeMe!123`,
  `DEMO_PASSWORD` default `Demo@12345`, and DB roles `erp_owner`/`erp_app` with password `milin`
  (`infra/init-db.sql`).
- Compose publishes 5432, 6379 (Redis has no password), 9000/9001 and 8025 on all interfaces.

Fix: fail startup in production if `secret_key` or any storage or DB credential matches a known
default. Bind dev ports to `127.0.0.1`.

### M2. Vulnerable dependencies
- Frontend (`npm audit --omit=dev`): 8 high (postcss, nanoid, source-map-js), mostly build-time.
  `npm audit fix` resolves them.
- Backend local environment: pyjwt 2.12.1 (19 advisories, fixed in 2.15), starlette 0.52.1 (10),
  pillow 12.1.1 (77), aiohttp 3.14.3, weasyprint 69 (fixed in 70), lxml, urllib3,
  pydantic-settings.
- `pyproject.toml` uses lower bounds only and has no lockfile. Images are not reproducible, and
  nothing records which versions production actually runs. Add a lockfile and run `pip-audit`
  in CI.

### M3. OCR endpoint has no permission check and no rate limit
`POST /ocr/extract` (`api/v1/core/ocr.py:38`) needs only a login. Any user can drive the paid
vision API without limit.

### M4. More `company_id` tables without RLS
`audit_logs`, `system_settings`, `user_permissions` and `workflow_action_logs` carry
`company_id` but don't use `CompanyScopedMixin`, so the coverage guard does not see them. They
rely only on application filters. Extend the guard to cover every table with a `company_id`
column.

## Low

- **Uploads** (`services/attachments.py`): the content type is trusted from the client, with no
  magic-byte check. The raw `file_name` goes into the S3 key and into `Content-Disposition`
  (`api/v1/attachments.py:155`), so quotes can break the header. Sanitise the name.
- **Unsandboxed preview iframe** (`frontend/src/views/secretarial/DocumentsView.vue:375`): a
  `srcdoc` iframe without `sandbox` runs in the app origin. Content is escaped today
  (`render_html.py`); add `sandbox` as `PrintPreviewModal.vue` does.
- **No security headers** in `frontend/nginx.conf`: no CSP, `frame-ancestors`/X-Frame-Options,
  HSTS, or `X-Content-Type-Options`.
- **Non-sandboxed Jinja** in `core/notifications.py:27` (autoescape off). It is not
  user-editable today; switch to `SandboxedEnvironment` before it ever becomes editable.
- Recipient email addresses are logged on send failure (`core/notifications.py:63`).

## Passed

| # | Check | Evidence |
|---|---|---|
| 1 | SQL injection | ORM with bound parameters. The only f-string SQL (`core/database.py:89`) interpolates `str(uuid.UUID)`. |
| 2 | XSS | No `v-html`, `innerHTML` or `eval` in `frontend/src`. Print templates autoescape; secretarial renderer escapes by hand. |
| 3 | CSRF | API auth is a bearer header. The refresh cookie is `httpOnly`, `SameSite=Lax`, and scoped to `/api/v1/auth`. |
| 7 | JWT | Secret required (≥32 chars), algorithm pinned on decode, `type` claim checked, 15-min access tokens, refresh jti rotation with reuse detection. Only the default value is a problem (M1). |
| 8 | Exposed secrets | No keys in the tree or git history; `.env` is git-ignored. |
| 9 | Password hashing | bcrypt with a per-hash salt. |
| 11 | CORS | Explicit origin list; no wildcard together with credentials. |
| 12 | Tokens in localStorage | Access token kept in memory; refresh token in an httpOnly cookie. |
| 13 | Client-side-only permissions | Every tenant route checks permissions on the server (AST scan of `api/`). |
| 15 | Webhook signatures | N/A: the app has no inbound webhooks. |
| 17 | Source maps | None in `frontend/dist`; Vite default. |
| 19 | Logs | No passwords or tokens logged; raw OCR output off by default; portal and invitation tokens stored as SHA-256. |
