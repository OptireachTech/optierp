<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import FormBuilder, { type FieldConfig } from "@/components/shared/FormBuilder.vue";
import RoleAccessPreview from "@/components/organisation/RoleAccessPreview.vue";
import { useDocument } from "@/composables/useDocument";
import { useCoreStore } from "@/stores/core";
import type { Role, User } from "@/types/core";

const router = useRouter();
const core = useCoreStore();
const { error, saving, create } = useDocument<User>("/users");

const form = ref<Record<string, unknown>>({});
const selectedRoles = ref<string[]>([]);
// Delegated / projected roles come from engagements and assignments, never by hand; the
// server refuses them (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §7.1).
const assignableRoles = computed(() => core.roles.filter((r) => r.assignable && !r.disabled));

// Roles grouped by what they are for, so the choice reads as a decision rather than a list
// (plan §21): the owner, a Manager / User pair per module, extra roles, then a practice's.
const MODULE_LABEL: Record<string, string> = {
  selling: "Sales", buying: "Purchase", stock: "Inventory", manufacturing: "Manufacturing",
  accounting: "Accounts", taxation: "Taxation", assets: "Assets", secretarial: "Secretarial",
};
const MODULE_ORDER = Object.keys(MODULE_LABEL);
const ownerRoles = computed(() => assignableRoles.value.filter((r) => r.kind === "owner"));
const moduleRows = computed(() => {
  const rows = new Map<string, { manager?: Role; user?: Role }>();
  for (const r of assignableRoles.value) {
    if (r.kind !== "module" || !r.module || !r.level) continue;
    const row = rows.get(r.module) ?? {};
    row[r.level] = r;
    rows.set(r.module, row);
  }
  return [...rows.entries()]
    .sort(([a], [b]) => MODULE_ORDER.indexOf(a) - MODULE_ORDER.indexOf(b))
    .map(([key, row]) => ({ key, label: MODULE_LABEL[key] ?? key, ...row }));
});
const extraRoles = computed(() => assignableRoles.value.filter((r) => r.kind === "extra"));
const practiceRoles = computed(() => assignableRoles.value.filter((r) => r.kind === "practice"));
const otherRoles = computed(() =>
  assignableRoles.value.filter((r) => !["owner", "module", "extra", "practice"].includes(r.kind)),
);
const CARD = "flex cursor-pointer items-start gap-2 rounded-md border border-gray-200 px-3 py-2 text-sm hover:border-gray-300";
const practiceOpen = computed(() => practiceRoles.value.some((r) => selectedRoles.value.includes(r.name)));

const fields = computed<FieldConfig[]>(() => [
  { name: "email", label: "Email", type: "email", required: true, span: 2 },
  { name: "first_name", label: "First Name", type: "text", required: true },
  { name: "last_name", label: "Last Name", type: "text" },
  { name: "password", label: "Password", type: "password", required: true, help: "Min. 8 characters" },
  {
    name: "default_company_id",
    label: "Default Company",
    type: "select",
    options: core.companies.map((c) => ({ value: c.id, label: c.company_name })),
  },
]);

function toggleRole(role: string): void {
  const idx = selectedRoles.value.indexOf(role);
  if (idx >= 0) selectedRoles.value.splice(idx, 1);
  else selectedRoles.value.push(role);
}

async function submit(): Promise<void> {
  const created = await create({ ...form.value, roles: selectedRoles.value });
  if (created) void router.push({ name: "users" });
}

onMounted(() => {
  void core.fetchRoles();
  void core.fetchCompanies();
});
</script>

