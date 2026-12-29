"""Schemas for Phases 2-4: documents, meetings, circulars, CTCs, portal, filings.

Split from ``schemas.secretarial`` (Phases 0-1) purely for size — one 1,200-line schema
module is harder to navigate than two that each cover a coherent slice.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

from app.core.field_masking import MaskedAs
from app.core.sensitivity import pii_field, restricted_field, standard_field
from app.schemas.common import ORMModel

# --- Documents (Phase 2) ----------------------------------------------------------


class DocumentGenerateIn(BaseModel):
    entity_id: uuid.UUID
    pack_code: str = Field(min_length=1, max_length=80)
    fragment: str = Field(default="resolution", max_length=40)
    form_data: dict[str, Any] = Field(default_factory=dict)
    title: str | None = Field(default=None, max_length=250)
    document_date: date | None = None


class DocumentRegenerateIn(BaseModel):
    form_data: dict[str, Any] | None = None
    change_summary: str | None = None


class DocumentListItem(ORMModel):
    id: uuid.UUID
    entity_id: uuid.UUID
    title: str
    document_type: str
    fragment: str
    pack_code: str | None
    pack_version: int | None
    status: str
    document_date: date | None
    version: int
    is_current: bool
    change_summary: str | None
    root_id: uuid.UUID | None
    creation: datetime


class DocumentResponse(DocumentListItem):
    resolved_blocks: list[dict[str, Any]] | None = None
    generation_inputs: dict[str, Any] | None = None
    compliance_meta: dict[str, Any] | None = None
    source_doctype: str | None = None
    source_id: uuid.UUID | None = None


class ContentPackOut(ORMModel):
    id: uuid.UUID
    code: str
    version: int
    title: str
    event_type: str
    applies_to_kinds: list[str] | None
    variables: list[dict[str, Any]] | None
    compliance_meta: dict[str, Any] | None
    source_ref: str | None
    review_status: str
    reviewer_name: str | None
    reviewed_on: date | None
    is_system: bool
    fragments: dict[str, Any] | None = None
    effective_from: date | None = None
    law_as_at: date | None = None
    superseded_by_id: uuid.UUID | None = None


# --- Meetings (Phase 3) -----------------------------------------------------------

MeetingType = Literal["board", "agm", "egm", "committee", "partners"]
MeetingStatus = Literal[
    "draft",
    "scheduled",
    "circulated",
    "held",
    "minutes_draft",
    "minutes_signed",
    "closed",
    "cancelled",
]


class MeetingCreate(BaseModel):
    entity_id: uuid.UUID
    meeting_type: MeetingType
    scheduled_at: datetime
    venue: str | None = None
    committee_id: uuid.UUID | None = None
    title: str | None = Field(default=None, max_length=250)
    mode: Literal["physical", "video", "hybrid"] = "physical"
    chairperson_id: uuid.UUID | None = None
    fy: str | None = None


class MeetingUpdate(BaseModel):
    title: str | None = None
    scheduled_at: datetime | None = None
    venue: str | None = None
    mode: Literal["physical", "video", "hybrid"] | None = None
    chairperson_id: uuid.UUID | None = None
    quorum_required: int | None = None
    shorter_notice: bool | None = None
    notice_sent_on: date | None = None
    notes: str | None = None


class MeetingListItem(ORMModel):
    id: uuid.UUID
    entity_id: uuid.UUID
    meeting_type: str
    serial_no: int | None
    title: str | None
    fy: str
    scheduled_at: datetime
    held_at: datetime | None
    venue: str | None
    status: str
    notice_due_on: date | None
    notice_sent_on: date | None
    minutes_signed_on: date | None
    minutes_entry_no: int | None
    minutes_page_from: int | None
    minutes_page_to: int | None
    quorum_met: bool | None
    entity_name: str | None = None


class MeetingTransitionIn(BaseModel):
    target: MeetingStatus
    on_date: date | None = None
    pages: int = Field(default=1, ge=1, le=200)


AgendaOutcome = Literal["passed", "not_passed", "noted", "deferred", "withdrawn"]


class AgendaInterest(BaseModel):
    """A director interested in an item (s.184(2)). ``withdrew``: left for the discussion and vote. A
    private company may let an interested director take part after disclosure (G.S.R. 464(E))."""

    person_id: uuid.UUID
    withdrew: bool = True
    nature: str | None = Field(default=None, max_length=300)


class AgendaDissent(BaseModel):
    """A director who dissented from, or abstained on, a board resolution (s.118(4)(b))."""

    person_id: uuid.UUID
    kind: Literal["dissent", "abstain"] = "dissent"


class AgendaVotes(BaseModel):
    """How a resolution at a general meeting was decided (s.107 show of hands, s.109 poll, r.20
    e-voting, s.110 postal ballot) and the votes cast. On a poll or e-voting a vote is a share's vote."""

    method: Literal["show_of_hands", "poll", "e_voting", "e_voting_and_poll", "postal_ballot"]
    votes_for: int = Field(ge=0)
    votes_against: int = Field(ge=0)
    invalid: int = Field(default=0, ge=0)


