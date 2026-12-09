// Practice workspace store: the firm, its clients, and moving between the firm and a
// client's records.
//
// A client's books are a separate company (tenant), so "open books" switches the session
// into it; the firm is remembered so a banner can say where you are and take you back.
// A client's secretarial record lives in the firm's own company, so "open secretarial"
// makes sure we are in the firm, selects the client's entity and opens the module.

import { defineStore } from "pinia";
import { api } from "@/api/client";
import { useAuthStore } from "@/stores/auth";
import { useOrganisationStore } from "@/stores/organisation";
import { useSecretarialStore } from "@/stores/secretarial";
import type { ClientTeamMember, AccessRequest } from "@/types/organisation";
import type {
  Checklist,
  ChecklistItem,
  FirmProfile,
  OpenTargets,
  PracticeClient,
  PracticeClientCreate,
  TieOut,
} from "@/types/practice";

const HOME_KEY = "optireach.practiceHome";
const GUIDE_KEY = "optireach.onboardingGuide";

/** The checklist item someone left the checklist to do: shown in the banner with the way
 *  back. Session-only (sessionStorage): a new tab or a new day starts without it. */
export interface OnboardingGuide {
  clientId: string;
  clientName: string;
  itemTitle: string;
  /** Where "back" goes: /getting-started for a business's own list, else the client page. */
  returnTo: string;
  self: boolean;
}

function readGuide(): OnboardingGuide | null {
  try {
    const raw = sessionStorage.getItem(GUIDE_KEY);
    return raw ? (JSON.parse(raw) as OnboardingGuide) : null;
  } catch {
    return null;
  }
}

export interface PracticeVisit {
  firmCompanyId: string;
  firmName: string | null;
  clientId: string;
  clientName: string;
  /** The client company the session was switched into — restored after a page reload. */
  companyId?: string;
}

function readVisit(): PracticeVisit | null {
  try {
    const raw = localStorage.getItem(HOME_KEY);
    return raw ? (JSON.parse(raw) as PracticeVisit) : null;
  } catch {
    return null;
  }
}

