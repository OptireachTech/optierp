<script setup lang="ts">
// Module launcher — the ERPNext-style home: a grid of module tiles. Each tile
// opens that module's workspace. Rendered as the home ("/"); the AppShell hides
// its sidebar on this route so the launcher is full-page.

import { computed, onMounted } from "vue";
import { useRouter } from "vue-router";
import { brand } from "@/brand";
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
}

const ALL_TILES: Tile[] = [
  { label: "Sales", to: "/selling", icon: "🧭" },
  { label: "Purchase", to: "/buying", icon: "🛍" },
  { label: "Inventory", to: "/stock", icon: "📦" },
  { label: "Manufacturing", to: "/manufacturing", icon: "🏭", flag: "manufacturing" },
  { label: "Accounting", to: "/accounting", icon: "📊" },
  { label: "Taxation", to: "/taxation", icon: "🧾", flag: "taxation" },
  { label: "Assets", to: "/assets", icon: "🏗" },
  { label: "Secretarial", to: "/secretarial", icon: "⚖", flag: "secretarial" },
  { label: "Data Migration", to: "/data-migration", icon: "⇥" },
  { label: "Setup", to: "/companies", icon: "⚙" },
  { label: "Reports", to: "/reports", icon: "📈" },
];

const router = useRouter();
const auth = useAuthStore();
const flags = useModuleFlagsStore();
const secretarial = useSecretarialStore();

const org = useOrganisationStore();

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
  ...ALL_TILES.filter((t) => !t.flag || flags.flags[t.flag] !== false),
]);

onMounted(() => {
  void flags.load();
  void org.load();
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
        <span class="truncate">{{ auth.email }}</span>
        <button class="font-medium text-primary hover:underline" @click="logout">Sign out</button>
      </div>
    </header>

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
