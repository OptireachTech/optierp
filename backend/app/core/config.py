"""Application settings.

All configuration is read from environment variables (or a local ``.env``)
via pydantic-settings — no hardcoded secrets anywhere (Section 9, rule 5).
"""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- App ---
    app_name: str = "OptiReach ERP"
    environment: str = "development"  # development | staging | production
    debug: bool = False
    api_v1_prefix: str = "/api/v1"

    # --- Security ---
    secret_key: str = Field(min_length=32, description="JWT signing key. Required, no default.")
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7
    refresh_cookie_name: str = "optireach_refresh"
    refresh_cookie_secure: bool = True  # set False only for plain-http local dev

    # --- Database ---
    # The application connects as a NON-owner role so PostgreSQL row-level
    # security applies. Alembic migrations use the owner role.
    # MANUAL_REVIEW: multi-tenancy model — shared DB + RLS assumed (vs. DB-per-tenant).
    database_url: str = Field(description="postgresql+asyncpg://erp_app:...@host/erp")
    migrations_database_url: str | None = Field(
        default=None, description="Owner-role DSN for Alembic; defaults to database_url."
    )
    db_echo: bool = False
    # Test-only (docs/CI_TEST_PERFORMANCE_PLAN.md Phase 2): when set, every connection from
    # `engine` gets this as its Postgres `search_path`, so a pytest-xdist worker's unqualified
    # tables (everything except the read-only `statutory` catalogue) land in its own schema
    # instead of the shared `public` one two workers would otherwise stomp on concurrently.
    # Never set outside tests — see tests/conftest.py.
    db_search_path: str | None = None

    # --- Redis (websocket pub/sub, rate limiting) ---
    # MANUAL_REVIEW: Redis assumed available for realtime + rate limiting.
    redis_url: str = "redis://localhost:6379/0"

    # --- Rate limiting (Privacy Phase 0 — credential-testing surface) ---
    # Applied to /auth/login and /auth/refresh, keyed by client IP. Fails open
    # (logs a warning, lets the request through) if Redis is unreachable —
    # availability over strict enforcement, matching this app's existing
    # posture toward Redis (see app/core/websocket.py).
    auth_rate_limit_enabled: bool = True
    auth_rate_limit_attempts: int = 10
    auth_rate_limit_window_seconds: int = 60
    # Per-account lockout (audit H2): failed sign-ins for one email, from any number of
    # IPs, lock that email for the rest of the window. Same response for unknown emails.
    login_lockout_attempts: int = 5
    login_lockout_window_seconds: int = 900
    # Reverse proxies whose X-Forwarded-For / -Proto are believed (audit H2): comma-separated
    # IPs or CIDRs, e.g. the nginx container's address. Empty = trust no one, so a client
    # reaching uvicorn directly can never choose its own IP. Never "*" while the backend
    # port is reachable from anywhere but the proxy.
    trusted_proxy_ips: str = ""

    # --- Self sign-up (docs/CA_CS_CLIENT_ONBOARDING_PLAN.md section 12.1) ---
    # Businesses and practices create their own organisation at /signup. Set SIGNUP_CODE to
    # require a code (e.g. one you hand to the firms in a test); SIGNUP_ENABLED=false closes it.
    signup_enabled: bool = True
    signup_code: str = ""

    # Privacy Phase 2 — the two rate-limiting surfaces the architecture doc's own
    # table deferred to "the phase that ships the surface it protects": a single
    # download is a per-record read, export is the realistic bulk-exfiltration
    # path, so its cap is meaningfully tighter. Keyed by user id, not IP (these
    # are authenticated routes) — see app/core/rate_limit.py.
    attachment_download_rate_limit_attempts: int = 60
    attachment_download_rate_limit_window_seconds: int = 60
    attachment_export_rate_limit_attempts: int = 20
    attachment_export_rate_limit_window_seconds: int = 60
    # The director portal — the only unauthenticated surface (plan §2.9). Generous
    # per token, because one director reading a board pack legitimately makes a
    # handful of requests in a minute; much tighter per IP, because nothing
    # legitimate drives many different tokens from one address.
    portal_rate_limit_attempts: int = 30
    portal_ip_rate_limit_attempts: int = 60
    portal_rate_limit_window_seconds: int = 60
    # Invitation codes are short enough to be typed, so the guessing budget is
    # capped rather than left to entropy alone.
    invitation_redeem_rate_limit_attempts: int = 10
    invitation_redeem_rate_limit_window_seconds: int = 300

    # --- Object storage (Privacy Phase 2 — attachments) ---
    # S3-compatible; MinIO locally (docker-compose.yml), any S3-compatible endpoint
    # in production via these same env vars. Two endpoints on purpose: the backend
    # talks to `object_storage_endpoint_url` (e.g. the Docker-network "minio"
    # hostname), but a presigned URL has to be signed for whatever host the
    # *browser* can actually reach — object_storage_public_endpoint_url. When the
    # public one is unset, it falls back to the internal one (fine outside Docker,
    # e.g. a real S3 bucket reachable directly).
    object_storage_endpoint_url: str | None = None
    object_storage_public_endpoint_url: str | None = None
    object_storage_region: str = "us-east-1"
    object_storage_access_key: str | None = None
    object_storage_secret_key: str | None = None
    object_storage_bucket: str = "optireach-attachments"

    # --- CORS ---
    allowed_origins: str = "http://localhost:5173"

    # Public base URL of the SPA. Used to build the tokenised links emailed to
    # directors, who have no login (Module 13) — the link has to be absolute because
    # it is opened from an email client, not from within the app.
    public_base_url: str = "http://localhost:8080"
    # The product's name in emails and legal text the server writes. The app is white-labelled:
    # keep this equal to product_name in frontend/public/brand/config.json.
    product_name: str = "OptiReach ERP"

    # --- Email ---
    # MANUAL_REVIEW: email provider — plain SMTP assumed (vs. SendGrid/SES).
    smtp_host: str = "localhost"
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "noreply@example.com"
    smtp_tls: bool = True

    # --- Scheduler ---
    scheduler_enabled: bool = True

    # --- OCR (line-item extraction from scanned invoices / POs) ---
    # OpenAI-compatible vision API. Empty key → extract returns `ocr_not_configured`.
    ocr_provider: str = "openai"  # openai | azure | disabled
    ocr_api_key: str = ""
    ocr_api_base: str = "https://api.openai.com/v1"
    ocr_model: str = "gpt-4o-mini"
    ocr_timeout_seconds: float = 90
    ocr_max_bytes: int = 10 * 1024 * 1024
    # Log the model's raw reply before parsing/matching, to tell "the model read it
    # wrong" apart from "we matched it wrong". Off by default: the reply contains
    # the document's contents, so keep it to local debugging.
    ocr_log_raw_response: bool = False

    # --- Document capture (docs/DOCUMENT_CAPTURE_AND_EXTRACTION_PLAN.md) ---
    # Clairic (Cloudflare Workers AI, @cf/cloudflare/clairic) is the first extractor; the OCR_*
    # OpenAI-compatible path above is the fallback. Credentials come from the environment only.
    clairic_account_id: str = ""
    clairic_api_token: str = ""
    # Direct to Workers AI, never through AI Gateway: zero retention only holds without it.
    clairic_api_base: str = "https://api.cloudflare.com/client/v4"
    clairic_timeout_seconds: float = 90
    # The model page allows more; 4 is the plan's cap and is kept until the bake-off says otherwise.
    clairic_max_pages_per_request: int = 4
    clairic_max_image_bytes: int = 4 * 1024 * 1024  # per image, the provider's limit
    # Cloudflare as an AI vendor: approved by the owner on 2026-12-23 (plan section 5.1). Set false in an
    # environment to make the gateway refuse every Clairic call, so captures use the fallback reader.
    # Sending card and document images outside India (Cloudflare chooses the region) was allowed by the
    # owner on 2026-12-23. Retention is capture_unsaved_retention_days below.
    clairic_vendor_approved: bool = True
    capture_provider_order: str = "clairic,openai"  # tried in this order; unavailable ones are skipped
    capture_max_pdf_pages: int = 12
    # A field below this confidence is flagged "uncertain" so the app can highlight it.
    capture_low_confidence: float = 0.8
    # Cost control: captures one company may upload per calendar month (UTC). 0 = no limit.
    capture_monthly_limit: int = 0
    # Privacy: a capture nobody saved (ready, failed or rejected) loses its stored images and what was read
    # from them this many days after upload. 0 = keep them (the owner's choice, 2026-12-27). A saved card or
    # bill keeps its image on the contact or invoice, like any other attachment.
    capture_unsaved_retention_days: int = 0

    # Reminders and notifications (docs/REMINDERS_AND_NOTIFICATIONS_PLAN.md). During development
    # everything stays inside the application: the in-app list and email through our own mail
    # server. WhatsApp is built ready and switched off (§8.10); switching it on also needs a provider
    # adapter (decision D9) and approved templates. Push (Firebase) is not built (decision D1).
    reminders_enabled: bool = True
    whatsapp_enabled: bool = False
    whatsapp_provider: str = ""  # meta_cloud | gupshup | ... (D9); empty = none
    whatsapp_monthly_cap: int = 1000  # messages per company per month while OptiReach pays (D10)
    push_enabled: bool = False

    # Sign-in and number confirmation by a one-time code to a mobile number. How the code reaches
    # the person: "simulated" (nothing is sent; the API returns the code so the app can show it, for
    # development only, refused in production and staging), "whatsapp" (needs WhatsApp switched on and
    # a provider), or "off". Empty = "simulated" in development, otherwise "whatsapp" when WhatsApp
    # is on, else off. SMS is not built yet.
    otp_delivery: str = ""
    otp_code_minutes: int = 5
    otp_code_attempts: int = 3
    otp_resend_seconds: int = 60
    otp_codes_per_number_per_hour: int = 5
    # §8.7: once on, the secretarial nightly job stops emailing its staff digest to team members;
    # they get cosec.filing_due / cosec.filing_overdue through the reminders instead. Client emails
    # and extra addresses keep their old path.
    reminders_replace_secretarial_staff_digest: bool = True

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    @property
    def alembic_url(self) -> str:
        return self.migrations_database_url or self.database_url

    @property
    def object_storage_public_url(self) -> str | None:
        return self.object_storage_public_endpoint_url or self.object_storage_endpoint_url


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # values come from the environment
