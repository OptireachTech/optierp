<script setup lang="ts">
// What the roles being ticked would let this person do, before anything is saved: module by
// module in plain words, every action in a table, which role gives what, and warnings (a role
// that adds nothing, one meant for a practice, a module switched off here). The server works it
// out exactly as it will check it (POST /organisation/access-preview,
// docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §21).
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { api } from "@/api/client";
import type { ErrorEnvelope } from "@/types/core";
import type { AccessLevel, AccessPreview, DoctypeAccess } from "@/types/organisation";

const props = defineProps<{ roles: string[] }>();

const preview = ref<AccessPreview | null>(null);
const loading = ref(false);
const error = ref("");
let asked = 0;
let timer: ReturnType<typeof setTimeout> | undefined;

async function load(): Promise<void> {
  const ask = ++asked;
  loading.value = true;
  try {
    const { data } = await api.post<AccessPreview>("/organisation/access-preview", { roles: props.roles });
    if (ask === asked) {
      preview.value = data;
      error.value = "";
    }
  } catch (e) {
    if (ask === asked) error.value = (e as ErrorEnvelope).detail ?? "Could not work out their access";
  } finally {
    if (ask === asked) loading.value = false;
  }
}

watch(
  () => [...props.roles].sort().join("|"),
  () => {
    clearTimeout(timer);
    timer = setTimeout(load, 200);
  },
  { immediate: true },
);
onBeforeUnmount(() => clearTimeout(timer));

const LEVEL_LABEL: Record<AccessLevel, string> = {
  none: "No access", lookup: "Looks up", view: "View", enter: "Enter", manage: "Manage", full: "Everything",
};
const LEVEL_CLASS: Record<AccessLevel, string> = {
  none: "bg-gray-100 text-gray-500", lookup: "bg-gray-100 text-gray-700", view: "bg-sky-100 text-sky-800",
  enter: "bg-emerald-100 text-emerald-800", manage: "bg-violet-100 text-violet-800", full: "bg-violet-100 text-violet-800",
};
const LEVEL_MEANING: Record<AccessLevel, string> = {
  none: "Cannot open it.",
  lookup: "Only picks from its lists while doing other work, such as a customer on a delivery note.",
  view: "Reads, prints and runs reports; changes nothing.",
  enter: "Creates and edits; cannot cancel, amend or delete.",
  manage: "Creates and edits, and can also cancel, amend or delete.",
  full: "Everything here, with nothing held back.",
};
const LEGEND: AccessLevel[] = ["manage", "enter", "view", "lookup"];

// Columns of the action table, in the order a document lives.
const COLUMNS: { key: string; label: string; also?: string }[] = [
  { key: "read", label: "View" },
  { key: "create", label: "Create" },
  { key: "write", label: "Edit" },
  { key: "submit", label: "Submit" },
  { key: "cancel", label: "Cancel" },
  { key: "amend", label: "Amend" },
  { key: "delete", label: "Delete" },
  { key: "print", label: "Print" },
  { key: "email", label: "Email" },
  { key: "report", label: "Reports" },
  { key: "export", label: "Export", also: "download" },
];
const has = (d: DoctypeAccess, c: { key: string; also?: string }) =>
  d.actions.includes(c.key) || (!!c.also && d.actions.includes(c.also));
// Only the columns someone in this table actually has, so the table stays readable.
const columnsFor = (rows: DoctypeAccess[]) => COLUMNS.filter((c) => rows.some((d) => has(d, c)));

function names(rows: DoctypeAccess[], max = 6): string {
  const all = rows.map((d) => d.doctype);
  return all.length > max ? `${all.slice(0, max).join(", ")} and ${all.length - max} more` : all.join(", ");
}

