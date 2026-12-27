// The bell: unread count across my companies, refreshed every 60 seconds while the app is open and
// when the tab comes back to the front (no push, no sockets: docs/REMINDERS_AND_NOTIFICATIONS_PLAN.md
// §10.1, §10.4). Opening a notification switches to its company first when needed (§10.3).
import { defineStore } from "pinia";
import type { Router } from "vue-router";
import {
  companyCounts,
  listNotifications,
  markRead,
  type AppNotification,
  type CompanyCount,
} from "@/api/reminders";
import { useAccessStore } from "@/stores/access";
import { useAuthStore } from "@/stores/auth";
import { useModuleFlagsStore } from "@/stores/moduleFlags";
import { useOrganisationStore } from "@/stores/organisation";
import { useSecretarialStore } from "@/stores/secretarial";

const POLL_MS = 60_000;
let timer: ReturnType<typeof setInterval> | null = null;
let watchers = 0;

function onVisible(): void {
  if (document.visibilityState === "visible") void useNotificationsStore().refresh();
}

export const useNotificationsStore = defineStore("notifications", {
  state: () => ({
    total: 0,
    companies: [] as CompanyCount[],
    latest: [] as AppNotification[],
    loadingLatest: false,
    banner: null as string | null,
    bannerItem: null as AppNotification | null,
    lastTotal: null as number | null,
    error: null as string | null,
  }),
  getters: {
    multiCompany: (s) => s.companies.length > 1,
  },
  actions: {
    async refresh(): Promise<void> {
      const auth = useAuthStore();
      if (!auth.isAuthenticated) return;
      try {
        this.companies = await companyCounts();
        const total = this.companies.reduce((n, c) => n + c.unread_count, 0);
        // A new one arrived while the app was open: a small banner with the newest (§10.4).
        if (this.lastTotal !== null && total > this.lastTotal) {
          const fresh = await listNotifications({ status: "unread", all_companies: true, page_size: 5 });
          const added = total - this.lastTotal;
          this.bannerItem = added === 1 ? fresh.items[0] ?? null : null;
          this.banner = added === 1 ? fresh.items[0]?.title ?? "1 new notification" : `${added} new notifications`;
        }
        this.total = total;
        this.lastTotal = total;
        this.error = null;
      } catch {
        // A failed poll leaves the last count; the next one tries again.
      }
    },
    async loadLatest(): Promise<void> {
      this.loadingLatest = true;
      try {
        this.latest = (await listNotifications({ all_companies: true, page_size: 8 })).items;
      } catch {
        this.latest = [];
      } finally {
        this.loadingLatest = false;
      }
    },
    startPolling(): void {
      watchers += 1;
      if (timer) return;
      void this.refresh();
      timer = setInterval(() => void this.refresh(), POLL_MS);
      document.addEventListener("visibilitychange", onVisible);
    },
    stopPolling(): void {
      watchers = Math.max(0, watchers - 1);
      if (watchers || !timer) return;
      clearInterval(timer);
      timer = null;
      document.removeEventListener("visibilitychange", onVisible);
    },
    dismissBanner(): void {
      this.banner = null;
      this.bannerItem = null;
    },
    /** Switch to the notification's company when needed, mark it read, and open it. */
    async open(n: AppNotification, router: Router): Promise<string | null> {
      const auth = useAuthStore();
      const companyId = n.link?.company_id ?? n.company_id;
      if (companyId && companyId !== auth.companyId) {
        try {
          await auth.switchCompany(companyId);
          useSecretarialStore().clearDelegated?.();
          await Promise.allSettled([
            useOrganisationStore().load(true),
            useAccessStore().load(true),
            useSecretarialStore().load(true),
            useModuleFlagsStore().load(),
          ]);
        } catch {
          return `You no longer have access to ${n.company_name ?? "that company"}.`;
        }
      }
      if (!n.read_at) {
        try {
          await markRead(n.id);
        } catch {
          /* opening still works */
        }
      }
      void this.refresh();
      const path = n.group ? `/notifications?group=${n.id}` : n.link?.web_path || "/notifications";
      await router.push(path);
      return null;
    },
  },
});
