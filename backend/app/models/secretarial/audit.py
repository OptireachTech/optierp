"""The secretarial audit workbench (workbench plan 3.1): an audit, its checks, its observations.

An audit is a CS in practice examining one company's records for one financial year and reporting on
them: the secretarial audit report in Form MR-3 (s.204(1), Rule 9 of the Appointment and Remuneration
of Managerial Personnel Rules) or the certificate on the annual return in Form MGT-8 (s.92(2), Rule
11(2) of the Management and Administration Rules).

**Checks** are built from the records: one per meeting held, per calendar row that fell due, per
register, per allotment and so on, each with what the records show and the evidence behind it. The
auditor gives each a verdict and a note. Building again after the records change refreshes what the
records show and keeps what the auditor said. A question the records cannot answer is put to the
auditor as an open check, never answered for them.

**Observations** are what the report says the company did not do, or did with a qualification. Each
is tied to an area of the report (an item of MGT-8, a part of MR-3) and, usually, to the check that
found it, with the management's response.

All three tables are the auditor's working papers, so they stay with the firm when the entity is
handed over; the signed report is a document of the entity and moves with it.
"""

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import Boolean, CheckConstraint, Date, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CompanyScopedMixin, DocumentMixin

AUDIT_KINDS = ("mr3", "mgt8")
AUDIT_STATUSES = ("in_progress", "reported", "cancelled")
# complied / not_complied / not_applicable: an answer. cannot_tell: the records do not say, with the
# reason. open: a question for the auditor that the records were never going to answer.
CHECK_RESULTS = ("complied", "not_complied", "cannot_tell", "not_applicable", "open")
OBSERVATION_KINDS = ("observation", "qualification", "reservation", "adverse_remark")


class SecretarialAudit(Base, DocumentMixin, CompanyScopedMixin):
    __tablename__ = "secretarial_audits"
    __table_args__ = (UniqueConstraint("entity_id", "fy", "kind", name="uq_secretarial_audit_period"),)

    entity_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("secretarial_entities.id", ondelete="CASCADE"), nullable=False
    )
    fy: Mapped[str] = mapped_column(String(9), nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'in_progress'"))
    # Who signs, as the report prints it. A firm signs as "We"; a CS in practice alone as "I".
    auditor_name: Mapped[str | None] = mapped_column(String(200))
    is_firm: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    membership_no: Mapped[str | None] = mapped_column(String(20))
    cp_no: Mapped[str | None] = mapped_column(String(20))
    udin: Mapped[str | None] = mapped_column(String(30))
    place: Mapped[str | None] = mapped_column(String(100))
    report_date: Mapped[date | None] = mapped_column(Date)
    # MR-3 item (vi), the listing agreements, and the closing "during the audit period the company has".
    other_laws: Mapped[str | None] = mapped_column(Text)
    stock_exchanges: Mapped[str | None] = mapped_column(String(200))
    specific_events: Mapped[str | None] = mapped_column(Text)
    built_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    # The latest draft report generated from this audit.
    document_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("secretarial_documents.id", ondelete="SET NULL")
    )
    notes: Mapped[str | None] = mapped_column(Text)


class SecretarialAuditCheck(Base, DocumentMixin, CompanyScopedMixin):
    __tablename__ = "secretarial_audit_checks"
    __table_args__ = (
        UniqueConstraint("audit_id", "code", name="uq_secretarial_audit_check_code"),
        Index("ix_secretarial_audit_checks_audit", "audit_id", "seq"),
    )

    audit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("secretarial_audits.id", ondelete="CASCADE"), nullable=False
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    # Stable across rebuilds: "board.count", "meeting.notice:<id>", "item:<id>".
    code: Mapped[str] = mapped_column(String(120), nullable=False)
    # The part of the report it answers: an MGT-8 item ("B3") or an MR-3 area ("meetings").
    area: Mapped[str] = mapped_column(String(40), nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    law_ref: Mapped[str | None] = mapped_column(String(300))
    # What the records show, refreshed on every build.
    records_result: Mapped[str] = mapped_column(String(20), nullable=False)
    finding: Mapped[str | None] = mapped_column(Text)
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    # False once the records no longer produce the check; kept because the auditor spoke to it.
    in_records: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    # What the auditor decided. Kept across rebuilds.
    result: Mapped[str | None] = mapped_column(String(20))
    auditor_note: Mapped[str | None] = mapped_column(Text)
    reviewed_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )


class SecretarialAuditObservation(Base, DocumentMixin, CompanyScopedMixin):
    __tablename__ = "secretarial_audit_observations"
    __table_args__ = (
        Index("ix_secretarial_audit_observations_audit", "audit_id", "seq"),
        CheckConstraint(
            "kind IN ('observation', 'qualification', 'reservation', 'adverse_remark')",
            name="ck_secretarial_audit_observation_kind",
        ),
    )

    audit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("secretarial_audits.id", ondelete="CASCADE"), nullable=False
    )
    check_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("secretarial_audit_checks.id", ondelete="SET NULL")
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    area: Mapped[str] = mapped_column(String(40), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'observation'"))
    # "body", not "text": a class attribute named text would shadow sqlalchemy.text below it.
    body: Mapped[str] = mapped_column(Text, nullable=False)
    law_ref: Mapped[str | None] = mapped_column(String(300))
    management_response: Mapped[str | None] = mapped_column(Text)
    include_in_report: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