// A module in sentences: what they submit, what they may only draft, what they can undo,
// what they only read; then the lists.
function sentences(rows: DoctypeAccess[]): { label: string; text: string; tone?: string }[] {
  const docs = rows.filter((d) => d.document);
  const lists = rows.filter((d) => !d.document);
  const a = (d: DoctypeAccess, ...keys: string[]) => keys.some((k) => d.actions.includes(k));
  const out: { label: string; text: string; tone?: string }[] = [];
  const submits = docs.filter((d) => a(d, "submit"));
  const drafts = docs.filter((d) => !a(d, "submit") && a(d, "create", "write"));
  const undoes = docs.filter((d) => a(d, "cancel", "amend", "delete"));
  const reads = docs.filter((d) => !a(d, "submit", "create", "write", "cancel", "amend", "delete"));
  if (submits.length) out.push({ label: "Creates and submits", text: names(submits) });
  if (drafts.length) out.push({ label: "Drafts only, cannot submit", text: names(drafts), tone: "text-amber-800" });
  if (undoes.length) out.push({ label: "Can cancel, amend or delete", text: names(undoes), tone: "text-violet-800" });
  else if (submits.length || drafts.length) out.push({ label: "Cannot cancel, amend or delete", text: "any document here" });
  if (reads.length) out.push({ label: "Only views", text: names(reads) });
  const editsLists = lists.filter((d) => a(d, "create", "write", "delete"));
  const readsLists = lists.filter((d) => !a(d, "create", "write", "delete"));
  if (editsLists.length) out.push({ label: "Adds and edits lists", text: names(editsLists) });
  if (readsLists.length) out.push({ label: "Reads lists", text: names(readsLists) });
  return out;
}

const modules = computed(() =>
  (preview.value?.modules ?? []).map((m) => ({
    ...m,
    lines: sentences(m.doctypes),
    documents: m.doctypes.filter((d) => d.document),
    lists: m.doctypes.filter((d) => !d.document),
  })),
);
</script>

