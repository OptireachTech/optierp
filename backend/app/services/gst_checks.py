"""GST pre-filing checks — find what the GST portal would reject, or what would make a return
wrong, in a period's documents *before* the user files.

Each check looks at the same documents the returns are built from (``gst_returns._load_docs``
for sales, submitted purchase invoices for ITC) and names the documents to fix. Severity:

* **error** — the portal rejects the upload, or the return would report the wrong tax.
* **warning** — likely wrong or incomplete; review before filing.

A check that finds nothing is listed under ``passed`` so the user sees what was verified.
"""

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.gst_states import GST_STATE_CODES, gstin_problem, state_code_of
from app.models.accounts import Account, PurchaseInvoice, SalesInvoice
from app.models.core import Company, HsnCode
from app.models.selling import Address
from app.schemas.compliance import GstCheck, GstCheckDoc, GstCheckReport
from app.services import gst_returns
from app.services.gst_returns import VALID_RATES, _q
from app.services.gst_settings import is_composition
from app.services.gst_uqc import is_service, uqc_for

ZERO = Decimal("0")
TAX_TOLERANCE = Decimal("1")  # ₹1: rounding noise, not a wrong rate
MAX_DOCS = 100  # documents listed per check (the count is always the full number)

# Rule 46: an invoice / note number is at most 16 characters of letters, digits, '-' and '/'.
DOC_NUMBER_MAX = 16
_DOC_NUMBER_CHARS = re.compile(r"^[A-Za-z0-9/\-]+$")


@dataclass
class _Check:
    code: str
    severity: str
    title: str
    why: str
    fix: str
    docs: list[GstCheckDoc] = field(default_factory=list)
    _seen: set = field(default_factory=set)

    def add(self, doc_type: str, id_, name: str, detail: str | None = None) -> None:
        key = (doc_type, id_ or name)
        if key in self._seen:
            return
        self._seen.add(key)
        self.docs.append(GstCheckDoc(doc_type=doc_type, id=id_, name=name, detail=detail))