class AgendaItemIn(BaseModel):
    title: str = Field(min_length=1, max_length=400)
    body: str | None = None
    resolution_text: str | None = None
    resolution_kind: Literal["ordinary", "special", "board"] | None = None
    # General meetings only: ordinary business is the four s.102(2)(a) matters at an AGM.
    business: Literal["ordinary", "special"] | None = None
    explanatory_statement: str | None = None
    source: Literal["predefined", "library", "manual", "ratification"] = "manual"
    pack_code: str | None = None
    # Recorded once the meeting is held; None until then. ``outcome`` says more than ``is_passed``
    # (noted, deferred, withdrawn); for a resolution the two are kept in step.
    is_passed: bool | None = None
    outcome: AgendaOutcome | None = None
    # Board and committee meetings only.
    interests: list[AgendaInterest] = Field(default_factory=list)
    dissents: list[AgendaDissent] = Field(default_factory=list)
    # General meetings only.
    votes: AgendaVotes | None = None


class AgendaItemOut(ORMModel):
    id: uuid.UUID
    meeting_id: uuid.UUID
    seq: int
    title: str
    body: str | None
    resolution_text: str | None
    resolution_kind: str | None
    business: str | None = None
    explanatory_statement: str | None = None
    source: str
    pack_code: str | None = None
    circular_id: uuid.UUID | None
    is_passed: bool | None
    outcome: str | None = None
    interests: list[dict[str, Any]] | None = None
    dissents: list[dict[str, Any]] | None = None
    votes: dict[str, Any] | None = None


class LibraryInsertIn(BaseModel):
    """Add one resolution from the library to a meeting's agenda, with its blanks filled."""

    pack_code: str = Field(min_length=1, max_length=80)
    values: dict[str, str] = Field(default_factory=dict)


class AttendanceIn(BaseModel):
    person_id: uuid.UUID
    status: Literal["present", "absent", "leave_of_absence", "video"] = "present"
    joined_via: str | None = None
    is_chairperson: bool = False
    remarks: str | None = None


class AttendanceOut(ORMModel):
    id: uuid.UUID
    person_id: uuid.UUID
    person_name: str | None = None
    status: str
    joined_via: str | None
    is_chairperson: bool
    remarks: str | None


class GeneratePackIn(BaseModel):
    fragments: list[str] | None = None
    # General meetings: values the papers take that the meeting record does not hold (the landmark
    # and route map, e-voting agency, dates and cut-off, the scrutinizer, the MCA circular for a
    # meeting by video conference). Anything left out shows on the paper as a visible gap.
    values: dict[str, str] = Field(default_factory=dict)


