<script setup lang="ts">
// The Team grid (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §5): a preset to start from, an Owner
// switch, one row per module (No access / User / Manager) and extra roles. What it edits is the
// list of role names; a preset only fills the grid in.
import { computed } from "vue";
import type { AccessOptions } from "@/types/organisation";

const props = defineProps<{ options: AccessOptions; modelValue: string[] }>();
const emit = defineEmits<{ "update:modelValue": [roles: string[]] }>();

const roles = computed(() => new Set(props.modelValue));
const isOwner = computed(() => roles.value.has(props.options.owner_role));

// Roles the grid knows; anything else they hold is listed, not lost.
const gridRoles = computed(() => {
  const names = new Set<string>([props.options.owner_role]);
  for (const m of props.options.modules) {
    if (m.manager) names.add(m.manager.name);
    if (m.user) names.add(m.user.name);
  }
  for (const r of props.options.extra_roles) names.add(r.name);
  return names;
});
const otherRoles = computed(() => props.modelValue.filter((r) => !gridRoles.value.has(r)));

const preset = computed(() => {
  if (isOwner.value) return props.options.presets.find((p) => p.admin) ?? null;
  const held = [...roles.value].sort().join("|");
  return props.options.presets.find((p) => [...p.roles].sort().join("|") === held) ?? null;
});

function set(next: Iterable<string>): void {
  emit("update:modelValue", [...new Set(next)]);
}

function applyPreset(key: string): void {
  const p = props.options.presets.find((x) => x.key === key);
  if (p) set(p.roles);
}

function setOwner(on: boolean): void {
  // Owner covers everything, so it is stored alone; switching it off starts from no access.
  set(on ? [props.options.owner_role] : []);
}

function levelOf(moduleKey: string): "none" | "user" | "manager" {
  const m = props.options.modules.find((x) => x.key === moduleKey)!;
  if (m.manager && roles.value.has(m.manager.name)) return "manager";
  if (m.user && roles.value.has(m.user.name)) return "user";
  return "none";
}

function setLevel(moduleKey: string, level: "none" | "user" | "manager"): void {
  const m = props.options.modules.find((x) => x.key === moduleKey)!;
  const next = new Set(roles.value);
  if (m.manager) next.delete(m.manager.name);
  if (m.user) next.delete(m.user.name);
  if (level === "manager" && m.manager) next.add(m.manager.name);
  if (level === "user" && m.user) next.add(m.user.name);
  set(next);
}

function toggleExtra(name: string, on: boolean): void {
  const next = new Set(roles.value);
  if (on) next.add(name);
  else next.delete(name);
  set(next);
}

const LEVELS = [
  { key: "none", label: "No access" },
  { key: "user", label: "User" },
  { key: "manager", label: "Manager" },
] as const;
</script>

<template>
  <div class="space-y-4 text-sm" data-testid="access-grid">
    <label class="block">
      <span class="font-medium text-gray-700">Start from a preset</span>
      <select :value="preset?.key ?? ''" class="form-input mt-1" data-testid="access-preset"
              @change="applyPreset(($event.target as HTMLSelectElement).value)">
        <option value="" disabled>Custom (chosen below)</option>
        <option v-for="p in options.presets" :key="p.key" :value="p.key">{{ p.label }} — {{ p.description }}</option>
      </select>
    </label>

    <label class="flex items-start gap-2 rounded-lg border border-gray-200 p-3">
      <input type="checkbox" class="mt-0.5" :checked="isOwner" data-testid="access-owner"
             @change="setOwner(($event.target as HTMLInputElement).checked)" />
      <span><span class="font-medium text-gray-900">Owner</span>
        <span class="block text-xs text-gray-500">Everything, including users, settings and advisors.</span></span>
    </label>

    <table class="w-full text-left" :class="isOwner ? 'opacity-40' : ''">
      <thead class="text-xs font-semibold uppercase text-gray-500">
        <tr><th class="py-1.5">Module</th><th v-for="l in LEVELS" :key="l.key" class="py-1.5 text-center">{{ l.label }}</th></tr>
      </thead>
      <tbody class="divide-y divide-gray-100">
        <tr v-for="m in options.modules" :key="m.key" :data-testid="`access-row-${m.key}`">
          <td class="py-2 pr-2">
            <div class="font-medium text-gray-900">{{ m.label }}</div>
            <div v-if="!m.enabled" class="text-[11px] text-gray-400">Switched off in Settings</div>
          </td>
          <td v-for="l in LEVELS" :key="l.key" class="py-2 text-center">
            <input type="radio" :name="`level-${m.key}`" :value="l.key"
                   :title="l.key === 'manager' ? m.manager?.description ?? '' : l.key === 'user' ? m.user?.description ?? '' : ''"
                   :checked="levelOf(m.key) === l.key"
                   :disabled="isOwner || (l.key === 'manager' && !m.manager) || (l.key === 'user' && !m.user)"
                   :data-testid="`access-${m.key}-${l.key}`" @change="setLevel(m.key, l.key)" />
          </td>
        </tr>
      </tbody>
    </table>
    <p class="text-xs text-gray-500">
      <b>User</b> enters and submits documents. <b>Manager</b> also cancels, deletes drafts and sets up the module's masters.
    </p>

    <fieldset v-if="options.extra_roles.length" :disabled="isOwner" :class="isOwner ? 'opacity-40' : ''">
      <legend class="font-medium text-gray-700">Also</legend>
      <label v-for="r in options.extra_roles" :key="r.name" class="mt-1 flex items-start gap-2">
        <input type="checkbox" class="mt-0.5" :checked="roles.has(r.name)" :data-testid="`access-extra-${r.name}`"
               @change="toggleExtra(r.name, ($event.target as HTMLInputElement).checked)" />
        <span><span class="text-gray-900">{{ r.name }}</span>
          <span v-if="r.description" class="block text-xs text-gray-500">{{ r.description }}</span></span>
      </label>
    </fieldset>

    <p v-if="otherRoles.length" class="text-xs text-gray-500">Also holds: {{ otherRoles.join(", ") }}</p>
  </div>
</template>
