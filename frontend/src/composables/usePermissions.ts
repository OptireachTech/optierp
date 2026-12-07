// Client-side role helpers. The server is the source of truth (403s);
// these only drive UI affordances like hiding buttons.

import { computed, ref, type Ref } from "vue";
import { api } from "@/api/client";
import { useAuthStore } from "@/stores/auth";

export function usePermissions() {
  const auth = useAuthStore();

  const roles = computed(() => auth.roles);
  const isSystemManager = computed(() => auth.isSystemManager);

  function hasRole(...required: string[]): boolean {
    if (auth.isSystemManager) return true;
    return required.some((r) => auth.roles.includes(r));
  }

  return { roles, isSystemManager, hasRole };
}

const doctypeCache = new Map<string, Promise<string[]>>();

/** The actions the signed-in user holds on a document type, asked of the server
 *  (GET /auth/permissions/{doctype}). Empty until loaded, and on any error. */
export function useDoctypePermissions(doctype: string): { actions: Ref<string[]>; can: (action: string) => boolean } {
  const actions = ref<string[]>([]);
  const key = `${useAuthStore().userId ?? ""}:${useAuthStore().companyId ?? ""}:${doctype}`;
  let pending = doctypeCache.get(key);
  if (!pending) {
    pending = api
      .get<{ actions: string[] }>(`/auth/permissions/${encodeURIComponent(doctype)}`)
      .then((r) => r.data.actions)
      .catch(() => {
        doctypeCache.delete(key);
        return [] as string[];
      });
    doctypeCache.set(key, pending);
  }
  void pending.then((a) => (actions.value = a));
  return { actions, can: (action: string) => actions.value.includes(action) };
}

/** Forget cached permissions (on sign-in as someone else). */
export function clearDoctypePermissions(): void {
  doctypeCache.clear();
}
