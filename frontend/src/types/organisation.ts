// Organisations, team and advisors — mirrors backend app/schemas/organisation.py.
import type { Constitution, Service } from "@/types/practice";

export type OrgType = "business" | "ca" | "cs" | "ca_cs";

export interface AccessProfile {
  key: string;
  label: string;
  description: string;
  // The roles the preset gives: a preset only fills in the Team grid.
  roles: string[];
  admin: boolean;
}

export interface AccessRole {
  name: string;
  description: string | null;
  module: string | null;
}

// One row of the Team grid: No access / User / Manager.
export interface AccessModule {
  key: string;
  label: string;
  manager: AccessRole | null;
  user: AccessRole | null;
  enabled: boolean;
}

export interface AccessOptions {
  // False for a practice: its team gets a profile (partner / staff), not the grid.
  grid: boolean;
  owner_role: string;
  modules: AccessModule[];
  extra_roles: AccessRole[];
  presets: AccessProfile[];
}

export type AccessLevel = "none" | "lookup" | "view" | "enter" | "manage" | "full";

export interface MemberAccess {
  user_id: string;
  full_name: string;
  owner: boolean;
  roles: string[];
  modules: { module: string; label: string; level: AccessLevel; doctypes: DoctypeAccess[] }[];
  sees_personal_data: string[];
  /** Areas where they see only the documents they raised (plan §20). */
  own_documents: DocumentArea[];
}

/** One row of a module's access: a document (draft → submitted → cancelled) or a list. */
export interface DoctypeAccess {
  doctype: string;
  actions: string[];
  document?: boolean;
}

/** What a set of roles would allow here, before saving (POST /organisation/access-preview, plan §21). */
export interface AccessPreview {
  company_name: string;
  owner: boolean;
  roles: {
    name: string;
    description: string | null;
    kind: string;
    /** This company uses its own copy of the role (Setup → Roles). */
    customised: boolean;
    /** What this role alone allows here, in plain words. */
    summary: string[];
    /** The other roles chosen already allow everything it does. */
    adds_nothing: boolean;
  }[];
  modules: {
    module: string;
    label: string;
    level: AccessLevel;
    doctypes: DoctypeAccess[];
    from_roles: string[];
    enabled: boolean;
  }[];
  no_access: string[];
  sees_personal_data: string[];
  warnings: string[];
}

export interface Organisation {
  company_id: string;
  name: string;
  org_type: OrgType;
  is_practice: boolean;
  my_profile: string | null;
  is_admin: boolean;
  acting_as_advisor: boolean;
  is_platform_admin: boolean;
  profiles: AccessProfile[];
  signup_open: boolean;
}

export interface SignupPayload {
  org_type: OrgType;
  org_name: string;
  first_name: string;
  last_name: string | null;
  email: string;
  password: string;
  // Saved unconfirmed; the person confirms it with a code under My reminders to sign in with it.
  mobile: string | null;
  constitution: Constitution;
  gstin: string | null;
  pan: string | null;
  services: Service[];
  source_system: string | null;
  signup_code: string | null;
  // A practice's emailed consent link: lets its recipient sign up even when sign-up is closed.
  consent_token?: string | null;
  // A business's emailed invitation to a practice not yet on OptiERP.
  practice_invite_token?: string | null;
}

export interface TeamMember {
  user_id: string;
  full_name: string;
  email: string;
  // The preset they match exactly, or "custom".
  profile: string | null;
  // Their roles here that Team manages.
  roles: string[];
  is_active: boolean;
  is_me: boolean;
  assigned_clients: number;
  // Added by an emailed invitation and not accepted yet (Phase 4).
  invite_status?: "pending" | "expired" | null;
  invite_sent?: boolean | null;
  own_documents: DocumentArea[];
}

export interface Advisor {
  engagement_id: string;
  firm_name: string | null;
  scope: string;
  status: string;
  summary: string[];
  people: string[];
  team: { name: string; email: string; access_level: ClientLevel }[];
  since: string | null;
  services: string[];
  services_recorded: boolean;
  consent_reference: string | null;
  firm_company_id: string | null;
  include_banking: boolean;
  ends_on: string | null;
}

export interface AdvisorPreview {
  firm_name: string | null;
  scope: string;
  summary: string[];
  message: string | null;
}

// --- access requests and consent (docs/CA_CS_ADVISOR_CONSENT_PLAN.md, Phase 1) ---

export type AccessRequestStatus = "pending" | "redeemed" | "refused" | "withdrawn" | "expired";

export interface AccessRequest {
  id: string;
  reference: string;
  business_name: string | null;
  recipient: string;
  services: string[];
  include_banking: boolean;
  status: AccessRequestStatus;
  sent_at: string;
  expires_at: string;
  decided_at: string | null;
  decided_reason: string | null;
  reminded_at: string | null;
  letter_sent: boolean | null;
}

export type ConsentState =
  | "open" | "authorised" | "awaiting_firm" | "refused" | "declined" | "withdrawn" | "expired" | "link_expired" | "replaced";

export interface ConsentPreview {
  state: ConsentState;
  firm_name: string;
  firm_kind: string;
  recipient: string;
  flow: string;
  business_name: string | null;
}