export const usePracticeStore = defineStore("practice", {
  state: () => ({
    firm: null as FirmProfile | null,
    clients: [] as PracticeClient[],
    visit: readVisit(),
    guide: readGuide(),
    switching: false,
  }),

  getters: {
    /** True while the session is inside a client's books rather than the firm. */
    inClientBooks(state): boolean {
      const auth = useAuthStore();
      return !!state.visit && !!auth.companyId && auth.companyId !== state.visit.firmCompanyId;
    },
  },

  actions: {
    async loadFirm(): Promise<FirmProfile> {
      this.firm = (await api.get<FirmProfile>("/practice/firm")).data;
      return this.firm;
    },
    async saveFirm(firmType: string, firmName: string | null): Promise<void> {
      this.firm = (await api.put<FirmProfile>("/practice/firm", { firm_type: firmType, firm_name: firmName })).data;
      await useSecretarialStore().load(true);
    },
    async loadClients(): Promise<void> {
      this.clients = (await api.get<PracticeClient[]>("/practice/clients")).data;
    },
    async createClient(payload: PracticeClientCreate): Promise<PracticeClient> {
      const created = (await api.post<PracticeClient>("/practice/clients", payload)).data;
      await this.loadClients();
      return created;
    },
    async getClient(id: string): Promise<PracticeClient> {
      return (await api.get<PracticeClient>(`/practice/clients/${id}`)).data;
    },
    async updateClient(id: string, patch: Partial<PracticeClient>): Promise<PracticeClient> {
      return (await api.patch<PracticeClient>(`/practice/clients/${id}`, patch)).data;
    },
    async checklist(id: string): Promise<Checklist> {
      return (await api.get<Checklist>(`/practice/clients/${id}/checklist`)).data;
    },
    async answer(id: string, item: ChecklistItem, status: string | null, note: string | null): Promise<Checklist> {
      return (await api.put<Checklist>(`/practice/clients/${id}/checklist/${item.key}`, { status, note })).data;
    },
    async latestTieOut(id: string): Promise<TieOut | null> {
      return (await api.get<TieOut | null>(`/practice/clients/${id}/tie-outs/latest`)).data ?? null;
    },
    async runTieOut(id: string, asOf: string, file: File): Promise<TieOut> {
      const content = await fileToBase64(file);
      return (
        await api.post<TieOut>(`/practice/clients/${id}/tie-outs`, {
          as_of_date: asOf,
          file_name: file.name,
          content_base64: content,
        })
      ).data;
    },

    /** Ask the server where this client's records live (and get access if a partner lacks it). */
    async openTargets(client: PracticeClient): Promise<OpenTargets> {
      return (await api.post<OpenTargets>(`/practice/clients/${client.id}/open`)).data;
    },

    /** Switch the session into ``companyId`` on behalf of ``client``, remembering the way back. */
    async switchInto(client: PracticeClient, companyId: string): Promise<void> {
      const auth = useAuthStore();
      const firmCompanyId = this.visit?.firmCompanyId ?? auth.companyId;
      if (!firmCompanyId) return;
      if (auth.companyId === companyId) return; // a business's own records: nothing to switch
      this.switching = true;
      try {
        await auth.switchCompany(companyId);
        this.visit = {
          firmCompanyId,
          firmName: this.firm?.firm_name ?? null,
          clientId: client.id,
          clientName: client.client_name,
          companyId,
        };
        localStorage.setItem(HOME_KEY, JSON.stringify(this.visit));
        await useSecretarialStore().load(true);
        await useOrganisationStore().load(true);
      } finally {
        this.switching = false;
      }
    },

    /** Open the client's books: a managed client's own company, or a connected business's. */
    async enterBooks(client: PracticeClient): Promise<void> {
      const targets = await this.openTargets(client);
      if (!targets.books_company_id) return;
      await this.switchInto(client, targets.books_company_id);
    },

    /** Open the client's secretarial record: in our own company for a managed client, in the
     *  business's company for a connected one. */
    async enterSecretarial(client: PracticeClient): Promise<void> {
      const targets = await this.openTargets(client);
      if (!targets.secretarial_entity_id || !targets.secretarial_company_id) return;
      const auth = useAuthStore();
      if (targets.secretarial_company_id === (this.visit?.firmCompanyId ?? auth.companyId)) {
        await this.backToFirm();
      } else {
        await this.switchInto(client, targets.secretarial_company_id);
      }
      const secretarial = useSecretarialStore();
      await secretarial.load(true);
      secretarial.setEntity(targets.secretarial_entity_id);
    },

    /** Return the session to the firm's company. */
    async backToFirm(): Promise<void> {
      if (!this.visit) return;
      const auth = useAuthStore();
      if (auth.companyId !== this.visit.firmCompanyId) {
        this.switching = true;
        try {
          await auth.switchCompany(this.visit.firmCompanyId);
          await useSecretarialStore().load(true);
          await useOrganisationStore().load(true);
        } finally {
          this.switching = false;
        }
      }
      this.visit = null;
      localStorage.removeItem(HOME_KEY);
    },

    /**
     * A page reload re-issues the token for the user's *default* company (the firm), so a
     * partner who pressed F5 inside a client's books would silently be back in their own
     * firm's books while the screen still looked like the client's. Put them back where
     * they were. Called once by the shell, except on Practice pages (which belong to the firm).
     */
    async restoreVisit(): Promise<void> {
      const auth = useAuthStore();
      const target = this.visit?.companyId;
      if (!this.visit || !target || !auth.companyId) return;
      if (auth.companyId === target) return;
      if (auth.companyId !== this.visit.firmCompanyId) {
        this.forgetVisit(); // signed in somewhere else entirely: the visit is stale
        return;
      }
      this.switching = true;
      try {
        await auth.switchCompany(target);
        await useSecretarialStore().load(true);
        await useOrganisationStore().load(true);
      } catch {
        this.forgetVisit(); // access was withdrawn meanwhile: stay in the firm
      } finally {
        this.switching = false;
      }
    },

    forgetVisit(): void {
      this.visit = null;
      localStorage.removeItem(HOME_KEY);
      this.clearGuide();
    },

    startGuide(client: PracticeClient, itemTitle: string): void {
      const self = client.relationship === "self";
      this.guide = {
        clientId: client.id,
        clientName: client.client_name,
        itemTitle,
        returnTo: self ? "/getting-started" : `/practice/clients/${client.id}`,
        self,
      };
      sessionStorage.setItem(GUIDE_KEY, JSON.stringify(this.guide));
    },

    clearGuide(): void {
      this.guide = null;
      sessionStorage.removeItem(GUIDE_KEY);
    },
  },
});

function fileToBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const url = reader.result as string;
      resolve(url.slice(url.indexOf(",") + 1));
    };
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
}

// Ask a business owner for access: emails them a formal request with a consent link
// (docs/CA_CS_ADVISOR_CONSENT_PLAN.md §6.5). Replaces the connection code.
export interface AccessRequestPayload {
  email: string;
  business_name: string | null;
  services: string[];
  include_banking: boolean;
  message: string | null;
}

export async function requestAccess(payload: AccessRequestPayload): Promise<AccessRequest> {
  return (await api.post<AccessRequest>("/practice/access-requests", payload)).data;
}

export async function listAccessRequests(): Promise<AccessRequest[]> {
  return (await api.get<AccessRequest[]>("/practice/access-requests")).data;
}

export async function resendAccessRequest(id: string): Promise<AccessRequest> {
  return (await api.post<AccessRequest>(`/practice/access-requests/${id}/resend`)).data;
}

export async function withdrawAccessRequest(id: string): Promise<AccessRequest> {
  return (await api.post<AccessRequest>(`/practice/access-requests/${id}/withdraw`)).data;
}

export async function clientTeam(clientId: string): Promise<ClientTeamMember[]> {
  return (await api.get<ClientTeamMember[]>(`/practice/clients/${clientId}/team`)).data;
}

export async function setClientTeam(
  clientId: string,
  members: { user_id: string; access_level: string }[],
): Promise<ClientTeamMember[]> {
  return (await api.put<ClientTeamMember[]>(`/practice/clients/${clientId}/team`, { members })).data;
}