def _checks() -> dict[str, _Check]:
    """Every check, in the order the user should work through them (errors first)."""
    defs = [
        _Check(
            "COMPANY_GSTIN", "error", "Your company's GSTIN",
            "The return is filed under this GSTIN, and the IGST / CGST+SGST split is decided from "
            "its state code. A wrong GSTIN means a wrong or rejected return.",
            "Correct the GSTIN (Tax ID) on the company.",
        ),
        _Check(
            "COMPANY_PAN", "warning", "Company PAN and GSTIN disagree",
            "Characters 3 to 12 of a GSTIN are the holder's PAN. If the company's PAN is different, "
            "one of them is wrong, and TDS returns, Form 16A and the income-tax return will not match "
            "the GST returns.",
            "Check the PAN and the GSTIN (Tax ID) on the company, and correct the wrong one.",
        ),
        _Check(
            "DOC_NUMBER", "error", "Invoice and note numbers the GST portal won't accept",
            "GST rules allow at most 16 characters (letters, digits, '-' and '/') in an invoice or "
            "credit-note number. The portal rejects longer numbers in GSTR-1 and the e-invoice IRP.",
            "Set a GST-ready series under GST Settings → Invoice numbering (the default gives "
            "SINV/26-27/00001); new invoices then use it. Numbers already issued cannot be "
            "renamed — ask your CA how to report them.",
        ),
        _Check(
            "CUSTOMER_GSTIN", "error", "Customers with an invalid GSTIN",
            "An invalid GSTIN is reported as a sale to an unregistered person (B2C), so your "
            "customer cannot claim the input tax credit — or the portal rejects the B2B row.",
            "Correct the GSTIN (Tax ID) on the customer. Leave it empty if they are not registered.",
        ),
        _Check(
            "MISSING_HSN", "error", "Lines without an HSN / SAC code",
            "Every line must be reported in the HSN summary (Table 12) with its code, and the GST "
            "rate is taken from it.",
            "Set the HSN / SAC code on the item (or on the invoice line).",
        ),
        _Check(
            "HSN_FORMAT", "error", "HSN / SAC codes that are not 4–8 digits",
            "The portal only accepts HSN / SAC codes of 4, 6 or 8 digits from its HSN list.",
            "Correct the code on the item or invoice line.",
        ),
        _Check(
            "WRONG_TAX_TYPE", "error", "IGST vs CGST+SGST doesn't match the place of supply",
            "An inter-state supply must carry IGST, an intra-state supply CGST+SGST (and SEZ / "
            "export only IGST). Tax paid under the wrong head has to be paid again under the right one.",
            "Check the customer's GSTIN / place of supply on the invoice; cancel and re-issue it "
            "with the right tax.",
        ),
        _Check(
            "INVALID_RATE", "error", "Lines at a rate that is not a GST rate",
            "The portal only accepts the notified rates (0, 0.1, 0.25, 1, 1.5, 3, 5, 6, 7.5, 12, 18, "
            "28, 40%).",
            "Check the item's tax template / HSN rate and the tax rows on the invoice.",
        ),
        _Check(
            "TAX_MISMATCH", "warning", "Tax charged differs from the HSN / item rate",
            "The tax on the invoice is not what the items' GST rates give, so either the invoice "
            "or the item master is wrong. The return reports the tax actually charged.",
            "Check the item's HSN / tax template and the invoice's tax rows.",
        ),
        _Check(
            "HSN_SHORT", "warning", "HSN codes with only 4 digits",
            "Businesses with turnover above ₹5 crore in the last year must use 6-digit HSN codes on "
            "every invoice (4 digits is enough below that, and only on B2B invoices).",
            "If your turnover was above ₹5 crore, use the 6- or 8-digit code on the item.",
        ),
        _Check(
            "HSN_UNKNOWN", "warning", "HSN / SAC codes not in the HSN list",
            "Since May 2025 the portal only accepts codes chosen from its HSN list in Table 12.",
            "Check the code against the HSN list and correct it on the item.",
        ),
        _Check(
            "POS_MISMATCH", "warning", "Place of supply differs from the customer's address",
            "For a customer without a GSTIN the place of supply decides IGST vs CGST+SGST. It "
            "defaults to your own state, so a sale to someone in another state may have been "
            "taxed as intra-state.",
            "Check where the goods were delivered; if it is the customer's state, cancel and "
            "re-issue the invoice with that place of supply.",
        ),
        _Check(
            "UNIT_UNKNOWN", "warning", "Goods with a unit the portal doesn't know",
            "The HSN summary needs a unit quantity code (NOS, KGS, LTR, …); these lines go as OTH "
            "(others), which the portal may question.",
            "Use a standard unit on the item (Nos, Kg, Litre, Box, Pair…) or on the invoice line.",
        ),
        _Check(
            "EXPORT_DETAILS", "warning", "Exports without shipping bill or port",
            "Table 6A asks for the shipping bill number, date and port code; your refund of IGST / "
            "unused ITC depends on them.",
            "Enter the shipping bill and port on the export invoice once you have them.",
        ),
        _Check(
            "CREDIT_NOTE_NO_ORIGINAL", "warning", "Credit notes not linked to an invoice",
            "A credit note must refer to the invoice it reduces; without it we can't tell whether "
            "it belongs in B2C-Large or B2C-Small.",
            "Open the credit note and set the invoice it is against.",
        ),
        _Check(
            "DRAFT_SALES", "warning", "Draft sales invoices dated in this period",
            "Drafts are not in the return. If these sales happened, your outward tax is understated.",
            "Submit them, or delete the ones that are not real.",
        ),
        _Check(
            "DRAFT_PURCHASES", "warning", "Draft purchase invoices dated in this period",
            "Drafts are not in GSTR-3B, so their input tax credit is not claimed.",
            "Submit them, or delete the ones that are not real.",
        ),
        _Check(
            "SUPPLIER_GSTIN", "warning", "Suppliers with an invalid GSTIN",
            "Input tax credit is only available on bills from registered suppliers that appear in "
            "your GSTR-2B; an invalid GSTIN can never be matched.",
            "Correct the GSTIN (Tax ID) on the supplier.",
        ),
        _Check(
            "PURCHASE_NO_BILL_NO", "warning", "Purchase invoices without the supplier's bill number",
            "GSTR-2B lists the supplier's invoice number; without it the bill can't be reconciled, "
            "so its input tax credit is at risk.",
            "Enter the supplier's invoice number (Bill No) on the purchase invoice.",
        ),
        _Check(
            "ITC_UNREGISTERED", "warning", "Input GST booked on bills from unregistered suppliers",
            "An unregistered supplier can't charge GST, so there is no credit to claim (unless the "
            "purchase is under reverse charge).",
            "If the supplier is registered, add its GSTIN. Otherwise cancel the bill and enter it "
            "again: a bill from a supplier with no GSTIN now carries no GST (tick Reverse charge "
            "if it applies, or No GST on this bill for any other GST-free purchase).",
        ),
    ]
    return {c.code: c for c in defs}


