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
}

export interface AdvisorPreview {
  firm_name: string | null;
  scope: string;
  summary: string[];
  message: string | null;
}

export interface ConnectionCode {
  code: string;
  expires_at: string | null;
  scope: string;
  summary: string;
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
