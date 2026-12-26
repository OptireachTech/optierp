"""The resolution and agenda library: draft resolutions a CS can put on an agenda with the blanks filled.

Each entry is a content pack (``event_type = RESOLUTION_LIBRARY``), so it goes through the same gate
as every other statutory text: draft, reviewed, approved, published by a named professional, versioned,
dated to the law it was written against, and superseded by a later version. A draft entry is listed as
awaiting review and cannot be inserted.

An entry carries, under ``compliance_meta.library``:

* ``category`` and ``meeting_types`` (board, agm, egm): where it belongs;
* ``resolution_kind`` (board, ordinary, special) and, at a general meeting, ``business``;
* ``agenda_title``: the item's title, with blanks;
* ``circulation``: whether the matter may be passed by circulation (False for the s.179(3) list and
  the other matters the Act or SS-1 keep to a meeting);
* ``classes`` and ``class_note``: the classes of company it is for, and why (s.180 is not for private
  companies, for instance);
* ``mgt14``: ``always`` or ``public_only`` for board resolutions that must be filed under s.117(3),
  so signing the minutes raises the MGT-14 row (special resolutions raise it anyway).

Fragments: ``resolution`` (the RESOLVED THAT text), ``notes_to_agenda`` (the note for a board
meeting, also shown in the minutes), ``explanatory_statement`` (the s.102 statement annexed to a
general meeting's notice).
"""

from __future__ import annotations

import re
import uuid
from datetime import date
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, ValidationError
from app.core.security import CurrentUser
from app.models.secretarial import SecretarialAgendaItem, SecretarialContentPack, SecretarialEntity
from app.services.secretarial import blocks as block_lib
from app.services.secretarial import content as content_service
from app.services.secretarial import documents as document_service
from app.services.secretarial import meeting as meeting_service
from app.services.secretarial.common import get_entity

LIBRARY_EVENT = "RESOLUTION_LIBRARY"
LIBRARY_PREFIX = "lib-"
# Classes the s.117(3)(g) exemption covers (G.S.R. 464(E), 5 June 2015: private companies).
PRIVATE_CLASSES = ("private", "opc")


def meta(pack: SecretarialContentPack) -> dict[str, Any]:
    return ((pack.compliance_meta or {}).get("library")) or {}


def _fits(pack: SecretarialContentPack, entity: SecretarialEntity | None, meeting_type: str | None) -> str | None:
    """Why this entry does not fit, or None."""
    m = meta(pack)
    if meeting_type and meeting_type not in (m.get("meeting_types") or []):
        where = ", ".join(t.upper() if t in ("agm", "egm") else f"{t} meeting" for t in m.get("meeting_types") or [])
        return f"for a {where}, not this meeting"
    if entity is None:
        return None
    if entity.kind not in (pack.applies_to_kinds or [entity.kind]):
        return "not for an LLP" if entity.kind == "llp" else "for LLPs only"
    classes = m.get("classes")
    if classes and entity.entity_class and entity.entity_class not in classes:
        return m.get("class_note") or f"for {', '.join(classes)} companies only"
    return None


def summary(pack: SecretarialContentPack, entity: SecretarialEntity | None = None, meeting_type: str | None = None) -> dict[str, Any]:
    m = meta(pack)
    cm = pack.compliance_meta or {}
    return {
        "code": pack.code,
        "version": pack.version,
        "title": pack.title,
        "category": m.get("category") or "Other",
        "meeting_types": m.get("meeting_types") or [],
        "resolution_kind": m.get("resolution_kind"),
        "business": m.get("business"),
        "agenda_title": m.get("agenda_title") or pack.title,
        "circulation": m.get("circulation"),
        "classes": m.get("classes"),
        "class_note": m.get("class_note"),
        "mgt14": m.get("mgt14"),
        "act_sections": cm.get("act_sections") or [],
        "triggered_filings": cm.get("triggered_filings") or [],
        "variables": pack.variables or [],
        "has_statement": bool((pack.fragments or {}).get("explanatory_statement")),
        "source_ref": pack.source_ref,
        "law_as_at": pack.law_as_at,
        "reviewer_name": pack.reviewer_name,
        "reviewed_on": pack.reviewed_on,
        "does_not_fit": _fits(pack, entity, meeting_type),
    }