export interface ConsentDetails {
  request_reference: string;
  flow: string;
  firm_name: string;
  firm_kind: string;
  requested_by: string | null;
  firm_invited: boolean;
  recipient: string;
  message: string | null;
  services: { key: string; label: string; access: string }[];
  include_banking: boolean;
  banking_included: string;
  banking_excluded: string;
  always_excluded: string[];
  period: string;
  terms_version: string;
  terms_text: string;
  businesses: { company_id: string; name: string; gstin: string | null }[];
  expires_at: string;
}

export interface ConsentResult {
  state: ConsentState;
  reference: string | null;
  firm_name: string;
  client_name: string | null;
  engagement_id: string | null;
}

export interface PendingAdvisorRequest {
  id: string;
  reference: string;
  firm_name: string;
  firm_kind: string;
  services: string[];
  sent_at: string;
  expires_at: string;
  // practice_request: a practice asked. business_request / email_invite: your business asked, and
  // an owner's consent is awaited. Both can be answered in the app (Phase 4).
  flow: string;
  business_name: string | null;
  requested_by: string | null;
}

// What a practice member may do on one client (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §8).
export type ClientLevel = "view" | "prepare" | "full";

export const ACCESS_LEVEL_LABEL: Record<ClientLevel, string> = {
  view: "View",
  prepare: "Prepare",
  full: "Full",
};

export const ACCESS_LEVEL_HINT: Record<ClientLevel, string> = {
  view: "reads, prints and reports; changes nothing",
  prepare: "enters drafts; cannot submit, cancel or delete",
  full: "everything the client's access allows",
};

export interface ClientTeamMember {
  user_id: string;
  full_name: string;
  email: string;
  profile: string | null;
  assigned: boolean;
  access_level: ClientLevel;
  max_level: ClientLevel;
}

export const ORG_TYPE_LABEL: Record<OrgType, string> = {
  business: "Business",
  ca: "Chartered Accountant practice",
  cs: "Company Secretary practice",
  ca_cs: "CA and CS practice",
};

// --- Phase 2: the business chooses (docs/CA_CS_ADVISOR_CONSENT_PLAN.md §6.1-6.6) ---

export type PracticeKind = "ca" | "cs" | "ca_cs";

export interface PracticeProfile {
  company_id: string;
  kind: PracticeKind;
  kind_label: string;
  display_name: string;
  city: string | null;
  state: string | null;
  icai_frn: string | null;
  icai_membership_no: string | null;
  icsi_membership_no: string | null;
  icsi_cop_no: string | null;
  services_offered: string[];
  accepting_clients: boolean;
  listed: boolean;
  can_be_listed: boolean;
  verified: boolean;
  verified_at: string | null;
  suspended?: boolean;
  suspended_reason?: string | null;
}

export interface AdminPractice extends PracticeProfile {
  partners: string[];
  open_reports: number;
}

// --- Phase 4: hardening ---

export interface CodeSent {
  sent_to: string;
  expires_at: string;
}

export interface AbuseReport {
  id: string;
  created: string;
  firm_company_id: string;
  firm_name: string;
  reporter: string;
  reason: string | null;
  request_reference: string | null;
  resolution: "dismissed" | "suspended" | null;
  resolution_note: string | null;
  resolved_at: string | null;
}

export interface DirectoryEntry {
  company_id: string;
  display_name: string;
  kind: PracticeKind;
  kind_label: string;
  city: string | null;
  state: string | null;
  icai_frn: string | null;
  icai_membership_no: string | null;
  icsi_membership_no: string | null;
  icsi_cop_no: string | null;
  services_offered: string[];
  accepting_clients: boolean;
  verified: boolean;
}

export interface Appointment {
  id: string;
  reference: string;
  flow: string;
  amends: boolean;
  firm_name: string;
  firm_kind: string;
  firm_invited: boolean;
  services: string[];
  include_banking: boolean;
  status: string;
  stage: "awaiting_consent" | "awaiting_firm" | null;
  requested_by: string | null;
  sent_at: string;
  expires_at: string;
  decided_reason: string | null;
}

export interface IncomingRequest {
  id: string;
  reference: string;
  business_name: string;
  amends: boolean;
  services: string[];
  include_banking: boolean;
  access: string[];
  message: string | null;
  consented_by: string | null;
  consented_at: string | null;
  consent_reference: string | null;
  received_at: string;
  expires_at: string;
}

export interface PracticeInvitePreview {
  state: "open" | "claimed" | "closed" | "link_expired";
  business_name: string;
  services: string[];
  invited_email: string;
  invited_kind: PracticeKind;
}

// Customising a built-in role for this company (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §6).
export interface CustomRole {
  name: string;
  description: string | null;
  kind: string;
  module: string | null;
  level: string | null;
  customised: boolean;
  customised_at: string | null;
  holders: number;
  new_count: number;
}

export interface RoleRow {
  doctype: string;
  module: string;
  actions: string[];
  default: string[];
  current: string[];
  differs: boolean;
  new: boolean;
  needs_read: string[];
  sensitive: boolean;
}

export interface CustomRoleDetail extends CustomRole {
  note: string | null;
  summary: string[];
  rows: RoleRow[];
  modules: Record<string, string>;
}

/** Own documents only (plan §20): an area where someone sees only the documents they raised. */
export type DocumentArea = "selling" | "buying";
export const DOCUMENT_AREAS: { key: DocumentArea; label: string; documents: string }[] = [
  { key: "selling", label: "Sales documents", documents: "quotations, sales orders, delivery notes and sales invoices" },
  { key: "buying", label: "Purchase documents",
    documents: "material requests, RFQs, supplier quotations, purchase orders, receipts and invoices" },
];

