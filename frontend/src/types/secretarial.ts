// Module 13 — Company Secretarial & Governance.
// "Entity" here is the company or LLP whose statutory record we keep — never the
// tenant Company, which is the account the data belongs to.

export type EntityKind = "company" | "llp";
export type TenantProfile = "practice" | "business";
// "ledger_write" is the one write-capable rung, and it is only selectable on an
// accounting- or both-scoped grant — enforced in the service layer and by a DB
// CHECK constraint, not by this type.
export type FinancialAccess =
  | "none"
  | "derived_only"
  | "reports_read"
  | "ledger_read"
  | "ledger_write";

// Which professional relationship a grant represents, and therefore which half of
// secretarial_access/financial_access actually projects anything.
export type EngagementScope = "secretarial" | "accounting" | "both";

// Which side proposed the relationship. Access still only ever goes live through an
// act of the client; this records who asked.
export type InvitationSide = "client" | "firm";
export type RoleType =
  | "director"
  | "designated_partner"
  | "partner"
  | "kmp"
  | "auditor"
  | "secretary";

export interface SecretarialSettings {
  id: string;
  company_id: string;
  profile: TenantProfile;
  practice_name: string | null;
  practice_registration_no: string | null;
  default_financial_access: FinancialAccess;
  reminder_offsets: number[] | null;
}

export interface SecretarialEntity {
  id: string;
  entity_name: string;
  kind: EntityKind;
  entity_class: string;
  cin: string | null;
  llpin: string | null;
  status: string;
  is_listed: boolean;
  incorporated_on: string | null;
  linked_company_id: string | null;
}

export interface EntityDetail extends SecretarialEntity {
  company_id: string;
  pan: string | null;
  tan: string | null;
  gstin: string | null;
  fy_end_mmdd: string;
  registered_office: Record<string, unknown> | null;
  email: string | null;
  phone: string | null;
  website: string | null;
  notes: string | null;
}

export interface Person {
  id: string;
  full_name: string;
  din: string | null;
  pan: string | null;
  email: string | null;
  mobile: string | null;
  kyc_status: string;
  is_disqualified: boolean;
  is_body_corporate: boolean;
}

export interface Appointment {
  id: string;
  entity_id: string;
  person_id: string;
  person_name: string | null;
  role_type: RoleType;
  designation: string | null;
  appointed_on: string;
  ceased_on: string | null;
  cessation_reason: string | null;
  is_signing: boolean;
  is_chairperson: boolean;
}

export interface PersonEntityLink {
  entity_id: string;
  entity_name: string;
  role_type: string;
  designation: string | null;
  appointed_on: string;
  ceased_on: string | null;
}

export interface ComplianceItem {
  id: string;
  entity_id: string;
  entity_name: string | null;
  rule_code: string;
  title: string;
  form_code: string | null;
  act_section: string | null;
  fy: string;
  due_on: string;
  status: string;
  assigned_to_user_id: string | null;
  completed_on: string | null;
  srn: string | null;
  filed_on: string | null;
  notes: string | null;
  days_to_due: number | null;
}

export interface ComplianceRule {
  id: string;
  code: string;
  version: number;
  title: string;
  description: string | null;
  act: string | null;
  section: string | null;
  form_code: string | null;
  authority: string;
  basis: string;
  source_ref: string | null;
  review_status: string;
  reviewer_name: string | null;
  reviewed_on: string | null;
  is_active: boolean;
  is_system: boolean;
  /** When this version may be used. */
  effective_from?: string | null;
  /** The day the law this wording states was last checked. */
  law_as_at?: string | null;
  /** Set once an amended version has been published in its place. */
  superseded_by_id?: string | null;
}

export interface GenerateCalendarResult {
  fy: string;
  entities_processed: number;
  rules_evaluated: number;
  items_created: number;
  items_refreshed: number;
  items_skipped_not_applicable: number;
  unpublished_rules_ignored: number;
  /** Rows created because a threshold could not be evaluated, not because it was met. */
  applicability_unknown: number;
}