async def _packs(db: AsyncSession, company_id: uuid.UUID) -> list[SecretarialContentPack]:
    return list(
        (
            await db.execute(
                select(SecretarialContentPack).where(
                    SecretarialContentPack.event_type == LIBRARY_EVENT,
                    or_(SecretarialContentPack.company_id.is_(None), SecretarialContentPack.company_id == company_id),
                )
            )
        ).scalars().all()
    )


async def entries(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    meeting_type: str | None = None,
    entity_id: uuid.UUID | None = None,
    category: str | None = None,
    q: str | None = None,
    include_unfit: bool = True,
) -> dict[str, Any]:
    """The published entries, newest version of each, and how many still await review."""
    entity = await get_entity(db, entity_id, company_id) if entity_id else None
    rows = await _packs(db, company_id)
    today = date.today()
    usable = [p for p in rows if content_service.is_usable(p, today)]
    latest: dict[str, SecretarialContentPack] = {}
    for p in sorted(usable, key=lambda p: (p.version, p.company_id is not None)):
        latest[p.code] = p
    awaiting = sorted({p.code for p in rows} - set(latest))

    items = [summary(p, entity, meeting_type) for p in latest.values()]
    categories = sorted({i["category"] for i in items})
    if category:
        items = [i for i in items if i["category"] == category]
    if q:
        needle = q.strip().lower()
        items = [i for i in items if needle in i["title"].lower() or needle in i["category"].lower()
                 or any(needle in s.lower() for s in i["act_sections"])]
    if not include_unfit:
        items = [i for i in items if i["does_not_fit"] is None]
    items.sort(key=lambda i: (i["does_not_fit"] is not None, i["category"], i["title"]))
    return {"items": items, "categories": categories, "awaiting_review": len(awaiting)}


def _text(blocks: list[dict[str, Any]]) -> str | None:
    """Plain text of a resolved fragment, a paragraph to a line pair, for an agenda column."""
    parts: list[str] = []
    for b in blocks:
        if b.get("type") in ("paragraph", "quote", "heading") and b.get("text"):
            parts.append(b["text"])
        elif b.get("type") == "list":
            parts.extend(f"({chr(97 + i)}) {t}" for i, t in enumerate(b.get("items") or []))
    return "\n\n".join(parts) or None


def _drop(tree: list[dict[str, Any]], names: set[str]) -> list[dict[str, Any]]:
    """The tree with the ``{{ name }}`` blanks for ``names`` removed."""
    if not names:
        return tree
    pattern = re.compile(r"\{\{\s*(" + "|".join(re.escape(n) for n in sorted(names)) + r")\s*\}\}")

    def walk(value: Any) -> Any:
        if isinstance(value, str):
            return pattern.sub("", value)
        if isinstance(value, list):
            return [walk(v) for v in value]
        if isinstance(value, dict):
            return {k: walk(v) for k, v in value.items()}
        return value

    return [walk(b) for b in tree]


async def render(
    db: AsyncSession, pack: SecretarialContentPack, entity: SecretarialEntity, values: dict[str, str]
) -> dict[str, Any]:
    """The agenda item an entry makes for ``entity`` with ``values``. Refuses missing required blanks."""
    missing = [
        v.get("label") or v["name"]
        for v in pack.variables or []
        if v.get("required") and not str(values.get(v["name"]) or "").strip()
    ]
    if missing:
        raise ValidationError("Fill in: " + ", ".join(missing), field="values")
    given = {k: v.strip() for k, v in values.items() if isinstance(v, str) and v.strip()}
    context = await document_service.build_context(db, entity, given)
    # An optional blank left empty disappears; a required one cannot be empty (checked above), and
    # anything else unfilled stays visible as [name].
    skip = {v["name"] for v in pack.variables or [] if not v.get("required") and v["name"] not in given}
    fragments = pack.fragments or {}

    def one(name: str) -> str | None:
        tree = fragments.get(name)
        if not tree:
            return None
        tree = _drop(block_lib.validate_tree(tree, where=f"{pack.code}.{name}"), skip)
        return _text(block_lib.resolve(tree, context))

    m = meta(pack)
    title = _text(block_lib.resolve(_drop([{"type": "paragraph", "text": m.get("agenda_title") or pack.title}], skip), context))
    return {
        "title": (title or pack.title)[:400],
        "body": one("notes_to_agenda"),
        "resolution_text": one("resolution"),
        "resolution_kind": m.get("resolution_kind"),
        "business": m.get("business"),
        "explanatory_statement": one("explanatory_statement"),
        "source": "library",
        "pack_code": pack.code,
    }


