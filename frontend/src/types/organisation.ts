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
}

export interface TeamMember {
  user_id: string;
  full_name: string;
  email: string;
  profile: string | null;
  is_active: boolean;
  is_me: boolean;
  assigned_clients: number;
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

export type ConsentState = "open" | "authorised" | "refused" | "withdrawn" | "expired" | "link_expired" | "replaced";

export interface ConsentPreview {
  state: ConsentState;
  firm_name: string;
  firm_kind: string;
  recipient: string;
}

export interface ConsentDetails {
  request_reference: string;
  firm_name: string;
  firm_kind: string;
  recipient: string;
  message: string | null;
  services: { key: string; label: string; access: string }[];
  shared_access_note: string;
  shared_access_services: string[];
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
