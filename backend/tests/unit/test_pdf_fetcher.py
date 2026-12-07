"""H1 (docs/SECURITY_AUDIT_2026-11-13.md): WeasyPrint must never fetch anything but ``data:``.

The schema already refuses non-raster image URIs, but a value can reach a template by
other routes (an older stored row, raw HTML in a report or a secretarial document), so the
renderer itself is the last line. These tests run without WeasyPrint's native libraries:
the delegate and the ``HTML`` class are replaced.
"""

import sys
import types

import pytest

from app.core import pdf


@pytest.mark.parametrize(
    "url",
    [
        "http://169.254.169.254/latest/meta-data/",
        "https://example.com/x.png",
        "file:///etc/passwd",
        "FILE:///C:/Windows/win.ini",
        "ftp://internal/x",
        "//minio:9000/bucket/key",
        "  http://redis:6379/",
        "/etc/passwd",
        "",
    ],
)
def test_fetcher_refuses_everything_but_data(url, monkeypatch):
    called = []
    monkeypatch.setattr(pdf, "_delegate_fetch", lambda *a, **k: called.append(a) or {})
    with pytest.raises(pdf.BlockedResourceError):
        pdf.safe_url_fetcher(url)
    assert called == [], "a blocked URL reached the real fetcher"


@pytest.mark.parametrize("url", ["data:image/png;base64,AAAA", "DATA:image/jpeg;base64,AAAA"])
def test_fetcher_delegates_data_urls(url, monkeypatch):
    seen = []
    monkeypatch.setattr(pdf, "_delegate_fetch", lambda u, *a, **k: seen.append(u) or {"string": b""})
    assert pdf.safe_url_fetcher(url, timeout=5) == {"string": b""}
    assert seen == [url]


def test_html_to_pdf_installs_the_fetcher(monkeypatch):
    captured: dict = {}

    class FakeHTML:
        def __init__(self, **kwargs):
            captured.update(kwargs)

        def write_pdf(self):
            return b"%PDF-fake"

    monkeypatch.setitem(sys.modules, "weasyprint", types.SimpleNamespace(HTML=FakeHTML))
    assert pdf.html_to_pdf("<p>x</p>") == b"%PDF-fake"
    assert captured["url_fetcher"] is pdf.safe_url_fetcher
    assert captured["string"] == "<p>x</p>"
