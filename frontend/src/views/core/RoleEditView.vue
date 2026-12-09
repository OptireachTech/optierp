<script setup lang="ts">
// Customise one built-in role for this company (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §6.5).
// The same rules as the server (app/services/role_customisation.py): an action brings read;
// creating, editing or submitting a document brings read on what its form picks from; a read
// another document needs cannot be taken away; every role reads the company.
import { computed, onMounted, reactive, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api } from "@/api/client";
import type { ErrorEnvelope } from "@/types/core";
import type { CustomRoleDetail, RoleRow } from "@/types/organisation";

const route = useRoute();
const router = useRouter();
const name = computed(() => route.params.name as string);
const url = computed(() => `/organisation/roles/${encodeURIComponent(name.value)}`);

const detail = ref<CustomRoleDetail | null>(null);
const grants = reactive<Record<string, Set<string>>>({});
const note = ref("");
const open = reactive<Record<string, boolean>>({});
const error = ref("");
const notice = ref("");
const saving = ref(false);

const CHANGING = new Set(["write", "create", "submit", "amend"]);
const COLUMNS: { key: string; label: string }[] = [
  { key: "read", label: "View" }, { key: "create", label: "Create" }, { key: "write", label: "Edit" },
  { key: "submit", label: "Submit" }, { key: "cancel", label: "Cancel" }, { key: "amend", label: "Amend" },
  { key: "delete", label: "Delete" }, { key: "print", label: "Print" }, { key: "email", label: "Email" },
  { key: "report", label: "Reports" }, { key: "export", label: "Export" }, { key: "read_pii", label: "Personal" },
];

function load(d: CustomRoleDetail): void {
  detail.value = d;
  for (const k of Object.keys(grants)) delete grants[k];
  for (const r of d.rows) grants[r.doctype] = new Set(r.current);
  note.value = d.note ?? "";
  for (const m of Object.keys(d.modules)) {
    open[m] ??= m === d.module || d.rows.some((r) => r.module === m && r.current.length > 0);
  }
}

async function fetchRole(): Promise<void> {
  error.value = "";
  try {
    load((await api.get<CustomRoleDetail>(url.value)).data);
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not load the role";
  }
}

const modules = computed(() => {
  const d = detail.value;
  if (!d) return [];
  return Object.entries(d.modules)
    .map(([key, label]) => ({ key, label, rows: d.rows.filter((r) => r.module === key) }))
    .filter((m) => m.rows.length > 0);
});

const has = (doctype: string, action: string) => grants[doctype]?.has(action) ?? false;
// Through the reactive record, so the checkboxes follow (`??=` would hand back the raw Set).
function setOf(doctype: string): Set<string> {
  if (!grants[doctype]) grants[doctype] = new Set();
  return grants[doctype];
}
const same = (a: Set<string>, b: string[]) => a.size === b.length && b.every((x) => a.has(x));
const differs = (r: RoleRow) => !same(grants[r.doctype] ?? new Set(), r.default);
const changed = computed(() => !!detail.value && detail.value.rows.some((r) => !same(grants[r.doctype] ?? new Set(), r.current)));
const countIn = (rows: RoleRow[]) => rows.filter((r) => (grants[r.doctype]?.size ?? 0) > 0).length;

function neededBy(doctype: string): string | null {
  if (doctype === "Company") return "every role";
  for (const r of detail.value?.rows ?? []) {
    const g = grants[r.doctype];
    if (g && [...g].some((a) => CHANGING.has(a)) && r.needs_read.includes(doctype)) return r.doctype;
  }
  return null;
}

function toggle(row: RoleRow, action: string, on: boolean): void {
  notice.value = "";
  error.value = "";
  const g = setOf(row.doctype);
  if (on) {
    g.add(action);
    g.add("read");
    if (CHANGING.has(action)) {
      const added = row.needs_read.filter((n) => !has(n, "read"));
      for (const n of added) setOf(n).add("read");
      if (added.length) notice.value = `${row.doctype} picks from ${added.join(", ")}: they can now be viewed too.`;
    }
    return;
  }
  if (action === "read") {
    const by = neededBy(row.doctype);
    if (by) {
      error.value = by === "every role" ? "Every role views the company." : `${by} needs to view ${row.doctype}: its form picks from it.`;
      return;
    }
    g.clear(); // no view, nothing else
    return;
  }
  g.delete(action);
}

function useDefault(row: RoleRow): void {
  grants[row.doctype] = new Set(row.default);
  for (const n of row.default.some((a) => CHANGING.has(a)) ? row.needs_read : []) setOf(n).add("read");
}

async function save(): Promise<void> {
  const d = detail.value;
  if (!d) return;
  const who = d.holders === 1 ? "1 person here holds" : `${d.holders} people here hold`;
  if (!confirm(`${who} ${d.name}. Save these changes for them? It applies from their next click.`)) return;
  saving.value = true;
  error.value = "";
  try {
    const body = {
      grants: Object.fromEntries(Object.entries(grants).filter(([, a]) => a.size).map(([k, a]) => [k, [...a]])),
      note: note.value || null,
    };
    load((await api.put<CustomRoleDetail>(url.value, body)).data);
    notice.value = `${d.name} saved for this company.`;
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not save";
  } finally {
    saving.value = false;
  }
}

