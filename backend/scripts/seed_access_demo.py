"""Demo logins for docs/ACCESS_MANAGEMENT_DEMO_GUIDE.md, in Mango Appliances Demo.

Each login holds exactly the built-in roles listed below in the demo company, so the guide
can show what one role alone can and cannot do. Idempotent: an existing login is put back to
exactly these roles and this password, and its email is confirmed. Any built-in role Mango has
customised (Phase 3, Setup → Roles) goes back to its default, and only Karan is limited to his own
sales documents (Phase 6). Refuses production.

Usage (from backend/, after ``python -m scripts.seed_demo`` has made the company)::

    python -m scripts.seed_access_demo
"""

from __future__ import annotations

import asyncio
import sys
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import delete, select

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.database import async_session_factory, set_company_context  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.models.core import (  # noqa: E402
    CompanyRoleCustomisation,
    Company,
    MemberDocumentScope,
    RolePermission,
    SystemSetting,
    User,
    UserRole,
)

COMPANY = "Mango Appliances Demo"
PASSWORD = "Demo!Pass123"

# email, first name, last name, roles in the demo company
LOGINS: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    ("store@demo-erp.com", "Suresh", "Store keeper", ("Stock User",)),
    ("production@demo-erp.com", "Priya", "Production", ("Manufacturing Manager",)),
    # Phase 1: the Team grid needs an owner of Mango; the two roles migration 0130 added.
    ("owner@demo-erp.com", "Meera", "Owner", ("System Manager",)),
    ("floor@demo-erp.com", "Ravi", "Shop floor", ("Manufacturing User",)),
    ("auditor@demo-erp.com", "Neha", "Auditor", ("Viewer",)),
    # Phase 6: a sales executive who sees only the sales documents he raised.
    ("rep@demo-erp.com", "Karan", "Sales rep", ("Sales User",)),
)
# email -> areas where they see only their own documents (everyone else in Mango: none)
OWN_DOCUMENTS = {"rep@demo-erp.com": ("selling",)}


async def main() -> None:
    from app.core.production_guard import refuse_demo_seed  # noqa: PLC0415

    refuse_demo_seed("seed_access_demo")
    async with async_session_factory() as db:
        company = await db.scalar(select(Company).where(Company.company_name == COMPANY))
        if company is None:
            sys.exit(f"{COMPANY} not found: run `python -m scripts.seed_demo` first")
        await set_company_context(db, company.id)
        # Mango is the demo *business*. A practice_profile left on it by the 2026-11-20 practice
        # POC made every Mango login land on Practice; an explicit organisation type wins over
        # that (services/organisation.org_type) and is only added when none is set.
        has_type = await db.scalar(select(SystemSetting.id).where(
            SystemSetting.company_id == company.id, SystemSetting.key == "organisation_profile"))
        if has_type is None:
            db.add(SystemSetting(company_id=company.id, key="organisation_profile", value={"org_type": "business"}))
            print(f"{COMPANY}: organisation type set to business")
        now = datetime.now(UTC)
        scoped: list = []
        for email, first, last, roles in LOGINS:
            user = await db.scalar(select(User).where(User.email == email))
            if user is None:
                user = User(email=email, first_name=first, last_name=last, hashed_password=hash_password(PASSWORD),
                            default_company_id=company.id)
                db.add(user)
                await db.flush()
            else:
                user.hashed_password = hash_password(PASSWORD)
                user.is_active = True
            user.must_change_password = False
            user.email_verified_at = user.email_verified_at or now
            await db.execute(delete(UserRole).where(UserRole.user_id == user.id, UserRole.company_id == company.id))
            for role in roles:
                db.add(UserRole(user_id=user.id, role=role, company_id=company.id))
            print(f"{email} ({PASSWORD}): {', '.join(roles)}")
            for area in OWN_DOCUMENTS.get(email, ()):
                scoped.append((user.id, area))
        # Phase 3 scenarios customise roles; put them back, as Reset to default would.
        customised = (await db.scalars(select(CompanyRoleCustomisation.role).where(
            CompanyRoleCustomisation.company_id == company.id))).all()
        if customised:
            await db.execute(delete(RolePermission).where(RolePermission.company_id == company.id,
                                                          RolePermission.role.in_(customised)))
            await db.execute(delete(CompanyRoleCustomisation).where(CompanyRoleCustomisation.company_id == company.id))
            print(f"{COMPANY}: back to the default: {', '.join(sorted(customised))}")
        # Phase 6: only the people in OWN_DOCUMENTS are limited to their own documents.
        await db.execute(delete(MemberDocumentScope).where(MemberDocumentScope.company_id == company.id))
        for user_id, area in scoped:
            db.add(MemberDocumentScope(company_id=company.id, user_id=user_id, area=area))
            print(f"  own documents only: {area}")
        await db.commit()


if __name__ == "__main__":
    asyncio.run(main())
