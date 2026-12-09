<script setup lang="ts">
// Setup → Roles. For an owner: the built-in roles this company can customise, grouped by module,
// each Default or Customised and how many people hold it (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md
// §6.5). Open one to change what it may do here. Anyone else with access sees the plain list.
import { computed, onMounted, ref } from "vue";
import { api } from "@/api/client";
import DataTable, { type Column } from "@/components/shared/DataTable.vue";
import StatusBadge from "@/components/shared/StatusBadge.vue";
import { useCoreStore } from "@/stores/core";
import type { CustomRole } from "@/types/organisation";

const core = useCoreStore();
const roles = ref<CustomRole[] | null>(null);

const MODULE_LABELS: Record<string, string> = {
  selling: "Sales", buying: "Purchase", stock: "Inventory", manufacturing: "Manufacturing",
  accounting: "Accounts", secretarial: "Secretarial",
};
const groups = computed(() => {
  const out: { title: string; roles: CustomRole[] }[] = [];
  for (const r of roles.value ?? []) {
    const title = r.module ? MODULE_LABELS[r.module] ?? r.module : "Across modules";
    let g = out.find((x) => x.title === title);
    if (!g) out.push((g = { title, roles: [] }));
    g.roles.push(r);
  }
  return out;
});

const columns: Column[] = [
  { key: "name", label: "Role" },
  { key: "description", label: "Description" },
  { key: "is_system", label: "Type" },
  { key: "disabled", label: "Status" },
];

onMounted(async () => {
  try {
    roles.value = (await api.get<CustomRole[]>("/organisation/roles")).data;
  } catch {
    roles.value = null; // not an owner: the plain list
    void core.fetchRoles();
  }
});
</script>

<template>
  <div class="mx-auto max-w-5xl">
    <h1 class="text-xl font-semibold text-gray-900">Roles</h1>
    <template v-if="roles">
      <p class="mt-1 text-sm text-gray-500">
        What each built-in role may do in this company. Change one to suit how you work; it changes for
        everyone here who holds it, and only here. Owners always have everything.
      </p>
      <section v-for="g in groups" :key="g.title" class="mt-6">
        <h2 class="mb-2 text-xs font-semibold uppercase text-gray-500">{{ g.title }}</h2>
        <div class="divide-y divide-gray-100 overflow-hidden rounded-xl border border-gray-200 bg-white">
          <RouterLink v-for="r in g.roles" :key="r.name" :to="`/roles/${encodeURIComponent(r.name)}`"
                      class="flex items-center justify-between gap-4 px-4 py-3 hover:bg-gray-50"
                      :data-testid="`role-${r.name}`">
            <div>
              <div class="font-medium text-gray-900">{{ r.name }}</div>
              <div class="text-xs text-gray-500">{{ r.description }}</div>
            </div>
            <div class="flex shrink-0 items-center gap-3 text-xs">
              <span class="text-gray-500">{{ r.holders }} {{ r.holders === 1 ? "person" : "people" }}</span>
              <span v-if="r.new_count" class="rounded-full bg-amber-100 px-2 py-0.5 font-medium text-amber-800">
                {{ r.new_count }} new</span>
              <span class="rounded-full px-2 py-0.5 font-medium"
                    :class="r.customised ? 'bg-violet-100 text-violet-800' : 'bg-gray-100 text-gray-600'">
                {{ r.customised ? "Customised" : "Default" }}</span>
            </div>
          </RouterLink>
        </div>
      </section>
    </template>
    <DataTable v-else class="mt-4" :columns="columns" :rows="core.roles">
      <template #cell-is_system="{ value }">
        <span class="text-xs text-gray-500">{{ value ? "System" : "Custom" }}</span>
      </template>
      <template #cell-disabled="{ value }">
        <StatusBadge :status="value ? 'Disabled' : 'Active'" />
      </template>
    </DataTable>
  </div>
</template>
