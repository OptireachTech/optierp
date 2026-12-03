"""Versioned legal text shown to users and hashed into the records of what they agreed.

A version's file is never edited once it has been shown to anyone: changing the wording means
adding the next version and pointing ``CURRENT`` at it. Old consent records keep the version
and the SHA-256 of the text they agreed to, so they stay checkable.

Version 1.0 of the advisor access terms awaits legal review before it is used with real
firms (docs/CA_CS_ADVISOR_CONSENT_PLAN.md §12, D8).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

_DIR = Path(__file__).resolve().parent

_ADVISOR_TERMS = {"1.0": "advisor_access_terms_v1.md"}
ADVISOR_TERMS_CURRENT = "1.0"


@dataclass(frozen=True)
class Terms:
    version: str
    text: str
    sha256: str


def advisor_terms(version: str = ADVISOR_TERMS_CURRENT) -> Terms:
    from app.core.config import get_settings  # noqa: PLC0415

    return _advisor_terms(version, get_settings().product_name)


@lru_cache(maxsize=None)
def _advisor_terms(version: str, product: str) -> Terms:
    raw = (_DIR / _ADVISOR_TERMS[version]).read_text(encoding="utf-8")
    # Normalise line endings so a checkout on Windows hashes the same as one on Linux. The
    # product name is filled in before hashing, so the hash is of the text as shown.
    text = raw.replace("\r\n", "\n").strip().replace("{product}", product) + "\n"
    return Terms(version=version, text=text, sha256=hashlib.sha256(text.encode("utf-8")).hexdigest())