async def _unknown_hsn(db: AsyncSession, codes: set[str]) -> set[str]:
    """Codes not in the HSN list. A 4/6-digit heading counts as known when longer codes under
    it are listed. An 8-digit tariff line counts as known when its 6-digit subheading is listed
    (as ``841391`` or padded, ``84139100``): the list doesn't carry every "other" line, and the
    check is there to catch typos, not to second-guess a real subheading. Returns nothing when
    no HSN list is loaded (nothing to compare with); SAC codes (99…) are skipped when the list
    carries no services."""
    if not codes or (await db.execute(select(HsnCode.hsn_code).limit(1))).first() is None:
        return set()
    if (await db.execute(select(HsnCode.hsn_code).where(HsnCode.hsn_code.like("99%")).limit(1))).first() is None:
        codes = {c for c in codes if not is_service(c)}
        if not codes:
            return set()
    parents = {p for c in codes if len(c) == 8 for p in (c[:6], c[:6] + "00")}
    found = set(
        (await db.execute(select(HsnCode.hsn_code).where(HsnCode.hsn_code.in_(codes | parents)))).scalars().all()
    )
    unknown = set()
    for code in codes - found:
        if len(code) == 8 and {code[:6], code[:6] + "00"} & found:
            continue
        prefix = (
            await db.execute(select(HsnCode.hsn_code).where(HsnCode.hsn_code.like(f"{code}%")).limit(1))
        ).first()
        if prefix is None:
            unknown.add(code)
    return unknown


_NAME_TO_CODE = {name.lower(): code for code, name in sorted(GST_STATE_CODES.items())}  # later codes win


def _state_code_from_text(value: str | None) -> str | None:
    """A GST state code from an address state ('27', '27-Maharashtra' or 'Maharashtra')."""
    v = (value or "").strip()
    if v[:2].isdigit():
        return v[:2] if v[:2] in GST_STATE_CODES else None
    return _NAME_TO_CODE.get(v.lower())


async def _customer_states(db: AsyncSession, docs) -> dict:
    """Invoice id → the customer's state code from its shipping / billing address, else any
    address on the customer."""
    ids = {i for d in docs for i in (d.inv.shipping_address_id, d.inv.customer_address_id) if i}
    cust_ids = {d.inv.customer_id for d in docs if d.inv.customer_id}
    by_id: dict = {}
    by_customer: dict = {}
    if ids or cust_ids:
        conds = []
        if ids:
            conds.append(Address.id.in_(ids))
        if cust_ids:
            conds.append(Address.customer_id.in_(cust_ids))
        for aid, cid, state in (
            await db.execute(select(Address.id, Address.customer_id, Address.state).where(or_(*conds)))
        ).all():
            code = _state_code_from_text(state)
            by_id[aid] = code
            if code and cid:
                by_customer.setdefault(cid, code)
    out = {}
    for d in docs:
        inv = d.inv
        out[inv.id] = (
            by_id.get(inv.shipping_address_id) or by_id.get(inv.customer_address_id) or by_customer.get(inv.customer_id)
        )
    return out


def _flag_sale(c: dict[str, _Check], code: str, inv, detail: str | None = None) -> None:
    c[code].add("Sales Invoice", inv.id, inv.name, detail)