export interface Engagement {
  id: string;
  client_company_id: string;
  firm_company_id: string;
  entity_id: string;
  entity_name: string | null;
  firm_name: string | null;
  client_name: string | null;
  secretarial_access: string;
  financial_access: FinancialAccess;
  include_banking: boolean;
  scope: EngagementScope;
  status: string;
  starts_on: string | null;
  ends_on: string | null;
  ended_reason: string | null;
  suspended_at: string | null;
  suspended_reason: string | null;
  initiated_by: InvitationSide;
  projected_roles: string[] | null;
  granted_user_ids: string[] | null;
}

export interface AccessSummary {
  secretarial: string;
  financial: string;
  banking: string;
  warnings: string[];
}

// --- Phase 6: practice operations -------------------------------------------------

export type TaskStatus = "open" | "in_progress" | "blocked" | "done" | "cancelled";
export type TaskPriority = "low" | "normal" | "high" | "urgent";

export interface SecretarialTask {
  id: string;
  creation: string;
  /** Null for practice-level work that spans entities or precedes one existing. */
  entity_id: string | null;
  entity_name: string | null;
  /** The obligation this work is for, when there is one. The calendar, not this
   *  card, stays the record of what is due. */
  item_id: string | null;
  title: string;
  description: string | null;
  task_type: string | null;
  status: TaskStatus;
  priority: TaskPriority;
  assigned_to_user_id: string | null;
  due_on: string | null;
  started_on: string | null;
  completed_on: string | null;
  blocked_reason: string | null;
  notes: string | null;
  checklist_done: number;
  checklist_total: number;
}

export interface ChecklistItem {
  id: string;
  task_id: string;
  seq: number;
  label: string;
  /** The timing the step is governed by — the part of a checklist worth more than
   *  a to-do list. */
  statutory_note: string | null;
  is_done: boolean;
  done_at: string | null;
  done_by: string | null;
}

export interface TaskTemplate {
  code: string;
  title: string;
  matches_rule_codes: string[];
  item_count: number;
}

export interface SecretarialApproval {
  id: string;
  creation: string;
  action: string;
  doctype: string;
  document_id: string;
  entity_id: string | null;
  // `approved` = granted and not yet relied on; `used` = granted, then relied on.
  status: "pending" | "approved" | "used" | "rejected" | "withdrawn";
  requested_by: string | null;
  requested_reason: string | null;
  decided_by: string | null;
  decided_at: string | null;
  decision_note: string | null;
  summary: string | null;
}

/** One thing a delegated firm did. `what` is already plain words — a doctype name,
 *  or a label like "General ledger" for a coarse read — so the screen never has to
 *  translate an enum for the person who most needs to understand it. */
export interface AccessActivityRow {
  at: string;
  action: string;
  what: string;
  document_id: string | null;
  user_id: string | null;
}

export interface EngagementInvitation {
  id: string;
  issued_by_company_id: string;
  issued_by_name: string | null;
  side: InvitationSide;
  entity_id: string | null;
  entity_name: string | null;
  scope: EngagementScope;
  secretarial_access: string;
  financial_access: FinancialAccess;
  include_banking: boolean;
  status: string;
  expires_at: string;
  redeemed_at: string | null;
  engagement_id: string | null;
  message: string | null;
}

/** The only response that ever carries the code — it is stored hashed, so this is
 *  the one chance to copy it. */
export interface EngagementInvitationIssued {
  invitation: EngagementInvitation;
  code: string;
  access_summary: AccessSummary;
}

export interface EngagementInvitationPreview {
  side: InvitationSide;
  issued_by_name: string | null;
  entity_name: string | null;
  scope: EngagementScope;
  expires_at: string;
  message: string | null;
  /** True for a firm's request: the client has to say which entity it covers. */
  needs_entity_choice: boolean;
  access_summary: AccessSummary;
}

// --- Handing a managed client their own account ------------------------------------

export type TransferOfferStatus = "pending" | "accepted" | "withdrawn" | "expired";

export interface TransferOffer {
  id: string;
  from_company_id: string;
  from_name: string | null;
  entity_id: string;
  entity_name: string | null;
  keep_access: boolean;
  financial_access: FinancialAccess;
  expires_at: string;
  status: TransferOfferStatus;
  accepted_at: string | null;
  accepted_by_company_id: string | null;
  message: string | null;
  /** What actually moved, recorded on the offer once it is accepted. */
  result: {
    rows_moved: Record<string, number>;
    persons_copied: number;
    persons_reused: number;
    persons_removed: number;
    attachments: number;
  } | null;
}

