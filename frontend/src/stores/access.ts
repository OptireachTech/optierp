// What the signed-in user can use in the open company (GET /auth/me/access): drives the launcher,
// menus, route guard and New buttons (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md Phase 2). The server
// still checks every request; this only keeps out of sight what would be refused.
//
// Loaded per user and company, and again when older than a minute, so an owner's change on Team
// reaches the menus within a minute without signing in again.
import { defineStore } from "pinia";
import { api } from "@/api/client";
import { requirementFor, type Requirement } from "@/config/routeAccess";
import { useAuthStore } from "@/stores/auth";
import type { AccessLevel, DocumentArea } from "@/types/organisation";

export interface MyAccess {
  company_id: string | null;
  is_owner: boolean;
  modules: Record<string, AccessLevel>;
  doctypes: Record<string, string[]>;
  owners: string[];
  masters: Record<string, string>;
  /** Areas where the user sees only the documents they raised (plan §20). */
  own_documents?: DocumentArea[];
}

const STALE_MS = 60_000;

export const useAccessStore = defineStore("access", {
  state: () => ({
    data: null as MyAccess | null,
    loadedFor: null as string | null,
    loadedAt: 0,
  }),
  getters: {
    isOwner: (s) => !!s.data?.is_owner,
    owners: (s) => s.data?.owners ?? [],
  },
  actions: {
    async load(force = false): Promise<MyAccess | null> {
      const auth = useAuthStore();
      if (!auth.userId) return null;
      const key = `${auth.userId}:${auth.companyId}`;
      if (!force && this.loadedFor === key && this.data && Date.now() - this.loadedAt < STALE_MS) return this.data;
      if (this.loadedFor !== key) this.data = null; // never show one login's menus to another
      try {
        this.data = (await api.get<MyAccess>("/auth/me/access")).data;
        this.loadedFor = key;
        this.loadedAt = Date.now();
      } catch {
        // Unknown access: show everything and let the server decide, as before Phase 2.
      }
      return this.data;
    },
    reset(): void {
      this.data = null;
      this.loadedFor = null;
      this.loadedAt = 0;
    },
    /** May the user do `action` on `doctype`? True while access is unknown. */
    can(doctype: string, action = "read"): boolean {
      if (!this.data || this.data.is_owner) return true;
      return (this.data.doctypes[doctype] ?? []).includes(action);
    },
    level(module: string): AccessLevel {
      if (!this.data) return "full";
      return this.data.modules[module] ?? "none";
    },
    /** A launcher tile: the module's own documents, not just lists other work looks up. */
    showsModule(module: string): boolean {
      return !["none", "lookup"].includes(this.level(module));
    },
    meets(req: Requirement): boolean {
      if (!req) return true;
      // A module's workspace, like its launcher tile, needs the module's own documents.
      if ("module" in req) return this.showsModule(req.module);
      if ("anyOf" in req) return req.anyOf.some((r) => this.can(r.doctype, r.action));
      return this.can(req.doctype, req.action);
    },
    /** May the user open `path`? Paths with no known requirement are allowed. */
    canOpen(path: string): boolean {
      return this.meets(requirementFor(path, this.data?.masters));
    },
  },
});