def _sales_checks(
    c: dict[str, _Check], docs, company_code: str | None, composition: bool, cust_state: dict
) -> None:
    for d in docs:
        inv = d.inv
        name = inv.name or ""
        if len(name) > DOC_NUMBER_MAX:
            _flag_sale(c, "DOC_NUMBER", inv, f"{len(name)} characters")
        elif not _DOC_NUMBER_CHARS.match(name):
            _flag_sale(c, "DOC_NUMBER", inv, "only letters, digits, '-' and '/' are allowed")

        cust = inv.customer
        raw_gstin = (cust.tax_id or "").strip() if cust else ""
        if raw_gstin:
            problem = gstin_problem(raw_gstin)
            if problem:
                c["CUSTOMER_GSTIN"].add("Customer", cust.id, cust.customer_name, f"{raw_gstin}: {problem}")
        elif d.gst_category != "Export" and cust_state.get(inv.id) and d.pos_code and cust_state[inv.id] != d.pos_code:
            state = GST_STATE_CODES.get(cust_state[inv.id], cust_state[inv.id])
            _flag_sale(c, "POS_MISMATCH", inv, f"customer's address is in {state}, place of supply {d.pos}")

        if d.is_return and not inv.return_against_id:
            _flag_sale(c, "CREDIT_NOTE_NO_ORIGINAL", inv)
        if d.gst_category == "Export" and not (inv.shipping_bill_no and inv.port_code and inv.shipping_bill_date):
            _flag_sale(c, "EXPORT_DETAILS", inv)

        expected_tax = ZERO
        comparable = True  # every taxable line has a template / HSN rate to compare with
        for (li, treatment, rate, _s), (_t, exp_rate) in zip(d.line_tax, d.expected):
            hsn = (li.hsn_sac_code or "").strip()
            label = li.item_name or li.item_code or "line"
            unit = li.uom or d.uoms.get(li.item_id)
            if not hsn:
                _flag_sale(c, "MISSING_HSN", inv, label)
            elif not hsn.isdigit() or len(hsn) not in (4, 6, 8):
                _flag_sale(c, "HSN_FORMAT", inv, f"{label}: {hsn}")
            elif len(hsn) == 4:
                _flag_sale(c, "HSN_SHORT", inv, f"{label}: {hsn}")
            if hsn and not is_service(hsn) and uqc_for(unit) == "OTH":
                _flag_sale(c, "UNIT_UNKNOWN", inv, f"{label}: unit {unit or 'not set'}")
            if treatment != "Taxable" or composition:
                continue
            if rate not in VALID_RATES:
                _flag_sale(c, "INVALID_RATE", inv, f"{label}: {rate}%")
            if exp_rate <= ZERO:
                comparable = False
            expected_tax += Decimal(li.base_net_amount or 0) * exp_rate / 100

        if composition:
            continue  # a composition dealer issues bills of supply: no output GST to check
        s = d.split
        if company_code and d.pos_code:
            wrong = bool(s.cgst or s.sgst) if (d.zero_rated or d.inter) else bool(s.igst)
            if wrong:
                charged_as = "IGST" if s.igst else "CGST+SGST"
                _flag_sale(c, "WRONG_TAX_TYPE", inv, f"place of supply {d.pos}, charged {charged_as}")
        if d.zero_rated and not d.export_with_payment:
            expected_tax = ZERO  # LUT / bond: no tax is due
        charged = s.cgst + s.sgst + s.igst
        if comparable and abs(charged - expected_tax) > TAX_TOLERANCE:
            _flag_sale(c, "TAX_MISMATCH", inv, f"charged ₹{_q(charged)}, the item rates give ₹{_q(expected_tax)}")