class BoardsReportGenerateIn(BaseModel):
    """The Board's report for one company and year (workbench plan 1.5). ``values`` are what the CS
    typed, by the field names the checklist gives; ``nil`` the items whose "nil" wording is wanted;
    ``sections`` items taken out of the report (false) or put into it (true)."""

    entity_id: uuid.UUID
    fy: str = Field(pattern=r"^\d{4}-\d{2}$")
    regime: Literal["full", "abridged"] | None = None
    values: dict[str, str] = Field(default_factory=dict)
    nil: list[str] = Field(default_factory=list)
    sections: dict[str, bool] = Field(default_factory=dict)


class Aoc4HeadsIn(BaseModel):
    """Place ledger accounts under Schedule III heads (workbench plan 2.3): {account id: head code,
    "exclude" to leave it out, or null to hand it back to the module's own placing}."""

    entity_id: uuid.UUID
    fy: str = Field(pattern=r"^\d{4}-\d{2}$")
    account_heads: dict[str, str | None] = Field(min_length=1)


class Aoc4UploadIn(BaseModel):
    """The figures of a company whose books are kept elsewhere: the module's template, as .csv or .xlsx."""

    entity_id: uuid.UUID
    fy: str = Field(pattern=r"^\d{4}-\d{2}$")
    file_name: str = Field(min_length=1, max_length=255)
    content_base64: str = Field(min_length=1)


# --- Circular resolutions ---------------------------------------------------------


class CircularCreate(BaseModel):
    entity_id: uuid.UUID
    title: str = Field(min_length=1, max_length=400)
    resolution_text: str = Field(min_length=1)
    description: str | None = None
    consent_rule: Literal["majority", "unanimous", "two_thirds"] = "majority"
    reference_no: str | None = Field(default=None, max_length=80)


class CircularFromLibraryIn(BaseModel):
    entity_id: uuid.UUID
    pack_code: str = Field(min_length=1, max_length=80)
    values: dict[str, str] = Field(default_factory=dict)
    consent_rule: Literal["majority", "unanimous", "two_thirds"] = "majority"


class CircularCirculateIn(BaseModel):
    person_ids: list[uuid.UUID] | None = None
    interested_person_ids: list[uuid.UUID] = Field(default_factory=list)
    expires_at: datetime | None = None
    override_rule5: bool = False
    override_reason: str | None = None
    send_email: bool = standard_field(default=True)  # a toggle, not PII


class CircularListItem(ORMModel):
    id: uuid.UUID
    entity_id: uuid.UUID
    title: str
    reference_no: str | None
    consent_rule: str
    status: str
    fy: str | None
    circulated_at: datetime | None
    expires_at: datetime | None
    decided_at: datetime | None
    ratified_meeting_id: uuid.UUID | None


class CircularResponse(CircularListItem):
    description: str | None = None
    resolution_text: str
    eligibility_result: dict[str, Any] | None = None


class ConsentResponseOut(ORMModel):
    id: uuid.UUID
    person_id: uuid.UUID
    person_name: str | None = None
    status: str
    is_interested: bool
    sent_at: datetime | None
    viewed_at: datetime | None
    responded_at: datetime | None
    comments: str | None


class TallyOut(BaseModel):
    rule: str
    entitled: int
    interested_excluded: int
    consented: int
    declined: int
    abstained: int
    pending: int
    needed: int
    reached: bool
    impossible: bool
    expires_at: datetime | None
    status: str


class EligibilityOut(BaseModel):
    eligible: bool
    blocked_matters: list[dict[str, str]] = Field(default_factory=list)
    message: str
    overridden: bool = False
    override_reason: str | None = None


class RatifyIn(BaseModel):
    meeting_id: uuid.UUID | None = None


# --- Circulation ------------------------------------------------------------------


class CirculateIn(BaseModel):
    document_ids: list[uuid.UUID] | None = None
    person_ids: list[uuid.UUID] | None = None
    subject: str | None = Field(default=None, max_length=300)
    message: str | None = None
    send_email: bool = standard_field(default=True)  # a toggle, not PII
    invites_comments: bool = False


class CirculationRecipientOut(ORMModel):
    id: uuid.UUID
    person_id: uuid.UUID
    person_name: str | None = None
    email: str | None = pii_field()
    status: str
    sent_at: datetime | None
    viewed_at: datetime | None
    acknowledged_at: datetime | None
    resend_count: int


