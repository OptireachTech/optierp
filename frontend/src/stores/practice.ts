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
import { useSecretarialStore } from "@/stores/secretarial";
import type {
  Checklist,
  ChecklistItem,
  FirmProfile,
  PracticeClient,
  PracticeClientCreate,
  TieOut,
} from "@/types/practice";

const HOME_KEY = "optireach.practiceHome";

export interface PracticeVisit {
  firmCompanyId: string;
  firmName: string | null;
  clientId: string;
  clientName: string;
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

    /** Switch into the client's books company. Call from the firm. */
    async enterBooks(client: PracticeClient): Promise<void> {
      if (!client.books_company_id) return;
      const auth = useAuthStore();
      const firmCompanyId = this.visit?.firmCompanyId ?? auth.companyId;
      if (!firmCompanyId) return;
      this.switching = true;
      try {
        await auth.switchCompany(client.books_company_id);
        this.visit = {
          firmCompanyId,
          firmName: this.firm?.firm_name ?? null,
          clientId: client.id,
          clientName: client.client_name,
        };
        localStorage.setItem(HOME_KEY, JSON.stringify(this.visit));
        await useSecretarialStore().load(true);
      } finally {
        this.switching = false;
      }
    },

    /** Open the client's secretarial record (which lives in the firm's company). */
    async enterSecretarial(client: PracticeClient): Promise<void> {
      if (!client.secretarial_entity_id) return;
      await this.backToFirm();
      const secretarial = useSecretarialStore();
      await secretarial.load(true);
      secretarial.setEntity(client.secretarial_entity_id);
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
        } finally {
          this.switching = false;
        }
      }
      this.visit = null;
      localStorage.removeItem(HOME_KEY);
    },

    forgetVisit(): void {
      this.visit = null;
      localStorage.removeItem(HOME_KEY);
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