async def insert(
    db: AsyncSession, meeting_id: uuid.UUID, pack_code: str, values: dict[str, str], user: CurrentUser
) -> list[SecretarialAgendaItem]:
    """Append one library entry to the meeting's agenda. Only a published entry, only where it fits."""
    assert user.company_id is not None
    meeting = await meeting_service.get_meeting(db, meeting_id, user.company_id)
    entity = await get_entity(db, meeting.entity_id, user.company_id)
    pack = await document_service.get_usable_pack(db, user.company_id, pack_code)
    if pack.event_type != LIBRARY_EVENT:
        raise NotFoundError(f"'{pack_code}' is not in the resolution library")
    reason = _fits(pack, entity, meeting.meeting_type)
    if reason:
        raise ValidationError(f"'{pack.title}' is {reason}", field="pack_code")
    item = await render(db, pack, entity, values)
    existing = await meeting_service.get_agenda(db, meeting_id, user.company_id)
    kept = [meeting_service.agenda_row(a) for a in existing if a.circular_id is None]
    return await meeting_service.set_agenda(db, meeting_id, kept + [item], user)


async def mgt14_reason(
    db: AsyncSession, company_id: uuid.UUID, entity: SecretarialEntity, pack_code: str | None
) -> str | None:
    """Why a board resolution from the library must be filed in MGT-14, or None.

    Reads the published entry the item came from: ``always`` (s.117(3) items such as a managing
    director's appointment) or ``public_only`` (the s.179(3) list, s.117(3)(g), from which private
    companies are exempt)."""
    if not pack_code or not pack_code.startswith(LIBRARY_PREFIX):
        return None
    try:
        pack = await document_service.get_usable_pack(db, company_id, pack_code)
    except (NotFoundError, ValidationError):
        return None
    rule = meta(pack).get("mgt14")
    if rule == "always":
        return "s.117(3)"
    if rule == "public_only":
        if entity.entity_class in PRIVATE_CLASSES:
            return None
        if entity.entity_class == "public":
            return "s.117(3)(g)"
        return "s.117(3)(g); not needed if the company is private (G.S.R. 464(E)), confirm"
    return None


async def draft_circular(
    db: AsyncSession,
    user: CurrentUser,
    *,
    entity_id: uuid.UUID,
    pack_code: str,
    values: dict[str, str],
    consent_rule: str = "majority",
):
    """A resolution by circulation (s.175) drafted from a board entry of the library.

    Refused outright when the entry says the matter must be passed at a meeting: the s.179(3) list,
    the financial statements and the Board's report, and the matters the Rules keep to a meeting
    (r.15 for related party contracts, among others). The keyword check on the circular still runs
    as for any other draft."""
    from app.services.secretarial import circular as circular_service

    assert user.company_id is not None
    entity = await get_entity(db, entity_id, user.company_id)
    pack = await document_service.get_usable_pack(db, user.company_id, pack_code)
    if pack.event_type != LIBRARY_EVENT:
        raise NotFoundError(f"'{pack_code}' is not in the resolution library")
    reason = _fits(pack, entity, "board")
    if reason:
        raise ValidationError(f"'{pack.title}' is {reason}", field="pack_code")
    if meta(pack).get("circulation") is False:
        cited = ", ".join(f"s.{s}" for s in (pack.compliance_meta or {}).get("act_sections") or [])
        raise ValidationError(
            f"'{pack.title}' must be passed at a meeting of the Board, not by circulation"
            + (f" ({cited})" if cited else ""),
            field="pack_code",
        )
    item = await render(db, pack, entity, values)
    return await circular_service.create_circular(
        db, user, entity_id=entity_id, title=item["title"], resolution_text=item["resolution_text"] or item["title"],
        description=item["body"], consent_rule=consent_rule,
    )