/** Returned once, at creation: only a hash of the code is stored. */
export interface TransferOfferIssued extends TransferOffer {
  code: string;
}

export interface TransferOfferPreview {
  from_name: string | null;
  entity_name: string | null;
  expires_at: string;
  message: string | null;
  /** Record counts by plain-language label, e.g. { officers: 3, meetings: 12 }. */
  counts: Record<string, number>;
  firm_keeps_access: boolean;
  access_summary: string;
  /** Set when accepting cannot currently succeed. Shown, not thrown. */
  warning: string | null;
}

export interface TransferAcceptResult {
  entity_id: string;
  entity_name: string | null;
  from_company_id: string;
  engagement_id: string | null;
  moved: Record<string, number>;
  persons_copied: number;
  persons_reused: number;
  attachments: number;
  message: string;
}

export interface PracticeClient {
  id: string;
  entity_id: string;
  owner_company_id: string;
  engagement_id: string | null;
  relationship_type: "own" | "managed" | "delegated";
  entity_name: string;
  entity_kind: string;
  registration_no: string | null;
  onboarding_state: string;
  billable: boolean;
  assigned_to_user_id: string | null;
  next_due_on: string | null;
  overdue_count: number;
  open_item_count: number;
  last_activity_at: string | null;
}

export interface RegisterMeta {
  slug: string;
  label: string;
}

export interface SecretarialWorkspaceStats {
  profile: TenantProfile;
  entity_count: number;
  cards: { label: string; value: number; format: string }[];
  chart_title: string;
  trend_format: string;
  trend: { label: string; value: number }[];
  currency: string;
}

// --- Phase 2: document engine -----------------------------------------------------

export interface ContentPack {
  id: string;
  code: string;
  version: number;
  title: string;
  event_type: string;
  applies_to_kinds: string[] | null;
  variables: { name: string; source?: string; required?: boolean; label?: string; type?: string }[] | null;
  compliance_meta: Record<string, unknown> | null;
  source_ref: string | null;
  review_status: string;
  reviewer_name: string | null;
  reviewed_on: string | null;
  is_system: boolean;
  fragments: Record<string, unknown> | null;
}

export interface SecretarialDocument {
  id: string;
  entity_id: string;
  title: string;
  document_type: string;
  fragment: string;
  pack_code: string | null;
  pack_version: number | null;
  status: string;
  document_date: string | null;
  version: number;
  is_current: boolean;
  change_summary: string | null;
  root_id: string | null;
  creation: string;
}

export interface DocumentDetail extends SecretarialDocument {
  resolved_blocks: Record<string, unknown>[] | null;
  generation_inputs: Record<string, unknown> | null;
  compliance_meta: Record<string, unknown> | null;
  source_doctype: string | null;
  source_id: string | null;
}

// --- Phase 3: meetings ------------------------------------------------------------

export type MeetingType = "board" | "agm" | "egm" | "committee" | "partners";

export interface Meeting {
  id: string;
  entity_id: string;
  meeting_type: string;
  serial_no: number | null;
  title: string | null;
  fy: string;
  scheduled_at: string;
  held_at: string | null;
  venue: string | null;
  status: string;
  notice_due_on: string | null;
  notice_sent_on: string | null;
  minutes_signed_on: string | null;
  minutes_entry_no: number | null;
  minutes_page_from: number | null;
  minutes_page_to: number | null;
  quorum_met: boolean | null;
  entity_name: string | null;
}

export interface AgendaItem {
  id: string;
  meeting_id: string;
  seq: number;
  title: string;
  body: string | null;
  resolution_text: string | null;
  resolution_kind: string | null;
  business?: string | null;
  explanatory_statement?: string | null;
  source: string;
  pack_code?: string | null;
  circular_id: string | null;
  is_passed: boolean | null;
  // What became of the item; is_passed is kept in step for a resolution.
  outcome?: AgendaOutcome | null;
  // Board and committee meetings: directors interested in the item (s.184(2)).
  interests?: AgendaInterest[] | null;
  // Board and committee meetings: directors who dissented or abstained (s.118(4)(b)).
  dissents?: AgendaDissent[] | null;
  // General meetings: how the resolution was voted on and the votes cast (s.114).
  votes?: AgendaVotes | null;
}

