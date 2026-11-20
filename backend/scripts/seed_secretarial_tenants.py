"""Create the two demo tenants the Secretarial seeds expect, if they do not exist.

    * Mango Appliances Demo   - the business (does its own secretarial work)
    * OptiReach Demo Pvt Ltd  - the Company Secretary practice

``seed_showcase`` normally creates them, but that orchestrator has drifted from the seeders it calls
(``seed_demo`` no longer accepts ``--variant``), so on a fresh database it creates nothing. This does
only the one thing the Secretarial demo needs -- two companies with their chart of accounts -- through
the real API as the administrator, and is idempotent.

Run ``seed_demo --company-name "Mango Appliances Demo" --abbr MAD --seed 42`` afterwards if you also
want accounting data behind Mango (invoices, parties, stock); the Secretarial demo works without it,
but Mango's ledger-derived figures are only meaningful with it.

    python -m scripts.seed_secretarial_tenants
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument("--database-url", default=os.environ.get("SEED_DATABASE_URL") or os.environ.get("MIGRATIONS_DATABASE_URL"))
p.add_argument("--admin-email", default=os.environ.get("ADMIN_EMAIL", "admin@example.com"))
p.add_argument("--admin-password", default=os.environ.get("ADMIN_PASSWORD", "ChangeMe!123"))
ARGS = p.parse_args()

if ARGS.database_url:
    os.environ["DATABASE_URL"] = ARGS.database_url
else:
    from app.core.config import get_settings

    os.environ["DATABASE_URL"] = get_settings().alembic_url

from app.core.config import get_settings  # noqa: E402

get_settings.cache_clear()

from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.core.database import async_session_factory  # noqa: E402
from app.main import app  # noqa: E402
from app.models.core import Company  # noqa: E402

TENANTS = [("Mango Appliances Demo", "MAD"), ("OptiReach Demo Pvt Ltd", "ODPL")]


async def main() -> None:
    from app.core.production_guard import refuse_demo_seed  # noqa: PLC0415

    refuse_demo_seed("seed_secretarial_tenants")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        login = await client.post(
            "/api/v1/auth/login", json={"email": ARGS.admin_email, "password": ARGS.admin_password}
        )
        if login.status_code != 200:
            raise SystemExit(
                f"! cannot log in as {ARGS.admin_email}: run `python -m scripts.seed --admin-email ... "
                "--admin-password ...` first to create the administrator and the roles."
            )
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        for name, abbr in TENANTS:
            async with async_session_factory() as db:
                exists = await db.scalar(select(Company.id).where(Company.company_name == name))
            if exists:
                print(f"  {name}: already exists")
                continue
            resp = await client.post(
                "/api/v1/companies",
                json={"company_name": name, "abbr": abbr, "default_currency": "INR", "country_code": "IN"},
                headers=headers,
            )
            if resp.status_code != 201:
                raise SystemExit(f"! could not create {name}: {resp.status_code} {resp.text[:200]}")
            print(f"  {name}: created")


if __name__ == "__main__":
    asyncio.run(main())
