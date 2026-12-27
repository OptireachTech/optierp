"""GST and TDS returns, and the "this return is filed" mark (docs/REMINDERS_AND_NOTIFICATIONS_PLAN.md §8.8).

GST and TDS returns are filed on government portals, so the server only knows one is done when
someone marks it filed. An obligation has a stable key, used as the notification's record and by the
statutory calendar:

* ``GSTR1:2026-11`` / ``GSTR3B:2026-11`` — the return for the period November 2026 (monthly filers);
* ``TDSRET:2026-Q3`` — the quarterly TDS return for Oct–Dec of FY 2026-27;
* ``TDSPAY:2026-11`` — TDS deducted in November 2026, to deposit (resolved by the challan, not a mark).

Quarterly (QRMP) GST filers and government due-date extensions are phase 2: the calendar assumes
monthly filing, as the statutory calendar report already says.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, PermissionDeniedError, ValidationError
from app.core.permissions import has_permission
from app.core.security import CurrentUser
from app.models.reminders import StatutoryFilingMark
from app.services.audit import log_audit

_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December")
_TDS_QUARTERS = {1: ("Q1", (4, 6), (7, 31)), 2: ("Q2", (7, 9), (10, 31)), 3: ("Q3", (10, 12), (1, 31)),
                 4: ("Q4", (1, 3), (5, 31))}

GST_FORMS = {"GSTR1": ("GSTR-1", 11), "GSTR3B": ("GSTR-3B", 20)}
_KEY = re.compile(r"^(GSTR1|GSTR3B):(\d{4})-(\d{2})$|^TDSRET:(\d{4})-Q([1-4])$")


@dataclass(frozen=True)
class Obligation:
    key: str
    kind: str  # gst | tds
    form: str
    period_label: str
    due_on: date

    @property
    def what(self) -> str:
        return f"{self.form} for {self.period_label}"


def _next_month(d: date) -> date:
    return date(d.year + (d.month == 12), d.month % 12 + 1, 1)


def _month_start(d: date) -> date:
    return d.replace(day=1)


def gst_obligation(form_key: str, period: date) -> Obligation:
    form, day = GST_FORMS[form_key]
    nxt = _next_month(period)
    return Obligation(f"{form_key}:{period:%Y-%m}", "gst", form, f"{_MONTHS[period.month - 1]} {period.year}",
                      date(nxt.year, nxt.month, day))


def tds_return_obligation(fy_start_year: int, quarter: int) -> Obligation:
    label, _months, (due_month, due_day) = _TDS_QUARTERS[quarter]
    due_year = fy_start_year + (1 if quarter >= 3 else 0)
    form = "TDS return (24Q / 26Q)"
    return Obligation(f"TDSRET:{fy_start_year}-Q{quarter}", "tds", form,
                      f"{label} FY {fy_start_year}-{(fy_start_year + 1) % 100:02d}", date(due_year, due_month, due_day))


def parse(key: str) -> Obligation | None:
    match = _KEY.match(key or "")
    if not match:
        return None
    if match.group(1):
        return gst_obligation(match.group(1), date(int(match.group(2)), int(match.group(3)), 1))
    return tds_return_obligation(int(match.group(4)), int(match.group(5)))


def gst_obligations(lo: date, hi: date, *, not_before: date | None = None) -> list[Obligation]:
    """Every monthly GSTR-1 and GSTR-3B whose due date falls in [lo, hi], for periods from ``not_before``."""
    out: list[Obligation] = []
    period = _month_start(date(lo.year - 1, lo.month, 1))
    while period <= hi:
        if not_before is None or period >= _month_start(not_before):
            for form_key in GST_FORMS:
                ob = gst_obligation(form_key, period)
                if lo <= ob.due_on <= hi:
                    out.append(ob)
        period = _next_month(period)
    return out


def tds_return_obligations(lo: date, hi: date, *, not_before: date | None = None) -> list[Obligation]:
    out: list[Obligation] = []
    for fy in range(lo.year - 2, hi.year + 1):
        for quarter in (1, 2, 3, 4):
            ob = tds_return_obligation(fy, quarter)
            _label, (m1, m2), _due = _TDS_QUARTERS[quarter]
            period_end_year = fy + (1 if quarter == 4 else 0)
            period_end = date(period_end_year, m2, 28)
            if not_before is not None and period_end < _month_start(not_before):
                continue
            if lo <= ob.due_on <= hi:
                out.append(ob)
    return out


async def marks(db: AsyncSession, company_id: uuid.UUID, keys: list[str] | None = None) -> dict[str, StatutoryFilingMark]:
    stmt = select(StatutoryFilingMark).where(StatutoryFilingMark.company_id == company_id)
    if keys is not None:
        if not keys:
            return {}
        stmt = stmt.where(StatutoryFilingMark.obligation_key.in_(keys))
    return {m.obligation_key: m for m in (await db.execute(stmt)).scalars()}


async def can_mark(db: AsyncSession, user: CurrentUser, ob: Obligation) -> bool:
    doctype = "GST Return" if ob.kind == "gst" else "TDS Return"
    for action in ("submit", "write"):
        if await has_permission(db, user, doctype, action):
            return True
    return False


async def mark_filed(
    db: AsyncSession, user: CurrentUser, key: str, *, filed_on: date, reference: str | None
) -> StatutoryFilingMark:
    """Mark a return filed, and resolve its reminders for everyone at once (§8.3)."""
    from app.services.reminders.engine import resolve_record  # noqa: PLC0415

    assert user.company_id is not None
    ob = parse(key)
    if ob is None:
        raise ValidationError("Unknown return. Use a key like GSTR3B:2026-11 or TDSRET:2026-Q3", field="obligation_key")
    if not await can_mark(db, user, ob):
        raise PermissionDeniedError(f"Marking a {ob.form} filed needs permission to submit {('GST' if ob.kind == 'gst' else 'TDS')} returns")
    if filed_on > date.today():
        raise ValidationError("The filing date cannot be in the future", field="filed_on")
    reference = (reference or "").strip()[:80] or None
    row = (await marks(db, user.company_id, [key])).get(key)
    if row is None:
        row = StatutoryFilingMark(company_id=user.company_id, obligation_key=key, filed_on=filed_on,
                                  reference=reference, owner=user.id, modified_by=user.id)
        db.add(row)
    else:
        row.filed_on, row.reference, row.modified_by = filed_on, reference, user.id
    await db.flush()
    await log_audit(db, doctype="Statutory Filing Mark", document_id=row.id, action="SUBMIT", user_id=user.id,
                    company_id=user.company_id,
                    data_after={"obligation_key": key, "filed_on": filed_on.isoformat(), "reference": reference})
    await resolve_record(db, user.company_id, key, f"Marked filed on {filed_on:%d %b %Y}")
    await db.commit()
    return row


async def unmark(db: AsyncSession, user: CurrentUser, mark_id: uuid.UUID) -> None:
    assert user.company_id is not None
    row = await db.get(StatutoryFilingMark, mark_id)
    if row is None or row.company_id != user.company_id:
        raise NotFoundError("Filing mark not found")
    ob = parse(row.obligation_key)
    if ob is None or not await can_mark(db, user, ob):
        raise PermissionDeniedError("You cannot change this filing mark")
    await log_audit(db, doctype="Statutory Filing Mark", document_id=row.id, action="DELETE", user_id=user.id,
                    company_id=user.company_id, data_before={"obligation_key": row.obligation_key})
    await db.delete(row)
    await db.commit()


async def applies(db: AsyncSession, company_id: uuid.UUID) -> tuple[bool, bool]:
    """(GST returns, TDS returns) for this company: GST needs a GSTIN and not composition; TDS a TAN."""
    from app.models.core import Company  # noqa: PLC0415
    from app.services import gst_settings  # noqa: PLC0415

    company = await db.get(Company, company_id)
    if company is None:
        return False, False
    gst = bool((company.tax_id or "").strip())
    if gst:
        try:
            gst = not await gst_settings.is_composition(db, company_id)
        except Exception:  # noqa: BLE001
            gst = True
    return gst, bool((getattr(company, "tan", None) or "").strip())


async def returns_overview(db: AsyncSession, company_id: uuid.UUID, today: date) -> list[dict]:
    """Returns due from 90 days back to 45 days ahead, with their filed marks (the web's "Returns
    filed" panel and the mark-filed action). Only the returns this company files."""
    from datetime import timedelta  # noqa: PLC0415

    gst, tds = await applies(db, company_id)
    lo, hi = today - timedelta(days=90), today + timedelta(days=45)
    obligations = (gst_obligations(lo, hi) if gst else []) + (tds_return_obligations(lo, hi) if tds else [])
    done = await marks(db, company_id, [o.key for o in obligations])
    out = []
    for ob in sorted(obligations, key=lambda o: (o.due_on, o.key)):
        mark = done.get(ob.key)
        out.append({
            "obligation_key": ob.key, "kind": ob.kind, "form": ob.form, "period": ob.period_label,
            "due_on": ob.due_on, "days_left": (ob.due_on - today).days,
            "filed": mark is not None, "mark_id": mark.id if mark else None,
            "filed_on": mark.filed_on if mark else None, "reference": mark.reference if mark else None,
        })
    return out