export interface AgendaVotes {
  method: "show_of_hands" | "poll" | "e_voting" | "e_voting_and_poll" | "postal_ballot";
  votes_for: number;
  votes_against: number;
  invalid: number;
}

export type AgendaOutcome = "passed" | "not_passed" | "noted" | "deferred" | "withdrawn";

export interface AgendaInterest {
  person_id: string;
  withdrew: boolean;
  nature?: string | null;
}

export interface AgendaDissent {
  person_id: string;
  kind: "dissent" | "abstain";
}

export interface LibraryEntry {
  code: string;
  version: number;
  title: string;
  category: string;
  meeting_types: string[];
  resolution_kind: string | null;
  business: string | null;
  agenda_title: string;
  circulation: boolean | null;
  classes: string[] | null;
  class_note: string | null;
  mgt14: string | null;
  act_sections: string[];
  triggered_filings: string[];
  variables: { name: string; label: string; required: boolean; hint?: string }[];
  has_statement: boolean;
  source_ref: string | null;
  law_as_at: string | null;
  reviewer_name: string | null;
  reviewed_on: string | null;
  does_not_fit: string | null;
}

export interface LibraryListing {
  items: LibraryEntry[];
  categories: string[];
  awaiting_review: number;
}

export interface Attendance {
  id: string;
  person_id: string;
  person_name: string | null;
  status: string;
  joined_via: string | null;
  is_chairperson: boolean;
  remarks: string | null;
}

export interface CirculationRecipient {
  id: string;
  person_id: string;
  person_name: string | null;
  email: string | null;
  status: string;
  sent_at: string | null;
  viewed_at: string | null;
  acknowledged_at: string | null;
  resend_count: number;
}

export interface Circulation {
  id: string;
  meeting_id: string | null;
  entity_id: string;
  subject: string;
  message: string | null;
  document_ids: string[] | null;
  sent_at: string | null;
}

// --- Phase 3: circular resolutions ------------------------------------------------

export interface Circular {
  id: string;
  entity_id: string;
  title: string;
  reference_no: string | null;
  consent_rule: string;
  status: string;
  fy: string | null;
  circulated_at: string | null;
  expires_at: string | null;
  decided_at: string | null;
  ratified_meeting_id: string | null;
}

export interface CircularDetail extends Circular {
  description: string | null;
  resolution_text: string;
  eligibility_result: Record<string, unknown> | null;
}

export interface ConsentResponse {
  id: string;
  person_id: string;
  person_name: string | null;
  status: string;
  is_interested: boolean;
  sent_at: string | null;
  viewed_at: string | null;
  responded_at: string | null;
  comments: string | null;
}

export interface CircularTally {
  rule: string;
  entitled: number;
  interested_excluded: number;
  consented: number;
  declined: number;
  abstained: number;
  pending: number;
  needed: number;
  reached: boolean;
  impossible: boolean;
  expires_at: string | null;
  status: string;
}

export interface Eligibility {
  eligible: boolean;
  blocked_matters: { matter: string; reference: string; matched: string }[];
  message: string;
  overridden: boolean;
  override_reason: string | null;
}

// --- Phase 3: certified true copies -----------------------------------------------

export interface CtcSignatory {
  name: string;
  designation: string | null;
  din: string | null;
}

export interface Ctc {
  id: string;
  entity_id: string;
  issuance_no: number;
  passage_mode: string;
  resolution_text: string;
  passed_on: string | null;
  certified_on: string;
  place: string | null;
  issued_to: string | null;
  purpose: string | null;
  signatories: CtcSignatory[] | null;
  document_id: string | null;
  issued_at: string;
  supersedes_id: string | null;
  superseded_reason: string | null;
}

// --- Phase 4: filings -------------------------------------------------------------

export interface Filing {
  id: string;
  entity_id: string;
  compliance_item_id: string | null;
  form_code: string;
  fy: string | null;
  srn: string | null;
  filed_on: string | null;
  status: string;
  filing_fee: string | null;
  additional_fee: string | null;
  meeting_id: string | null;
  circular_id: string | null;
  document_id: string | null;
  challan_file_id: string | null;
  filed_by: string | null;
  notes: string | null;
}