<template>
  <section class="rounded-lg border border-gray-200 bg-white" data-testid="access-preview" aria-live="polite">
    <header class="border-b border-gray-100 px-4 py-3">
      <div class="flex items-center justify-between gap-2">
        <h2 class="text-sm font-semibold text-gray-900">What they will be able to do</h2>
        <span v-if="loading" class="text-xs text-gray-400">Working it out…</span>
      </div>
      <p class="mt-0.5 text-xs text-gray-500">
        <template v-if="preview?.company_name">In {{ preview.company_name }}, from the roles ticked. </template>
        Nothing is saved until you do.
      </p>
    </header>

    <div class="space-y-3 px-4 py-3 text-sm">
      <p v-if="error" class="text-red-600">{{ error }}</p>

      <p v-else-if="!roles.length" class="text-gray-600" data-testid="preview-empty">
        No role ticked yet. Without one they can sign in but open nothing. Tick a role to see what it allows.
      </p>

      <template v-else-if="preview">
        <ul v-if="preview.warnings.length" class="space-y-1 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
          <li v-for="w in preview.warnings" :key="w" data-testid="preview-warning">{{ w }}</li>
        </ul>

        <div v-if="preview.owner" class="rounded-md border border-violet-200 bg-violet-50 px-3 py-2 text-violet-900" data-testid="preview-owner">
          <p class="font-medium">Everything, like the owner.</p>
          <p class="mt-0.5 text-xs">Every module and every action, including adding and removing people, changing
            roles, settings and advisors, and seeing personal details. Give it only to someone who runs the business.</p>
        </div>

        <template v-else>
          <dl class="grid grid-cols-1 gap-1 rounded-md bg-gray-50 px-3 py-2 text-xs sm:grid-cols-2" data-testid="preview-legend">
            <div v-for="l in LEGEND" :key="l" class="flex items-start gap-2">
              <dt><span class="inline-block w-[4.5rem] whitespace-nowrap rounded-full px-2 py-0.5 text-center font-medium" :class="LEVEL_CLASS[l]">{{ LEVEL_LABEL[l] }}</span></dt>
              <dd class="text-gray-600">{{ LEVEL_MEANING[l] }}</dd>
            </div>
          </dl>

          <p v-if="!modules.length" class="text-gray-600">These roles open no module here.</p>

          <details v-for="m in modules" :key="m.module" class="rounded-md border border-gray-200"
                   :data-testid="`preview-module-${m.module}`">
            <summary class="cursor-pointer list-none px-3 py-2">
              <div class="flex items-center justify-between gap-2">
                <span class="font-medium text-gray-900">{{ m.label }}
                  <span v-if="!m.enabled" class="ml-1 rounded bg-gray-100 px-1.5 py-0.5 text-[11px] font-normal text-gray-500">switched off here</span>
                </span>
                <span class="shrink-0 rounded-full px-2 py-0.5 text-xs font-medium" :class="LEVEL_CLASS[m.level]"
                      :data-testid="`preview-level-${m.module}`">{{ LEVEL_LABEL[m.level] }}</span>
              </div>
              <p class="mt-0.5 text-xs text-gray-500">{{ LEVEL_MEANING[m.level] }} From {{ m.from_roles.join(", ") }}.</p>
              <ul class="mt-1.5 space-y-0.5 text-xs">
                <li v-for="line in m.lines" :key="line.label" :class="line.tone ?? 'text-gray-700'">
                  <span class="font-medium">{{ line.label }}:</span> {{ line.text }}
                </li>
              </ul>
              <span class="mt-1 inline-block text-xs text-primary">Every action, document by document ▾</span>
            </summary>
            <div class="overflow-x-auto border-t border-gray-100 px-3 py-2">
              <template v-for="part in [{ title: 'Documents', rows: m.documents }, { title: 'Lists and settings', rows: m.lists }]" :key="part.title">
                <table v-if="part.rows.length" class="mb-2 w-full text-xs">
                  <thead>
                    <tr class="text-gray-500">
                      <th class="py-1 pr-2 text-left font-medium">{{ part.title }}</th>
                      <th v-for="c in columnsFor(part.rows)" :key="c.key" class="px-1 py-1 text-center font-medium">{{ c.label }}</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="d in part.rows" :key="d.doctype" class="border-t border-gray-50">
                      <td class="py-1 pr-2 text-gray-900">{{ d.doctype }}</td>
                      <td v-for="c in columnsFor(part.rows)" :key="c.key" class="px-1 py-1 text-center">
                        <span v-if="has(d, c)" class="text-emerald-700" :aria-label="`${c.label}: yes`">✓</span>
                        <span v-else class="text-gray-300" :aria-label="`${c.label}: no`">–</span>
                      </td>
                    </tr>
                  </tbody>
                </table>
              </template>
            </div>
          </details>

          <p v-if="preview.no_access.length" class="text-xs text-gray-600" data-testid="preview-no-access">
            <span class="font-medium">No access to:</span> {{ preview.no_access.join(", ") }}.
          </p>
          <p class="text-xs" :class="preview.sees_personal_data.length ? 'text-amber-800' : 'text-gray-600'" data-testid="preview-pii">
            <template v-if="preview.sees_personal_data.length">
              <span class="font-medium">Sees personal details</span> (phone, email, PAN, bank) on:
              {{ preview.sees_personal_data.join(", ") }}.</template>
            <template v-else>Personal details (phone, email, PAN, bank) stay masked for them.</template>
          </p>
        </template>

        <div v-if="preview.roles.length" class="border-t border-gray-100 pt-3">
          <h3 class="text-xs font-semibold uppercase tracking-wide text-gray-500">Role by role</h3>
          <div v-for="r in preview.roles" :key="r.name" class="mt-2" :data-testid="`preview-role-${r.name}`">
            <p class="text-sm font-medium text-gray-900">{{ r.name }}
              <span v-if="r.customised" class="ml-1 rounded bg-sky-50 px-1.5 py-0.5 text-[11px] font-normal text-sky-800">changed for this company</span>
              <span v-if="r.adds_nothing" class="ml-1 rounded bg-amber-50 px-1.5 py-0.5 text-[11px] font-normal text-amber-800">adds nothing</span>
            </p>
            <ul class="mt-0.5 list-disc space-y-0.5 pl-5 text-xs text-gray-600">
              <li v-for="line in r.summary" :key="line">{{ line }}</li>
            </ul>
          </div>
        </div>
      </template>
    </div>
  </section>
</template>