async function reset(): Promise<void> {
  const d = detail.value;
  if (!d || !confirm(`Reset ${d.name} to the default? Your changes to it are dropped.`)) return;
  try {
    await api.delete(url.value);
    await fetchRole();
    notice.value = `${d.name} is back to the default.`;
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not reset";
  }
}

onMounted(fetchRole);
</script>

<template>
  <div class="mx-auto max-w-6xl">
    <button class="mb-3 text-sm text-primary hover:underline" @click="router.push('/roles')">← Roles</button>
    <p v-if="error" class="mb-3 rounded-md bg-red-50 p-3 text-sm text-red-700" data-testid="role-error">{{ error }}</p>
    <template v-if="detail">
      <div class="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 class="text-xl font-semibold text-gray-900">{{ detail.name }}
            <span class="ml-2 rounded-full px-2 py-0.5 align-middle text-xs font-medium"
                  :class="detail.customised ? 'bg-violet-100 text-violet-800' : 'bg-gray-100 text-gray-600'"
                  data-testid="role-badge">{{ detail.customised ? "Customised" : "Default" }}</span></h1>
          <p class="text-sm text-gray-500">{{ detail.description }} ·
            {{ detail.holders }} {{ detail.holders === 1 ? "person holds" : "people hold" }} it here</p>
        </div>
        <div class="flex gap-3">
          <button v-if="detail.customised" class="rounded-md px-4 py-2 text-sm text-gray-700 hover:bg-gray-100"
                  data-testid="role-reset" @click="reset">Reset to default</button>
          <button class="btn-primary" :disabled="saving || !changed" data-testid="role-save" @click="save">
            {{ saving ? "Saving…" : "Save" }}</button>
        </div>
      </div>
      <p v-if="notice" class="mt-3 rounded-md bg-green-50 p-3 text-sm text-green-800" data-testid="role-notice">{{ notice }}</p>

      <ul class="mt-4 space-y-1 rounded-lg border border-gray-200 bg-white p-4 text-sm text-gray-700" data-testid="role-summary">
        <li v-for="line in detail.summary" :key="line">{{ line }}</li>
      </ul>
      <p v-if="changed" class="mt-1 text-xs text-gray-500">The summary shows what is saved; save to update it.</p>

      <section v-for="m in modules" :key="m.key" class="mt-4 rounded-lg border border-gray-200 bg-white">
        <button class="flex w-full items-center justify-between px-4 py-2 text-left" @click="open[m.key] = !open[m.key]">
          <span class="font-medium text-gray-900">{{ m.label }}</span>
          <span class="text-xs text-gray-500">{{ countIn(m.rows) }} of {{ m.rows.length }} · {{ open[m.key] ? "hide" : "show" }}</span>
        </button>
        <div v-if="open[m.key]" class="overflow-x-auto border-t border-gray-100">
          <table class="w-full table-fixed text-xs">
            <colgroup><col class="w-56" /><col v-for="c in COLUMNS" :key="c.key" /><col class="w-24" /></colgroup>
            <thead class="bg-gray-50 text-gray-500">
              <tr><th class="px-3 py-2 text-left">Document</th>
                <th v-for="c in COLUMNS" :key="c.key" class="px-1 py-2 text-center font-medium">{{ c.label }}</th><th></th></tr>
            </thead>
            <tbody class="divide-y divide-gray-50">
              <tr v-for="r in m.rows" :key="r.doctype" :class="differs(r) ? 'bg-violet-50/50' : ''"
                  :data-testid="`row-${r.doctype}`">
                <td class="px-3 py-1.5 text-gray-900">{{ r.doctype }}
                  <span v-if="r.new" class="ml-1 rounded bg-amber-100 px-1 text-[10px] font-medium text-amber-800">New</span></td>
                <td v-for="c in COLUMNS" :key="c.key" class="px-1 py-1.5 text-center">
                  <input v-if="r.actions.includes(c.key)" type="checkbox" :checked="has(r.doctype, c.key)"
                         :data-testid="`cb-${r.doctype}-${c.key}`"
                         @change="toggle(r, c.key, ($event.target as HTMLInputElement).checked); ($event.target as HTMLInputElement).checked = has(r.doctype, c.key)" />
                </td>
                <td class="whitespace-nowrap px-2 text-right">
                  <button v-if="differs(r)" class="text-primary hover:underline" title="Use what this role has by default"
                          @click="useDefault(r)">use default</button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <label class="mt-4 block text-sm">
        <span class="font-medium text-gray-700">Why (kept with the change)</span>
        <input v-model="note" class="form-input mt-1" maxlength="1000" placeholder="e.g. Quotations go through the sales manager" />
      </label>
    </template>
  </div>
</template>