export interface FinancialFacts {
  fy: string;
  source: string;
  computed_at: string | null;
  turnover: number | null;
  net_profit: number | null;
  net_worth: number | null;
  paid_up_capital: number | null;
  free_reserves: number | null;
  securities_premium: number | null;
  borrowings: number | null;
  deposits: number | null;
}

export interface ApplicabilityCheck {
  rule_code: string;
  title: string;
  verdict: "applies" | "not_applicable" | "unknown";
  reasons: string[];
}

// --- Director portal (no login) ---------------------------------------------------

export interface PortalDocument {
  id: string;
  title: string;
  document_type: string;
}

export interface PortalCirculation {
  entity_name: string;
  subject: string;
  message: string | null;
  recipient_name: string;
  status: string;
  sent_at: string | null;
  acknowledged_at: string | null;
  documents: PortalDocument[];
  invites_comments: boolean;
  comments: { comment: string; created_at: string }[];
}

export interface CirculationComment {
  id: string;
  person_id: string;
  person_name: string | null;
  comment: string;
  created_at: string;
}

export interface PortalConsent {
  entity_name: string;
  title: string;
  reference_no: string | null;
  resolution_text: string;
  description: string | null;
  consent_rule: string;
  expires_at: string | null;
  recipient_name: string;
  status: string;
  responded_at: string | null;
  circular_status: string;
}

// The register-of-members row, typed where a screen needs to reason about a member
// rather than just render a generic register grid.
export interface MemberRow {
  id: string;
  entity_id: string;
  member_name: string;
  folio_no: string;
  member_type: string;
  person_id: string | null;
  shareholder_id: string | null;
  pan: string | null;
  share_class: string | null;
  shares_held: string;
  nominal_value: string | null;
  holding_as_on: string | null;
  joined_on: string | null;
  ceased_on: string | null;
  is_beneficial_owner: boolean;
  notes: string | null;
}

// --- Capital (Phase 5) ------------------------------------------------------------

export interface ShareCertificate {
  id: string;
  entity_id: string;
  certificate_no: number;
  member_id: string | null;
  holder_name: string;
  folio_no: string | null;
  share_class: string;
  no_of_shares: string;
  face_value: string | null;
  amount_paid_up: string | null;
  distinctive_from: number;
  distinctive_to: number;
  issue_type: "original" | "duplicate" | "renewed" | "split" | "consolidation";
  issued_on: string | null;
  deferred: boolean;
  status: "issued" | "cancelled" | "surrendered";
  cancelled_on: string | null;
  cancelled_reason: string | null;
  supersedes_id: string | null;
  capital_event_id: string | null;
  document_id: string | null;
  notes: string | null;
  creation: string;
}

export interface ShareTransfer {
  id: string;
  entity_id: string;
  instrument_no: number;
  share_transfer_id: string | null;
  transferor_member_id: string | null;
  transferee_member_id: string | null;
  transferor_name: string;
  transferee_name: string;
  transferor_folio: string | null;
  transferee_folio: string | null;
  share_class: string;
  no_of_shares: string;
  face_value: string | null;
  consideration: string;
  stamp_duty: string | null;
  executed_on: string;
  lodged_on: string | null;
  /** "demat" once Rule 9A/9B is in force: no SH-4 and no certificate. */
  mode: "physical" | "demat";
  depository_ref: string | null;
  /** "SH-4/3" or "Demat/3". */
  instrument_label: string;
  distinctive_from: number | null;
  distinctive_to: number | null;
  board_meeting_id: string | null;
  circular_id: string | null;
  approved_on: string | null;
  surrendered_certificate_id: string | null;
  issued_certificate_id: string | null;
  document_id: string | null;
  status: "draft" | "board_approved" | "issued_posted" | "reverted";
  posted_on: string | null;
  reverted_on: string | null;
  reverted_reason: string | null;
  notes: string | null;
  creation: string;
}

export type CapitalEventType =
  | "right_issue"
  | "private_placement"
  | "preferential_allotment"
  | "esop_grant"
  | "esop_exercise"
  | "bonus_issue"
  | "buyback"
  | "dividend"
  | "capital_increase";

