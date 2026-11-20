// The organisation the session is in: business or practice, and the user's access here.
// Reloaded whenever the active company changes (a practice user visiting a client sees
// the client's organisation, flagged acting_as_advisor).
import { defineStore } from "pinia";
import { api } from "@/api/client";
import { useAuthStore } from "@/stores/auth";
import type { Organisation } from "@/types/organisation";

export const useOrganisationStore = defineStore("organisation", {
  state: () => ({
    org: null as Organisation | null,
    loadedFor: null as string | null,
  }),
  getters: {
    isPractice: (s) => !!s.org?.is_practice,
    isAdmin: (s) => !!s.org?.is_admin,
    isAdvisorVisit: (s) => !!s.org?.acting_as_advisor,
  },
  actions: {
    async load(force = false): Promise<Organisation | null> {
      const auth = useAuthStore();
      const key = `${auth.userId}:${auth.companyId}`;
      if (!auth.companyId) {
        this.org = null;
        return null;
      }
      if (!force && this.loadedFor === key && this.org) return this.org;
      try {
        this.org = (await api.get<Organisation>("/organisation")).data;
        this.loadedFor = key;
      } catch {
        this.org = null;
      }
      return this.org;
    },
    reset(): void {
      this.org = null;
      this.loadedFor = null;
    },
  },
});
