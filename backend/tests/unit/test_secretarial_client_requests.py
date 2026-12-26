"""Unit: client request lists (workbench plan 2.5): figures as a client types them, files checked
against their bytes, and the standard lists."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from app.core.exceptions import ValidationError
from app.services.secretarial import client_requests as cr
from app.services.secretarial.financial_facts import FACT_FIELDS

PDF = b"%PDF-1.7\n..."


@pytest.mark.parametrize(
    ("raw", "field", "expected"),
    [
        ("4,10,00,000", "turnover", Decimal("41000000.00")),
        ("₹ 12,345.678", "turnover", Decimal("12345.68")),
        ("(25,000)", "net_profit", Decimal("-25000.00")),
        ("-1,50,000", "net_worth", Decimal("-150000.00")),
        ("0", "deposits", Decimal("0.00")),
        (125000, "borrowings", Decimal("125000.00")),
    ],
)
def test_a_figure_is_read_as_the_client_typed_it(raw, field, expected):
    assert cr.parse_figure(raw, field) == expected


@pytest.mark.parametrize(
    ("raw", "field", "message"),
    [
        ("-5", "turnover", "cannot be negative"),
        ("(10)", "paid_up_capital", "cannot be negative"),
        ("ten lakh", "turnover", "as a number"),
        ("", "turnover", "as a number"),
        ("NaN", "net_profit", "as a number"),
        ("1e20", "turnover", "too large"),
    ],
)
def test_a_figure_that_cannot_be_right_is_refused(raw, field, message):
    with pytest.raises(ValidationError, match=message):
        cr.parse_figure(raw, field)


def test_a_file_must_agree_with_its_type_and_name():
    cr.check_upload("Accounts.PDF", "application/pdf", PDF)
    cr.check_upload("photo.jpeg", "image/jpeg", b"\xff\xd8\xff\xe0rest")
    cr.check_upload("ledger.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", b"PK\x03\x04rest")
    cr.check_upload("photo.webp", "image/webp", b"RIFF\x00\x00\x00\x00WEBPVP8 ")
    cr.check_upload("figures.csv", "text/csv", b"a,b\n1,2\n")
    for name, kind, raw, message in [
        ("run.exe", "application/x-msdownload", b"MZ", "Send a PDF"),
        ("page.html", "text/html", b"<html>", "Send a PDF"),
        ("accounts.pdf", "application/pdf", b"MZ\x90\x00", "do not match"),
        ("accounts.docx", "application/pdf", PDF, "should end in"),
        ("photo.webp", "image/webp", b"RIFF\x00\x00\x00\x00AVI ", "do not match"),
        ("empty.pdf", "application/pdf", b"", "empty"),
    ]:
        with pytest.raises(ValidationError, match=message):
            cr.check_upload(name, kind, raw)


def test_a_file_over_the_limit_is_refused():
    with pytest.raises(ValidationError, match="up to 10 MB"):
        cr.check_upload("big.pdf", "application/pdf", PDF + b"0" * cr.MAX_FILE_BYTES)


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (Decimal("41000000"), "4,10,00,000"),
        (Decimal("999"), "999"),
        (Decimal("1000"), "1,000"),
        (Decimal("-30000"), "-30,000"),
        (Decimal("12345678.5"), "1,23,45,678.50"),
        (None, "nil"),
    ],
)
def test_rupees_are_grouped_the_indian_way(value, text):
    assert cr._rupees(value) == text


def test_every_standard_list_is_well_formed():
    templates = cr.templates()
    codes = [t["code"] for t in templates]
    assert len(codes) == len(set(codes)) == 5
    for t in templates:
        assert t["title"] and t["items"]
        for item in t["items"]:
            assert item["kind"] in ("document", "figure")
            assert item["label"]
            if item["kind"] == "figure":
                assert item["fact_field"] in FACT_FIELDS
                assert t["needs_fy"], f"{t['code']} asks for figures but not for a year"
            else:
                assert "fact_field" not in item and item.get("category")


def test_the_lists_cite_the_law_they_rest_on():
    by_code = {t["code"]: t for t in cr.templates()}
    help_texts = " ".join(i.get("help_text", "") for i in by_code["director-appointment"]["items"])
    assert "s.152(5)" in help_texts and "s.164" in help_texts and "s.184(1)" in help_texts
    assert "s.77(1)" in by_code["charge"]["message"]
    assert "30 days" in by_code["charge"]["message"]


def test_the_link_lasts_past_the_due_date():
    soon = cr._link_expiry(None)
    assert timedelta(days=29) < soon - datetime.now(UTC) <= timedelta(days=30)
    late_due = date.today() + timedelta(days=60)
    assert cr._link_expiry(late_due).date() == late_due + timedelta(days=cr.LINK_GRACE_DAYS + 1)
    # A due date already near does not cut the standard 30 days short.
    assert cr._link_expiry(date.today()) >= soon - timedelta(seconds=5)