export interface CapitalEvent {
  id: string;
  entity_id: string;
  event_type: CapitalEventType;
  title: string;
  fy: string | null;
  board_meeting_id: string | null;
  general_meeting_id: string | null;
  circular_id: string | null;
  /** Set on an ESOP exercise: the grant it was taken up under. */
  parent_event_id?: string | null;
  share_class: string | null;
  shares_offered: string | null;
  shares_allotted: string | null;
  face_value: string | null;
  price_per_share: string | null;
  premium_per_share: string | null;
  total_amount: string | null;
  dividend_per_share: string | null;
  offer_on: string | null;
  record_on: string | null;
  closes_on: string | null;
  allotted_on: string | null;
  paid_up_before: string | null;
  paid_up_after: string | null;
  authorised_capital: string | null;
  allottees: Array<Record<string, unknown>> | null;
  solvency_check: Record<string, unknown> | null;
  filing_id: string | null;
  document_id: string | null;
  status: "draft" | "approved" | "allotted" | "cancelled";
  notes: string | null;
  creation: string;
}

export interface CapTableRow {
  member_id: string | null;
  holder_name: string;
  folio_no: string | null;
  share_class: string;
  shares: string;
  pct: string | null;
  certificates: number;
  distinctive_ranges: string[];
  /** Set when the table comes from the register of members (source "members"). */
  demat_shares?: string | null;
  physical_shares?: string | null;
}

export interface CapTable {
  entity_id: string;
  source: "ledger" | "register" | "opening" | "members";
  total_shares: string;
  rows: CapTableRow[];
  unissued_from: number | null;
  notes: string[];
}

export interface S186Limit {
  id: string | null;
  entity_id: string;
  fy: string;
  paid_up_capital: string | null;
  free_reserves: string | null;
  securities_premium: string | null;
  limit_sixty_pct: string | null;
  limit_hundred_pct: string | null;
  effective_limit: string | null;
  special_resolution_meeting_id: string | null;
  special_resolution_on: string | null;
  special_resolution_amount?: string | null;
  approved_limit?: string | null;
  source: string;
  computed_on: string | null;
  gaps: string[] | null;
  notes: string | null;
  exposure: string | null;
  headroom: string | null;
  verdict: "within" | "exceeded" | "lifted" | "unknown";
}

export interface S186Entry {
  id: string;
  entity_id: string;
  entry_type: "loan" | "guarantee" | "security" | "investment";
  fy: string | null;
  party_name: string;
  party_cin: string | null;
  party_relation: string | null;
  amount: string;
  rate_of_interest: string | null;
  purpose: string | null;
  security_details: string | null;
  made_on: string;
  due_on: string | null;
  repaid_on: string | null;
  board_meeting_id: string | null;
  special_resolution_meeting_id: string | null;
  limit_check: Record<string, unknown> | null;
  status: "outstanding" | "repaid" | "invoked" | "written_off";
  notes: string | null;
  creation: string;
}

export interface DividendCheck {
  entity_id: string;
  fy: string;
  current_profit: string | null;
  accumulated_profit: string | null;
  accumulated_losses: string | null;
  depreciation_provided: boolean | null;
  distributable: string | null;
  proposed: string | null;
  verdict: "ok" | "exceeded" | "unknown";
  reasons: string[];
  source: string;
}

// --- Phase 6: client portal and MCA import ----------------------------------------

/** Someone at a client who can see their own records. Deliberately *not* a user
 *  account: no password, no role, no ability to switch company. */
export interface ClientPortalUser {
  id: string;
  entity_id: string;
  email: string;
  full_name: string | null;
  /** Display only — every portal user sees exactly the same read-only view. */
  role_label: string | null;
  is_active: boolean;
  invited_at: string | null;
  last_seen_at: string | null;
  revoked_at: string | null;
  notes: string | null;
}

/** What a source said about MCA data, and when. `applied_at` is what separates
 *  "we have this" from "we have acted on this". */
export interface McaSnapshot {
  id: string;
  entity_id: string | null;
  kind: "company_master" | "director_data";
  source: "manual" | "excel" | "provider";
  cin: string | null;
  din: string | null;
  row_count: number;
  file_name: string | null;
  note: string | null;
  captured_at: string;
  applied_at: string | null;
  applied_by: string | null;
  rows?: Record<string, unknown>[];
}
