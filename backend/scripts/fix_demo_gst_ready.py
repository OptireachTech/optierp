"""Make the demo companies' existing documents GST-ready, so the GST pre-filing check is clean.

Demo data only: this edits issued documents, which a real business must never do. It
refuses any company not named in DEMO_COMPANIES, and refuses to run in production.

What it does, per company (idempotent: a second run finds nothing left to change):

1. Renumbers sales invoices and credit notes still on the old 19-character series
   (``ACC-SINV-2026-00001``) onto the company's GST series (``SINV/26-27/00001``), in posting
   date order, taking each number from the live counter. Every stored copy of the number
   moves with it: GL entries (voucher number + remarks), payment references, payment-request
   messages. GL entries are append-only, so their immutability trigger is switched off for
   this one transaction and switched back on before it commits. Amounts never change.
2. Copies the item's HSN/SAC onto submitted lines that have none, and gives free-text goods
   lines with no unit the unit ``Nos``.
3. Gives the packaging supplier that bills GST (Wonka Packaging / Crestline Packaging) a
   GSTIN, and registered suppliers' bills a bill number where it is missing.
4. Makes the company's identifiers agree: the GSTIN carries the company's own PAN (a GSTIN is
   state code + PAN + entity number + Z + check character), and the income-tax registration
   uses the same PAN and TAN the TDS returns print.
5. Deletes draft sales invoices made for test customers ("Test Customer…", left by automated
   tests), then submits the remaining draft sales and purchase invoices.
6. Removes the test customers and suppliers themselves ("Test Customer…", "TestCustomer-…",
   "Test Supplier…"), which clutter every party list; one still referenced anywhere is
   disabled instead.

Usage (from backend/; needs MIGRATIONS_DATABASE_URL, the table-owner role):

    python -m scripts.fix_demo_gst_ready                 # dry run: prints what would change
    python -m scripts.fix_demo_gst_ready --apply
    python -m scripts.fix_demo_gst_ready --apply --company "Mango Appliances Demo"
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("SCHEDULER_ENABLED", "false")

from sqlalchemy import select, text  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.database import async_session_factory, set_company_context  # noqa: E402
from app.core.gst_states import gstin_check_char  # noqa: E402
from app.core.naming import get_next_name  # noqa: E402
from app.core.security import CurrentUser  # noqa: E402
from app.models.core import User  # noqa: E402
from app.services.gst_settings import get_gst_settings  # noqa: E402

DEMO_COMPANIES = ("Mango Appliances Demo", "OptiReach Demo Pvt Ltd")
OLD_SERIES = "ACC-SINV-%"
# suppliers that bill GST but were seeded without a GSTIN → their GSTIN (first 14 characters)
GST_BILLING_SUPPLIERS = {"Wonka Packaging": "27AABCW4417K1Z", "Crestline Packaging": "27AABCC5512P1Z"}
# each demo company's PAN and TAN (the GSTIN is rebuilt around the PAN)
DEMO_IDENTITY = {"Mango Appliances Demo": ("AABCM1234C", "MUMM12345A"),
                 "OptiReach Demo Pvt Ltd": ("AABCT3921C", "MUMT39214C")}


async def _ctx(db: AsyncSession, company_id) -> None:
    await db.execute(text("select set_config('app.company_id', :c, true)"), {"c": str(company_id)})


async def _identity(db: AsyncSession, cid, company: str) -> list[str]:
    pan, tan = DEMO_IDENTITY[company]
    row = (await db.execute(text("select tax_id, pan, tan from companies where id=:c"), {"c": cid})).one()
    base = (row.tax_id or "27")[:2] + pan + "1Z"
    gstin = base + gstin_check_char(base)
    out = []
    if (row.tax_id, row.pan, row.tan) != (gstin, pan, tan):
        await db.execute(text("update companies set tax_id=:g, pan=:p, tan=:t where id=:c"),
                         {"g": gstin, "p": pan, "t": tan, "c": cid})
        out.append(f"company GSTIN {row.tax_id} -> {gstin}, PAN {row.pan} -> {pan}, TAN {row.tan} -> {tan}")
    r = await db.execute(
        text("update tax_registrations set pan=:p, tan=:t where company_id=:c "
             "and (pan is distinct from :p or tan is distinct from :t)"),
        {"p": pan, "t": tan, "c": cid},
    )
    if r.rowcount:
        out.append(f"income-tax registration PAN/TAN -> {pan} / {tan}")
    return out


TEST_PARTIES = (("customers", "customer_name", ("Test Customer%", "TestCustomer%")),
                ("suppliers", "supplier_name", ("Test Supplier%",)))


async def _test_parties(db: AsyncSession, cid) -> list[str]:
    out = []
    for table, col, patterns in TEST_PARTIES:
        rows = (await db.execute(
            text(f"select id, {col} from {table} where company_id=:c and disabled is not true and ("  # noqa: S608
                 + " or ".join(f"{col} like :p{i}" for i in range(len(patterns))) + ")"),
            {"c": cid, **{f"p{i}": p for i, p in enumerate(patterns)}},
        )).all()
        for pid, name in rows:
            try:
                async with db.begin_nested():
                    await db.execute(text(f"delete from {table} where id=:i"), {"i": pid})  # noqa: S608
                out.append(f"test party {name}: deleted")
            except Exception:  # noqa: BLE001 — still referenced: hide it instead
                await db.execute(text(f"update {table} set disabled=true where id=:i"), {"i": pid})  # noqa: S608
                out.append(f"test party {name}: disabled (still referenced)")
    return out


async def _delete_test_drafts(db: AsyncSession, cid) -> list[str]:
    """Draft sales invoices for test customers: never issued, no ledger entries."""
    rows = (await db.execute(text(
        "delete from sales_invoices si using customers c where si.customer_id=c.id and si.company_id=:c "
        "and si.docstatus=0 and (c.customer_name like 'Test Customer%' or c.customer_name like 'TestCustomer%') "
        "and not exists (select 1 from payment_requests pr where pr.reference_invoice_id=si.id) "
        "returning si.name"), {"c": cid})).scalars().all()
    return list(rows)


async def _renumber(db: AsyncSession, cid, apply: bool) -> dict[str, str]:
    rows = (await db.execute(text(
        "select id, name, posting_date from sales_invoices where company_id=:c and name like :p "
        "order by posting_date, name"), {"c": cid, "p": OLD_SERIES})).all()
    if not rows:
        return {}
    series = (await get_gst_settings(db, cid)).sales_invoice_series
    mapping: dict[str, str] = {}
    if apply:
        await db.execute(text("alter table gl_entries disable trigger trg_gl_entry_immutable"))
    for inv_id, old, posting in rows:
        if not apply:
            mapping[old] = f"(next {series} number for {posting})"
            continue
        new = await get_next_name(db, series, cid, on_date=posting)
        mapping[old] = new
        p = {"c": cid, "id": inv_id, "old": old, "new": new, "like": f"%{old}%"}
        await db.execute(text("update sales_invoices set name=:new where id=:id"), p)
        await db.execute(text("update gl_entries set voucher_no=:new where company_id=:c "
                              "and voucher_type='Sales Invoice' and voucher_id=:id"), p)
        await db.execute(text("update gl_entries set remarks=replace(remarks, :old, :new) "
                              "where company_id=:c and remarks like :like"), p)
        await db.execute(text("update payment_entry_references set reference_name=:new "
                              "where reference_doctype='Sales Invoice' and reference_id=:id"), p)
        await db.execute(text("update payment_requests set message=replace(message, :old, :new) "
                              "where company_id=:c and message like :like"), p)
    if apply:
        await db.execute(text("alter table gl_entries enable trigger trg_gl_entry_immutable"))
    return mapping


async def _lines_and_parties(db: AsyncSession, cid) -> dict[str, int]:
    counts: dict[str, int] = {}
    stmts = {
        # the item's HSN/SAC onto lines that have none
        "lines given the item's HSN/SAC": (
            "update sales_invoice_items sii set hsn_sac_code=i.hsn_sac_code from items i, sales_invoices si "
            "where sii.item_id=i.id and sii.invoice_id=si.id and si.company_id=:c "
            "and coalesce(sii.hsn_sac_code,'')='' and coalesce(i.hsn_sac_code,'')<>''"),
        # free-text goods lines (no item, so no item unit) get a unit
        "sales lines given unit Nos": (
            "update sales_invoice_items sii set uom='Nos' from sales_invoices si "
            "where sii.invoice_id=si.id and si.company_id=:c and coalesce(sii.uom,'')='' "
            "and sii.item_id is null and coalesce(sii.hsn_sac_code,'') not like '99%'"),
        "purchase lines given unit Nos": (
            "update purchase_invoice_items pii set uom='Nos' from purchase_invoices pi "
            "where pii.invoice_id=pi.id and pi.company_id=:c and coalesce(pii.uom,'')='' "
            "and pii.item_id is null and coalesce(pii.hsn_sac_code,'') not like '99%'"),
        # registered suppliers' submitted bills without the supplier's bill number
        "bills given a bill number": (
            "update purchase_invoices pi set bill_no='SB/' || to_char(pi.posting_date,'YYMMDD') || '/' "
            "|| right(pi.name, 3) from suppliers s where pi.supplier_id=s.id and pi.company_id=:c "
            "and pi.docstatus=1 and coalesce(pi.bill_no,'')='' and coalesce(s.tax_id,'')<>''"),
    }
    p = {"c": cid}
    counts["suppliers given a GSTIN"] = 0
    for name, body in GST_BILLING_SUPPLIERS.items():
        counts["suppliers given a GSTIN"] += (await db.execute(text(
            "update suppliers set tax_id=:g where company_id=:c and supplier_name=:n and coalesce(tax_id,'')=''"),
            {"c": cid, "n": name, "g": body + gstin_check_char(body)})).rowcount
    for label, sql in stmts.items():
        # on a dry run the caller rolls these back: the row counts say what would change
        counts[label] = (await db.execute(text(sql), p)).rowcount
    return counts


async def _submit_drafts(company_id: uuid.UUID, apply: bool) -> list[str]:
    from app.services import purchase_invoice as pi_service
    from app.services import sales_invoice as si_service

    done: list[str] = []
    async with async_session_factory() as db:
        await set_company_context(db, company_id)
        user = await db.scalar(select(User).where(User.email == "owner@demo-erp.com")) or await db.scalar(
            select(User).where(User.email == "admin@example.com"))
        actor = CurrentUser({"sub": str(user.id), "email": user.email, "company_id": str(company_id),
                             "roles": ["System Manager", "Accounts Manager"]})
        drafts = (await db.execute(text(
            "select 'Sales Invoice', id, name from sales_invoices where company_id=:c and docstatus=0 "
            "union all select 'Purchase Invoice', id, name from purchase_invoices where company_id=:c "
            "and docstatus=0 order by 1, 3"), {"c": company_id})).all()
        for doctype, doc_id, name in drafts:
            if not apply:
                done.append(f"{doctype} {name}: would submit")
                continue
            try:
                if doctype == "Sales Invoice":
                    await si_service.submit_sales_invoice(db, doc_id, actor)
                else:
                    await pi_service.submit_purchase_invoice(db, doc_id, actor)
                await db.commit()
                done.append(f"{doctype} {name}: submitted")
            except Exception as exc:  # noqa: BLE001 — report and carry on with the others
                await db.rollback()
                await set_company_context(db, company_id)
                done.append(f"{doctype} {name}: NOT submitted ({str(exc).splitlines()[0][:160]})")
    return done


async def main() -> int:
    from app.core.production_guard import refuse_demo_seed  # noqa: PLC0415

    refuse_demo_seed("fix_demo_gst_ready")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="make the changes (default: dry run)")
    ap.add_argument("--company", action="append", help="limit to this demo company (repeatable)")
    ap.add_argument("--mapping-out", help="write the old → new invoice numbers to this JSON file")
    args = ap.parse_args()
    companies = args.company or list(DEMO_COMPANIES)
    if bad := [c for c in companies if c not in DEMO_COMPANIES]:
        sys.exit(f"Not a demo company: {', '.join(bad)} (allowed: {', '.join(DEMO_COMPANIES)})")

    settings = get_settings()
    engine = create_async_engine(settings.migrations_database_url or settings.database_url)
    all_maps: dict[str, dict[str, str]] = {}
    for company in companies:
        async with AsyncSession(engine) as db:
            cid = (await db.execute(text("select id from companies where company_name=:n"), {"n": company})).scalar()
            if cid is None:
                print(f"== {company}: not in this database, skipped")
                continue
            await _ctx(db, cid)
            deleted = await _delete_test_drafts(db, cid)
            mapping = await _renumber(db, cid, args.apply)
            counts = await _lines_and_parties(db, cid)
            identity = await _identity(db, cid, company)
            identity += await _test_parties(db, cid)
            if args.apply:
                await db.commit()
            else:
                await db.rollback()
        print(f"== {company}: {len(mapping)} invoice numbers {'changed' if args.apply else 'to change'}")
        for name in deleted:
            print(f"   test draft {name}: {'deleted' if args.apply else 'would delete'}")
        for old, new in mapping.items():
            print(f"   {old} -> {new}")
        for label, n in counts.items():
            print(f"   {label}: {n}")
        for line in identity:
            print(f"   {line}{'' if args.apply else ' (would change)'}")
        for line in await _submit_drafts(cid, args.apply):
            print(f"   {line}")
        all_maps[company] = mapping
    await engine.dispose()
    if args.mapping_out and args.apply:
        Path(args.mapping_out).write_text(json.dumps(all_maps, indent=1), encoding="utf-8")
    print("applied" if args.apply else "dry run — nothing changed (use --apply)")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