async def _purchase_checks(
    db: AsyncSession, c: dict[str, _Check], company: Company, from_date: date, to_date: date
) -> None:
    acct_names = dict(
        (await db.execute(select(Account.id, Account.account_name).where(Account.company_id == company.id))).all()
    )
    rows = (
        (
            await db.execute(
                select(PurchaseInvoice)
                .options(selectinload(PurchaseInvoice.taxes))
                .where(
                    PurchaseInvoice.company_id == company.id,
                    PurchaseInvoice.docstatus == 1,
                    PurchaseInvoice.is_opening.is_(False),
                    PurchaseInvoice.posting_date >= from_date,
                    PurchaseInvoice.posting_date <= to_date,
                )
                .order_by(PurchaseInvoice.posting_date, PurchaseInvoice.name)
            )
        )
        .scalars()
        .all()
    )
    for inv in rows:
        sup = inv.supplier
        raw = (sup.tax_id or "").strip() if sup else ""
        itc = sum(
            (
                Decimal(t.base_tax_amount or 0)
                for t in inv.taxes
                if "INPUT" in (acct_names.get(t.account_head_id) or "").upper()
                or "INPUT" in (t.description or "").upper()
            ),
            ZERO,
        )
        if raw:
            problem = gstin_problem(raw)
            if problem:
                c["SUPPLIER_GSTIN"].add("Supplier", sup.id, sup.supplier_name, f"{raw}: {problem}")
            elif not (inv.bill_no or "").strip() and itc:
                c["PURCHASE_NO_BILL_NO"].add("Purchase Invoice", inv.id, inv.name, sup.supplier_name)
        elif itc and not inv.is_reverse_charge:
            c["ITC_UNREGISTERED"].add(
                "Purchase Invoice", inv.id, inv.name,
                f"{sup.supplier_name if sup else 'no supplier'}: input GST ₹{_q(itc)}",
            )


async def _drafts(db: AsyncSession, c: dict[str, _Check], company: Company, from_date: date, to_date: date) -> None:
    for model, code, doc_type in (
        (SalesInvoice, "DRAFT_SALES", "Sales Invoice"),
        (PurchaseInvoice, "DRAFT_PURCHASES", "Purchase Invoice"),
    ):
        for id_, name in (
            await db.execute(
                select(model.id, model.name)
                .where(
                    model.company_id == company.id,
                    model.docstatus == 0,
                    model.posting_date >= from_date,
                    model.posting_date <= to_date,
                )
                .order_by(model.posting_date, model.name)
            )
        ).all():
            c[code].add(doc_type, id_, name or "Draft")


async def prefiling_checks(db: AsyncSession, company: Company, *, from_date: date, to_date: date) -> GstCheckReport:
    """Run every pre-filing check for the period and report what to fix."""
    c = _checks()

    problem = gstin_problem(company.tax_id)
    if problem:
        c["COMPANY_GSTIN"].add("Company", company.id, company.company_name, f"{company.tax_id or 'not set'}: {problem}")
    elif company.pan and company.pan.strip().upper() != company.tax_id.strip().upper()[2:12]:
        c["COMPANY_PAN"].add("Company", company.id, company.company_name,
                             f"PAN {company.pan}, but the GSTIN {company.tax_id} carries {company.tax_id[2:12]}")
    company_code = state_code_of(company.tax_id)
    composition = await is_composition(db, company.id)

    docs, _hsn_rate, _treat = await gst_returns._load_docs(db, company, from_date, to_date)
    _sales_checks(c, docs, company_code, composition, await _customer_states(db, docs))

    codes = {
        h for d in docs for li in d.inv.items
        if (h := (li.hsn_sac_code or "").strip()).isdigit() and len(h) in (4, 6, 8)
    }
    unknown = await _unknown_hsn(db, codes)
    for d in docs:
        for li in d.inv.items:
            hsn = (li.hsn_sac_code or "").strip()
            if hsn in unknown:
                _flag_sale(c, "HSN_UNKNOWN", d.inv, f"{li.item_name}: {hsn}")

    await _purchase_checks(db, c, company, from_date, to_date)
    await _drafts(db, c, company, from_date, to_date)

    failing = [
        GstCheck(
            code=k.code, severity=k.severity, title=k.title, why=k.why, fix=k.fix,
            count=len(k.docs), documents=k.docs[:MAX_DOCS],
        )
        for k in c.values()
        if k.docs
    ]
    failing.sort(key=lambda g: 0 if g.severity == "error" else 1)  # stable: keeps the defined order
    errors = sum(1 for g in failing if g.severity == "error")
    return GstCheckReport(
        from_date=from_date,
        to_date=to_date,
        ready=errors == 0,
        error_count=errors,
        warning_count=len(failing) - errors,
        checks=failing,
        passed=[k.title for k in c.values() if not k.docs],
    )
