<script setup lang="ts">
// Module launcher — the ERPNext-style home: a grid of module tiles. Each tile
// opens that module's workspace. Rendered as the home ("/"); the AppShell hides
// its sidebar on this route so the launcher is full-page.

import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { api } from "@/api/client";
import { brand } from "@/brand";
import NotificationBell from "@/components/notifications/NotificationBell.vue";
import HomeCards from "@/views/dashboard/HomeCards.vue";
import type { PracticeClient } from "@/types/practice";
import { useAccessStore } from "@/stores/access";
import { useAuthStore } from "@/stores/auth";
import { useModuleFlagsStore, type ModuleFlags } from "@/stores/moduleFlags";
import { useOrganisationStore } from "@/stores/organisation";
import { usePracticeStore } from "@/stores/practice";
import { useSecretarialStore } from "@/stores/secretarial";

interface Tile {
  label: string;
  to: string;
  icon: string;
  flag?: keyof ModuleFlags;
  // The access module whose documents the tile opens (Phase 2): hidden without them.
  module?: string;
}

const ALL_TILES: Tile[] = [
  { label: "Sales", to: "/selling", icon: "🧭", module: "selling" },
  { label: "Purchase", to: "/buying", icon: "🛍", module: "buying" },
  { label: "Inventory", to: "/stock", icon: "📦", module: "stock" },
  { label: "Manufacturing", to: "/manufacturing", icon: "🏭", flag: "manufacturing", module: "manufacturing" },
  { label: "Accounting", to: "/accounting", icon: "📊", module: "accounting" },
  { label: "Taxation", to: "/taxation", icon: "🧾", flag: "taxation", module: "taxation" },
  { label: "Assets", to: "/assets", icon: "🏗", module: "assets" },
  { label: "Secretarial", to: "/secretarial", icon: "⚖", flag: "secretarial", module: "secretarial" },
  { label: "Data Migration", to: "/data-migration", icon: "⇥", module: "data_migration" },
  { label: "Capture", to: "/captures", icon: "📷", flag: "document_capture" },
  { label: "Setup", to: "/companies", icon: "⚙" },
  { label: "Reports", to: "/reports", icon: "📈" },
];

const BUSINESS_MODULES = ["selling", "buying", "stock", "manufacturing", "accounting", "taxation", "assets"];

// Setup (users, roles, attachments, settings) for those who can open one of its screens;
// Reports for anyone who works in a business module.
function allowed(t: Tile): boolean {
  if (t.module) return access.showsModule(t.module);
  if (t.to === "/companies") return access.isOwner || ["/users", "/roles", "/attachments"].some((p) => access.canOpen(p));
  if (t.to === "/captures") return access.canOpen("/captures");
  if (t.to === "/reports") return BUSINESS_MODULES.some((m) => access.showsModule(m));
  return true;
}

const router = useRouter();
const auth = useAuthStore();
const flags = useModuleFlagsStore();
const secretarial = useSecretarialStore();

const org = useOrganisationStore();
const access = useAccessStore();

// The organisation's own tiles come first: a practice works from Practice; a business
// starts from Getting started and manages its CA / CS under Advisors. An advisor visiting
// a client's books sees only the modules (the banner takes them back).
const orgTiles = computed<Tile[]>(() => {
  const o = org.org;
  if (!o || o.acting_as_advisor) return [];
  const out: Tile[] = [];
  if (o.is_practice) out.push({ label: "Practice", to: "/practice", icon: "👥" });
  else out.push({ label: "Getting started", to: "/getting-started", icon: "🚀" });
  if (!o.is_practice && o.is_admin) out.push({ label: "Advisors", to: "/advisors", icon: "🤝" });
  if (o.is_admin) out.push({ label: "Team", to: "/team", icon: "🧑‍🤝‍🧑" });
  return out;
});

const tiles = computed(() => [
  ...orgTiles.value,
  ...ALL_TILES.filter((t) => (!t.flag || flags.flags[t.flag] !== false) && allowed(t)),
]);

// A business part-way through setting up gets a way straight back to it.
const setup = ref<{ done: number; total: number } | null>(null);
async function loadSetup(): Promise<void> {
  const o = await org.load();
  if (!o || o.is_practice || o.acting_as_advisor) return;
  try {
    const self = (await api.get<PracticeClient>("/organisation/getting-started")).data;
    if (self.status === "onboarding" && (!self.progress_total || self.progress_done < self.progress_total)) {
      setup.value = { done: self.progress_done, total: self.progress_total };
    }
  } catch {
    /* no checklist to point at */
  }
}

onMounted(() => {
  void flags.load();
  void access.load();
  void loadSetup();
});

function open(tile: Tile): void {
  void router.push(tile.to);
}
async function logout(): Promise<void> {
  await auth.logout();
  secretarial.reset();
  org.reset();
  usePracticeStore().forgetVisit();
  void router.push({ name: "login" });
}
</script>

<template>
  <div>
    <header class="mb-12 flex items-center justify-between">
      <div class="flex items-center gap-3">
        <img :src="brand.logo_url" :alt="brand.product_name" class="h-8 w-8" />
        <span class="text-lg font-semibold text-gray-900">{{ brand.product_name }}</span>
        <span v-if="org.org" class="ml-2 rounded bg-gray-100 px-2 py-0.5 text-xs text-gray-600" data-testid="org-name">
          {{ org.org.name }}
        </span>
      </div>
      <div class="flex items-center gap-3 text-sm text-gray-500">
        <NotificationBell align="right" />
        <span class="truncate">{{ auth.email }}</span>
        <RouterLink to="/change-password" class="hover:text-primary hover:underline">Change password</RouterLink>
        <button class="font-medium text-primary hover:underline" @click="logout">Sign out</button>
      </div>
    </header>

    <button
      v-if="setup"
      type="button"
      class="mx-auto mb-8 flex w-full max-w-4xl items-center justify-between gap-4 rounded-xl border border-emerald-200 bg-emerald-50 px-5 py-4 text-left hover:border-emerald-300"
      data-testid="continue-setup"
      @click="router.push('/getting-started')"
    >
      <span>
        <span class="block text-sm font-semibold text-emerald-900">Continue setting up {{ org.org?.name }}</span>
        <span class="block text-xs text-emerald-800">
          {{ setup.total ? `${setup.done} of ${setup.total} steps done` : "Your step-by-step checklist" }}
        </span>
      </span>
      <span class="text-sm font-medium text-emerald-900">Continue →</span>
    </button>

    <HomeCards />

    <div class="mx-auto grid max-w-4xl grid-cols-2 gap-6 sm:grid-cols-3 lg:grid-cols-4">
      <button
        v-for="tile in tiles"
        :key="tile.label"
        type="button"
        class="flex flex-col items-center gap-3 rounded-xl border border-gray-200 bg-white p-6 shadow-sm transition hover:border-primary hover:shadow"
        @click="open(tile)"
      >
        <span class="flex h-14 w-14 items-center justify-center rounded-xl bg-primary/10 text-2xl">
          {{ tile.icon }}
        </span>
        <span class="text-sm font-medium text-gray-800">{{ tile.label }}</span>
      </button>
    </div>
  </div>
</template>