class CirculationOut(ORMModel):
    id: uuid.UUID
    meeting_id: uuid.UUID | None
    entity_id: uuid.UUID
    subject: str
    message: str | None
    document_ids: list[str] | None
    sent_at: datetime | None
    invites_comments: bool = False


class CirculationCommentOut(BaseModel):
    id: uuid.UUID
    person_id: uuid.UUID
    person_name: str | None = None
    comment: str
    created_at: datetime


class PortalCommentIn(BaseModel):
    comment: str = Field(min_length=1, max_length=4000)


class PortalCommentOut(BaseModel):
    comment: str
    created_at: datetime


# --- Certified true copies --------------------------------------------------------

PassageMode = Literal["board", "circular", "agm", "egm", "committee", "other"]


class CtcSignatory(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    designation: str | None = Field(default=None, max_length=140)
    din: str | None = restricted_field(default=None, max_length=8)


class CtcPrefillKeys(BaseModel):
    """The personal keys of GET /secretarial/ctcs/prefill, a plain dict: only these tags are
    read (``masked_as``, ``app/core/field_masking.py``)."""

    available_signatories: list[CtcSignatory] = Field(default_factory=list)


class CtcIssueIn(BaseModel):
    entity_id: uuid.UUID
    passage_mode: PassageMode
    resolution_text: str = Field(min_length=1)
    signatories: list[CtcSignatory] = Field(min_length=1)
    certified_on: date | None = None
    passed_on: date | None = None
    meeting_id: uuid.UUID | None = None
    circular_id: uuid.UUID | None = None
    place: str | None = Field(default=None, max_length=140)
    issued_to: str | None = Field(default=None, max_length=250)
    purpose: str | None = None
    supersedes_id: uuid.UUID | None = None
    superseded_reason: str | None = None


class CtcOut(ORMModel):
    id: uuid.UUID
    entity_id: uuid.UUID
    issuance_no: int
    passage_mode: str
    resolution_text: str
    passed_on: date | None
    certified_on: date
    place: str | None
    issued_to: str | None
    purpose: str | None
    # Stored as the composer sent them: name, designation, DIN.
    signatories: Annotated[list[dict[str, Any]] | None, MaskedAs(CtcSignatory)]
    document_id: uuid.UUID | None
    issued_at: datetime
    supersedes_id: uuid.UUID | None
    superseded_reason: str | None


class CtcEmailIn(BaseModel):
    to: list[str] = Field(min_length=1)
    message: str | None = None


# --- Portal (no login) ------------------------------------------------------------


class PortalDocumentOut(BaseModel):
    id: uuid.UUID
    title: str
    document_type: str


class PortalCirculationOut(BaseModel):
    entity_name: str
    subject: str
    message: str | None
    recipient_name: str
    status: str
    sent_at: datetime | None
    acknowledged_at: datetime | None
    documents: list[PortalDocumentOut]
    invites_comments: bool = False
    comments: list[PortalCommentOut] = []


class PortalConsentOut(BaseModel):
    entity_name: str
    title: str
    reference_no: str | None
    resolution_text: str
    description: str | None
    consent_rule: str
    expires_at: datetime | None
    recipient_name: str
    status: str
    responded_at: datetime | None
    circular_status: str


class PortalRespondIn(BaseModel):
    decision: Literal["consented", "declined", "abstained"]
    comments: str | None = None


# --- Financial facts & filings (Phase 4) ------------------------------------------


class FinancialFactsOut(BaseModel):
    fy: str
    source: str
    computed_at: datetime | None = None
    turnover: float | None = None
    net_profit: float | None = None
    net_worth: float | None = None
    paid_up_capital: float | None = None
    free_reserves: float | None = None
    securities_premium: float | None = None
    borrowings: float | None = None
    deposits: float | None = None


class FinancialFactsIn(BaseModel):
    fy: str = Field(pattern=r"^\d{4}-\d{2}$")
    turnover: Decimal | None = None
    net_profit: Decimal | None = None
    net_worth: Decimal | None = None
    paid_up_capital: Decimal | None = None
    free_reserves: Decimal | None = None
    securities_premium: Decimal | None = None
    borrowings: Decimal | None = None
    deposits: Decimal | None = None
    notes: str | None = None


class ApplicabilityCheckOut(BaseModel):
    rule_code: str
    title: str
    verdict: Literal["applies", "not_applicable", "unknown"]
    reasons: list[str]


class FilingCreate(BaseModel):
    entity_id: uuid.UUID
    form_code: str = Field(min_length=1, max_length=40)
    compliance_item_id: uuid.UUID | None = None
    fy: str | None = None
    srn: str | None = Field(default=None, max_length=40)
    filed_on: date | None = None
    status: Literal["prepared", "filed", "approved", "resubmission", "rejected"] = "prepared"
    filing_fee: Decimal | None = None
    additional_fee: Decimal | None = None
    meeting_id: uuid.UUID | None = None
    circular_id: uuid.UUID | None = None
    document_id: uuid.UUID | None = None
    challan_file_id: uuid.UUID | None = None
    filed_by: str | None = Field(default=None, max_length=200)
    notes: str | None = None


class FilingUpdate(BaseModel):
    srn: str | None = None
    filed_on: date | None = None
    status: Literal["prepared", "filed", "approved", "resubmission", "rejected"] | None = None
    filing_fee: Decimal | None = None
    additional_fee: Decimal | None = None
    challan_file_id: uuid.UUID | None = None
    filed_by: str | None = None
    notes: str | None = None


class FilingOut(ORMModel):
    id: uuid.UUID
    entity_id: uuid.UUID
    compliance_item_id: uuid.UUID | None
    form_code: str
    fy: str | None
    srn: str | None
    filed_on: date | None
    status: str
    filing_fee: Decimal | None
    additional_fee: Decimal | None
    meeting_id: uuid.UUID | None
    circular_id: uuid.UUID | None
    document_id: uuid.UUID | None
    challan_file_id: uuid.UUID | None
    filed_by: str | None
    notes: str | None
    due_on: date | None = None
    # Set on a filing raised automatically by an allotment — the thread back from
    # PAS-3 to the event that made it due.
    capital_event_id: uuid.UUID | None = None


class StatusHistoryOut(ORMModel):
    id: uuid.UUID
    from_status: str | None
    to_status: str
    reason: str | None
    changed_by: uuid.UUID | None
    creation: datetime


# --- Client portal (Phase 6) --------------------------------------------------------


class PortalClientObligationOut(BaseModel):
    title: str
    form_code: str | None
    fy: str
    due_on: date
    status: str
    # Computed rather than left to the page: a client should not have to compare a
    # date to today's to learn they are late.
    is_overdue: bool


class PortalClientFilingOut(BaseModel):
    form_code: str
    fy: str | None
    srn: str | None
    filed_on: date | None


class PortalClientOfficerOut(BaseModel):
    name: str
    # A DIN is Tier 3 like every other one in this module. It is genuinely on the
    # page here — a client looking at their own board sees their own directors'
    # numbers — but the tag is what stops it leaking into an audit snapshot.
    din: str | None = restricted_field(default=None)
    designation: str | None
    appointed_on: date | None


class PortalClientOverviewOut(BaseModel):
    """What a client sees when they open their link — the same figures the firm sees
    on its own calendar, because a portal that softened them would leave the firm
    trusting a screen that lies to their client."""

    entity_name: str
    registration_no: str | None
    viewer_name: str
    upcoming: list[PortalClientObligationOut]
    overdue_count: int
    recent_filings: list[PortalClientFilingOut]
    officers: list[PortalClientOfficerOut]
    document_count: int


class PortalClientDocumentOut(BaseModel):
    id: uuid.UUID
    title: str
    document_type: str | None
    document_date: date | None
    version: int
