// Per-company module feature flags. Manufacturing + taxation default on;
// secretarial is opt-in (Module 13).
import { defineStore } from "pinia";
import { api } from "@/api/client";

export interface ModuleFlags {
  manufacturing: boolean;
  taxation: boolean;
  secretarial: boolean;
  document_capture: boolean;
}

export const useModuleFlagsStore = defineStore("moduleFlags", {
  state: (): { flags: ModuleFlags; loaded: boolean } => ({
    flags: { manufacturing: true, taxation: true, secretarial: false, document_capture: true },
    loaded: false,
  }),
  actions: {
    async load(): Promise<void> {
      try {
        this.flags = (await api.get<ModuleFlags>("/settings/module-flags")).data;
      } catch {
        this.flags = { manufacturing: true, taxation: true, secretarial: false, document_capture: true };
      } finally {
        this.loaded = true;
      }
    },
    async setManufacturing(enabled: boolean): Promise<void> {
      this.flags = (
        await api.put<ModuleFlags>("/settings/module-flags", { manufacturing: enabled })
      ).data;
    },
    async setTaxation(enabled: boolean): Promise<void> {
      this.flags = (
        await api.put<ModuleFlags>("/settings/module-flags", { taxation: enabled })
      ).data;
    },
    async setDocumentCapture(enabled: boolean): Promise<void> {
      this.flags = (
        await api.put<ModuleFlags>("/settings/module-flags", { document_capture: enabled })
      ).data;
    },
    async setSecretarial(enabled: boolean): Promise<void> {
      this.flags = (
        await api.put<ModuleFlags>("/settings/module-flags", { secretarial: enabled })
      ).data;
    },
  },
});
