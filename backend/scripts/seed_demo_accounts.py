"""One demo login per role, and a mobile number on every demo login (docs/DEMO_ACCOUNTS.md).

1. In Mango Appliances Demo, one login for every role an administrator can give by hand, each
   holding that role alone (``ROLE_LOGINS``, password ``Demo!Pass123``). The three practice roles
   already have one-role logins in Verma & Co Demo, made by ``scripts/seed_practice_levels_demo.py``
   (``PRACTICE_ROLE_LOGINS``). Delegated roles are not given by hand: a business grants them when it
   gives a practice access (docs/ADVISOR_CONSENT_DEMO_GUIDE.md).
2. Every demo login in ``DEMO_MOBILES`` and ``ROLE_LOGINS`` gets its mobile number, confirmed as
   ``simulated``. With codes simulated (development), "Sign in with mobile number instead" on the
   login page shows the code on screen. The numbers are made up. A number confirmed in simulation
   stops counting once real codes are switched on (``services/otp.trusted_number``), so no message
   is ever sent to one.

The platform admin (admin@example.com) gets no number on purpose: in simulation anyone who knows a
number can sign in with it, which would get round the admin's own password.

Idempotent: a role login that exists is put back to its one role, this password and no document
limits; a number already in place is left alone. Demo logins that their own seed has not made yet
are listed and skipped, so run this after the other demo seeds (and again after any of them).
Refuses production and staging.

Usage (from backend/, after ``python -m scripts.seed_demo``)::

    python -m scripts.seed_demo_accounts
"""

from __future__ import annotations

import asyncio
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

COMPANY = "Mango Appliances Demo"
PASSWORD = "Demo!Pass123"


@dataclass(frozen=True)
class RoleLogin:
    role: str
    email: str
    first_name: str
    mobile: str  # E.164


# One per role an administrator can give by hand in a business (roles.json kinds owner, module and
# extra). The last name is the role, so lists show who is who.
ROLE_LOGINS: tuple[RoleLogin, ...] = (
    RoleLogin("System Manager", "system.manager@demo-erp.com", "Vivek", "+919000020001"),
    RoleLogin("Accounts Manager", "accounts.manager@demo-erp.com", "Asha", "+919000020002"),
    RoleLogin("Accounts User", "accounts.user@demo-erp.com", "Rohit", "+919000020003"),
    RoleLogin("Stock Manager", "stock.manager@demo-erp.com", "Imran", "+919000020004"),
    RoleLogin("Stock User", "stock.user@demo-erp.com", "Deepa", "+919000020005"),
    RoleLogin("Purchase Manager", "purchase.manager@demo-erp.com", "Farhan", "+919000020006"),
    RoleLogin("Purchase User", "purchase.user@demo-erp.com", "Pooja", "+919000020007"),
    RoleLogin("Sales Manager", "sales.manager@demo-erp.com", "Nikhil", "+919000020008"),
    RoleLogin("Sales User", "sales.user@demo-erp.com", "Sneha", "+919000020009"),
    RoleLogin("Manufacturing Manager", "manufacturing.manager@demo-erp.com", "Gaurav", "+919000020010"),
    RoleLogin("Manufacturing User", "manufacturing.user@demo-erp.com", "Lata", "+919000020011"),
    RoleLogin("Company Secretary", "company.secretary@demo-erp.com", "Shalini", "+919000020012"),
    RoleLogin("CS Associate", "cs.associate@demo-erp.com", "Tarun", "+919000020013"),
    RoleLogin("CS Trainee", "cs.trainee@demo-erp.com", "Isha", "+919000020014"),
    RoleLogin("Compliance Reviewer", "compliance.reviewer@demo-erp.com", "Mohan", "+919000020015"),
    RoleLogin("Viewer", "viewer@demo-erp.com", "Divya", "+919000020016"),
)

# The practice roles (roles.json kind "practice"): one-role logins in Verma & Co Demo, password
# Demo@12345, made by scripts/seed_practice_levels_demo.py with clients assigned to them.
PRACTICE_ROLE_LOGINS: dict[str, str] = {
    "Practice Manager": "manager@verma.example.com",
    "Practice Staff": "staff@verma.example.com",
    "Practice Article": "article@verma.example.com",
}

