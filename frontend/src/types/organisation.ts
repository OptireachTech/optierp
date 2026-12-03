// Organisations, team and advisors — mirrors backend app/schemas/organisation.py.
import type { Constitution, Service } from "@/types/practice";

export type OrgType = "business" | "ca" | "cs" | "ca_cs";

export interface AccessProfile {
  key: string;
  label: string;
  description: string;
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
  profile: string | null;
  is_active: boolean;
  is_me: boolean;
  assigned_clients: number;
  // Added by an emailed invitation and not accepted yet (Phase 4).
  invite_status?: "pending" | "expired" | null;
  invite_sent?: boolean | null;
}

export interface Advisor {
  engagement_id: string;
  firm_name: string | null;
  scope: string;
  status: string;
  summary: string[];
  people: string[];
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

export interface ClientTeamMember {
  user_id: string;
  full_name: string;
  email: string;
  profile: string | null;
  assigned: boolean;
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