<template>
  <div class="max-w-7xl">
    <h1 class="mb-4 text-xl font-semibold text-gray-900">New User</h1>
    <form class="grid grid-cols-1 items-start gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]" @submit.prevent="submit">
      <div class="rounded-lg border border-gray-200 bg-white p-6 shadow-sm">
        <FormBuilder v-model="form" :fields="fields" :error-field="error?.field" />

        <div class="mt-6" data-testid="role-picker">
          <span class="form-label">Roles</span>
          <p class="mt-0.5 text-xs text-gray-500">Tick what this person does. You can tick more than one; they get
            everything each role allows. What that adds up to shows alongside.</p>

          <template v-if="ownerRoles.length">
            <h3 class="mt-4 text-xs font-semibold uppercase tracking-wide text-gray-500">Runs the business</h3>
            <label v-for="role in ownerRoles" :key="role.name" :class="[CARD, 'mt-1.5', selectedRoles.includes(role.name) ? 'border-violet-400 bg-violet-50' : '']"
                   :data-testid="`role-${role.name}`">
              <input type="checkbox" class="mt-0.5 h-4 w-4 rounded border-gray-300 text-primary"
                     :checked="selectedRoles.includes(role.name)" @change="toggleRole(role.name)" />
              <span><span class="font-medium text-gray-900">{{ role.name }}</span>
                <span class="block text-xs text-gray-500">{{ role.description }}</span></span>
            </label>
          </template>

          <template v-if="moduleRows.length">
            <h3 class="mt-4 text-xs font-semibold uppercase tracking-wide text-gray-500">By module</h3>
            <p class="text-xs text-gray-500">A Manager can also cancel, amend and delete; a User cannot.
              The Manager role already includes everything the User role does.</p>
            <div v-for="row in moduleRows" :key="row.key" class="mt-2 grid grid-cols-1 gap-1.5 sm:grid-cols-[7rem_1fr_1fr]">
              <span class="pt-2 text-sm font-medium text-gray-700">{{ row.label }}</span>
              <template v-for="(role, i) in [row.manager, row.user]" :key="i">
                <label v-if="role" :class="[CARD, selectedRoles.includes(role.name) ? 'border-primary bg-primary/5' : '']"
                       :data-testid="`role-${role.name}`">
                  <input type="checkbox" class="mt-0.5 h-4 w-4 rounded border-gray-300 text-primary"
                         :checked="selectedRoles.includes(role.name)" @change="toggleRole(role.name)" />
                  <span><span class="font-medium text-gray-900">{{ role.name }}</span>
                    <span class="block text-xs text-gray-500">{{ role.description }}</span></span>
                </label>
                <span v-else class="hidden sm:block" />
              </template>
            </div>
          </template>

          <template v-if="extraRoles.length || otherRoles.length">
            <h3 class="mt-4 text-xs font-semibold uppercase tracking-wide text-gray-500">Extra roles</h3>
            <div class="mt-1.5 grid grid-cols-1 gap-1.5 sm:grid-cols-2">
              <label v-for="role in [...extraRoles, ...otherRoles]" :key="role.name" :class="[CARD, selectedRoles.includes(role.name) ? 'border-primary bg-primary/5' : '']"
                     :data-testid="`role-${role.name}`">
                <input type="checkbox" class="mt-0.5 h-4 w-4 rounded border-gray-300 text-primary"
                       :checked="selectedRoles.includes(role.name)" @change="toggleRole(role.name)" />
                <span><span class="font-medium text-gray-900">{{ role.name }}</span>
                  <span class="block text-xs text-gray-500">{{ role.description }}</span></span>
              </label>
            </div>
          </template>

          <details v-if="practiceRoles.length" class="mt-4" :open="practiceOpen" data-testid="practice-roles">
            <summary class="cursor-pointer text-xs font-semibold uppercase tracking-wide text-gray-500">
              For a CA or CS practice's own team</summary>
            <p class="mt-1 text-xs text-gray-500">Only for a practice. Its staff work on the clients a partner assigns
              them; in a business these roles open no records.</p>
            <div class="mt-1.5 grid grid-cols-1 gap-1.5 sm:grid-cols-2">
              <label v-for="role in practiceRoles" :key="role.name" :class="[CARD, selectedRoles.includes(role.name) ? 'border-primary bg-primary/5' : '']"
                     :data-testid="`role-${role.name}`">
                <input type="checkbox" class="mt-0.5 h-4 w-4 rounded border-gray-300 text-primary"
                       :checked="selectedRoles.includes(role.name)" @change="toggleRole(role.name)" />
                <span><span class="font-medium text-gray-900">{{ role.name }}</span>
                  <span class="block text-xs text-gray-500">{{ role.description }}</span></span>
              </label>
            </div>
          </details>
        </div>

        <p v-if="error" class="mt-3 text-sm text-red-600">{{ error.detail }}</p>
        <div class="mt-6 flex justify-end gap-3">
          <button type="button" class="btn-secondary" @click="router.back()">Cancel</button>
          <button type="submit" class="btn-primary" :disabled="saving">
            {{ saving ? "Creating…" : "Create User" }}
          </button>
        </div>
      </div>

      <RoleAccessPreview :roles="selectedRoles" class="lg:sticky lg:top-4 lg:max-h-[calc(100vh-2rem)] lg:overflow-y-auto" />
    </form>
  </div>
</template>

