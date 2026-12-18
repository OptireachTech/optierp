"""Unit tests — Payment Entry / Journal Entry print formats (shown under an invoice's
Preview tab as its linked documents). Plain stand-in objects, no DB, no PDF engine."""

import uuid
from types import SimpleNamespace

from app.core.pdf import render_print_format
from app.schemas.printing import PrintProfile
from app.services.print_service import PRINT_REGISTRY

_COMPANY = SimpleNamespace(company_name="Acme India", tax_id="27AAAAA0000A1Z5", default_currency="INR")


def _ctx(doctype: str, doc, **extra) -> dict:
    profile = PrintProfile()
    ctx = {
        "doctype": doctype, "doc": doc, "doc_title": PRINT_REGISTRY[doctype].title,
        "company": _COMPANY, "party": None, "profile": profile, "address": None,
        "theme": profile.theme, "toggles": profile.toggles, "docstatus": 1,
        "amount_in_words": None, "copy_label": None,
    }
    ctx.update(extra)
    return ctx


def test_vouchers_are_registered_for_print():
    assert PRINT_REGISTRY["Payment Entry"].extra is not None
    assert PRINT_REGISTRY["Journal Entry"].extra is not None


def test_receipt_voucher_shows_party_allocation_and_tds_deduction():
    bank, debtors, tds = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    doc = SimpleNamespace(
        name="ACC-PAY-2026-00007", status="Submitted", posting_date="2026-11-20",
        payment_type="Receive", party_type="Customer", party_id=uuid.uuid4(),
        paid_from_id=debtors, paid_to_id=bank, paid_amount=98000, received_amount=98000,
        paid_from_account_currency="INR", paid_to_account_currency="INR",
        reference_no="UTR123456", reference_date="2026-11-20", clearance_date="2026-11-21",
        total_allocated_amount=100000, unallocated_amount=0, advance_gst_amount=0,
        remarks=None, terms=None,
        references=[SimpleNamespace(reference_doctype="Sales Invoice", reference_id=uuid.uuid4(),
                                    reference_name="SINV-26-00012", total_amount=118000,
                                    outstanding_amount=118000, allocated_amount=100000)],
        deductions=[SimpleNamespace(kind="TDS", account_id=tds, description=None, section_code="194J",
                                    rate=2, base_amount=100000, amount=2000, closed_on=None,
                                    closure_ref=None)],
    )
    html = render_print_format("documents/payment_entry.html", _ctx(
        "Payment Entry", doc, doc_title="Receipt Voucher", party_name="Globex",
        mode_of_payment="Bank Transfer",
        accounts={bank: "HDFC Current", debtors: "Debtors", tds: "TDS Receivable"},
    ))
    assert "RECEIPT VOUCHER" in html.upper()
    assert "Received From" in html and "Globex" in html
    assert "SINV-26-00012" in html and "100000.00" in html
    assert "TDS" in html and "194J" in html and "2000.00" in html
    assert "UTR123456" in html and "HDFC Current" in html


def test_journal_voucher_lists_rows_with_names():
    a, b = uuid.uuid4(), uuid.uuid4()
    party = uuid.uuid4()
    doc = SimpleNamespace(
        name="ACC-JV-2026-00003", posting_date="2026-11-30", voucher_type="Journal Entry",
        clearance_date=None, total_debit=5000, total_credit=5000, remarks="TDS deposit Nov", terms=None,
        accounts=[
            SimpleNamespace(idx=1, account_id=a, party_type=None, party_id=None, reference_type=None,
                            user_remark=None, debit=5000, credit=0),
            SimpleNamespace(idx=2, account_id=b, party_type="Supplier", party_id=party,
                            reference_type="Purchase Invoice", user_remark=None, debit=0, credit=5000),
        ],
    )
    html = render_print_format("documents/journal_entry.html", _ctx(
        "Journal Entry", doc, accounts={a: "TDS Payable", b: "Bank"}, parties={party: "Initech"},
    ))
    assert "JOURNAL VOUCHER" in html.upper()
    assert "TDS Payable" in html and "Initech" in html and "Purchase Invoice" in html
    assert "5000.00" in html and "TDS deposit Nov" in html