# Every other demo login, by the seed that makes it. Numbers run in blocks of 10000 per seed.
DEMO_MOBILES: dict[str, str] = {
    # scripts/seed_demo.py + scripts/seed_access_demo.py: Mango Appliances Demo, Demo!Pass123
    "manager@demo-erp.com": "+919000010001",
    "books@demo-erp.com": "+919000010002",
    "sales@demo-erp.com": "+919000010003",
    "store@demo-erp.com": "+919000010004",
    "production@demo-erp.com": "+919000010005",
    "owner@demo-erp.com": "+919000010006",
    "floor@demo-erp.com": "+919000010007",
    "auditor@demo-erp.com": "+919000010008",
    "rep@demo-erp.com": "+919000010009",
    # scripts/seed_secretarial_demo.py + seed_secretarial_practice.py: Demo!Pass123
    "cs@optireachsecretarial.com": "+919000030001",
    "partner@optireachsecretarial.com": "+919000030002",
    "associate@optireachsecretarial.com": "+919000030003",
    "owner@mangoappliances.com": "+919000030004",
    "owner@riverdalefoods.in": "+919000030005",
    "owner@kestrelcomponents.in": "+919000030006",
    "owner@sunrisetextiles.in": "+919000030007",
    # scripts/seed_advisor_demo.py (Kapoor: made in the guide's scenario E): Demo@12345
    "partner@mehta.example.com": "+919000040001",
    "article@mehta.example.com": "+919000040002",
    "partner@shah.example.com": "+919000040003",
    "partner@iyer.example.com": "+919000040004",
    "owner@bharatretail.example.com": "+919000040005",
    "accounts@bharatretail.example.com": "+919000040006",
    "owner@coastalstores.example.com": "+919000040007",
    "owner@deccanfoods.example.com": "+919000040008",
    "ca@kapoor.example.com": "+919000040009",
    "founder@newshop.example.com": "+919000040010",  # made in the guide's scenario G
    # scripts/seed_practice_levels_demo.py: Verma & Co Demo, Demo@12345
    "partner@verma.example.com": "+919000050001",
    "manager@verma.example.com": "+919000050002",
    "staff@verma.example.com": "+919000050003",
    "article@verma.example.com": "+919000050004",
    "owner@rosebakery.example.com": "+919000050005",
    # scripts/seed_showcase.py: OptiReach Demo Pvt Ltd, Demo@12345
    "demo@optireach.in": "+919000060001",
}


def all_mobiles() -> dict[str, str]:
    """email -> number, for every demo login this script numbers."""
    return {**{r.email: r.mobile for r in ROLE_LOGINS}, **DEMO_MOBILES}


def display(number: str) -> str:
    """+919000010001 -> +91 90000 10001, as docs/DEMO_ACCOUNTS.md writes it."""
    return f"{number[:3]} {number[3:8]} {number[8:]}" if number.startswith("+91") and len(number) == 13 else number


async def seed_role_logins(db, company) -> None:  # noqa: ANN001
    from sqlalchemy import delete, func, select  # noqa: PLC0415

    from app.core.security import hash_password  # noqa: PLC0415
    from app.models.core import MemberDocumentScope, Role, User, UserRole  # noqa: PLC0415

    known = set((await db.scalars(select(Role.name).where(Role.name.in_([r.role for r in ROLE_LOGINS])))).all())
    now = datetime.now(UTC)
    hashed = hash_password(PASSWORD)
    for r in ROLE_LOGINS:
        if r.role not in known:
            print(f"  skipped {r.email}: no role {r.role!r} on this database (run scripts.seed)")
            continue
        user = await db.scalar(select(User).where(func.lower(User.email) == r.email))
        if user is None:
            user = User(email=r.email, first_name=r.first_name, last_name=r.role, hashed_password=hashed)
            db.add(user)
            await db.flush()
        else:
            user.first_name, user.last_name = r.first_name, r.role
            user.hashed_password = hashed
            user.is_active = True
        user.default_company_id = company.id
        user.must_change_password = False
        user.email_verified_at = user.email_verified_at or now
        await db.execute(delete(UserRole).where(UserRole.user_id == user.id, UserRole.company_id == company.id))
        db.add(UserRole(user_id=user.id, role=r.role, company_id=company.id))
        await db.execute(delete(MemberDocumentScope).where(
            MemberDocumentScope.company_id == company.id, MemberDocumentScope.user_id == user.id))
        print(f"  {r.role:<22} {r.email:<36} {display(r.mobile)}")


async def apply_mobiles(db) -> None:  # noqa: ANN001
    from sqlalchemy import func, select  # noqa: PLC0415

    from app.models.core import User  # noqa: PLC0415
    from app.services import otp  # noqa: PLC0415

    now = datetime.now(UTC)
    missing: list[str] = []
    for email, number in all_mobiles().items():
        user = await db.scalar(select(User).where(func.lower(User.email) == email))
        if user is None:
            missing.append(email)
            continue
        holder = await db.scalar(select(User.email).where(
            User.mobile == number, User.id != user.id, User.mobile_verified_at.is_not(None)))
        if holder is not None:
            # Only the person holding a phone may take a confirmed number; never take it from someone.
            print(f"  skipped {email}: {display(number)} is confirmed on {holder}")
            continue
        if user.mobile != number or user.mobile_verified_at is None:
            user.mobile = number
            user.mobile_verified_at = now
            user.mobile_verified_via = otp.SIMULATED
        print(f"  {email:<40} {display(number)}")
    if missing:
        print(f"  not on this database yet (run their seed, then this again): {', '.join(missing)}")
    if otp.channel() != otp.SIMULATED:
        print("  note: codes are not simulated here (OTP_DELIVERY), so these numbers cannot sign in.")


async def main() -> None:
    from sqlalchemy import select  # noqa: PLC0415

    from app.core.database import async_session_factory, set_company_context  # noqa: PLC0415
    from app.core.production_guard import refuse_demo_seed  # noqa: PLC0415
    from app.models.core import Company  # noqa: PLC0415

    refuse_demo_seed("seed_demo_accounts")
    async with async_session_factory() as db:
        company = await db.scalar(select(Company).where(Company.company_name == COMPANY))
        if company is None:
            sys.exit(f"{COMPANY} not found: run `python -m scripts.seed_demo` first")
        await set_company_context(db, company.id)
        print(f"One login per role in {COMPANY} (password {PASSWORD}):")
        await seed_role_logins(db, company)
        print("Mobile numbers (confirmed in simulation; the code shows on screen):")
        await apply_mobiles(db)
        await db.commit()


if __name__ == "__main__":
    asyncio.run(main())
