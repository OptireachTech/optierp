<script setup lang="ts">
// Step 0 of the wizard, and only for spreadsheets: what is each sheet, and which
// column is which field?
//
// A Tally XML export skips this entirely — the format *is* the mapping. A
// workbook cannot tell you which of its 40 sheets is the invoice list, so this
// is where a tester answers that once and, if they want, saves the answer so the
// next file from the same system is recognised on upload.
//
// Everything offered here comes from the backend's own shape catalogue, so the
// wizard can only ever describe a workbook the importer can actually read.
import { computed, ref, watch } from "vue";
import { api } from "@/api/client";
import type { ErrorEnvelope } from "@/types/core";
import type {
  MappingChild,
  MappingColumn,
  MappingField,
  MappingSheet,
  MigrationMapping,
} from "@/types/migration";

const props = defineProps<{ importId: string; status: string }>();
const emit = defineEmits<{ (e: "reparsed"): void }>();

const mapping = ref<MigrationMapping | null>(null);
const loading = ref(false);
const busy = ref("");
const error = ref<ErrorEnvelope | null>(null);
const notice = ref("");
const expanded = ref<string | null>(null);
const profileName = ref("");

/** Local, editable copy — nothing is sent until "Apply". */
const draft = ref<Record<string, MappingSheet["assigned"]>>({});
/** Voucher type (folded key) -> reserved type it imports as; "" = skip. */
const draftTypes = ref<Record<string, string>>({});
/** Per sheet: the line role and tab picked in "Add lines". */
const newRole = ref<Record<string, string>>({});
const newTab = ref<Record<string, string>>({});

// Kinds that produce masters or openings need to know which catalogue entity
// they feed; a voucher kind resolves its entity from the voucher type instead.
const ENTITY_KINDS = new Set([
  "ledger_master",
  "group_master",
  "item_master",
  "simple_master",
  "opening_ledger",
  "opening_stock",
]);

/**
 * Column the backend adds to a continuation sheet: the ledger an item row sits
 * under (Tally nests an invoice's items beneath its sales ledger). Mirrors
 * ROW_LEDGER in backend/app/services/migration/sources/profiles.py.
 */
const ROW_LEDGER = "optierp row ledger";
/** Fields that usually start a voucher, in the order they are tried. */
const VOUCHER_STARTS = ["date", "voucher_type", "number"];

const ROLE_LABELS: Record<string, string> = {
  ledger_lines: "ledger lines",
  item_lines: "item lines",
  bill_allocations: "bill references",
  bank_allocations: "bank details",
};

const editable = computed(() =>
  ["Draft", "Parsed", "Mapped", "Validated", "Failed", "Rolled Back"].includes(props.status),
);

const sheets = computed(() => mapping.value?.sheets ?? []);
const kinds = computed(() => mapping.value?.kinds ?? []);
const voucherTypes = computed(() => mapping.value?.voucher_types.found ?? []);
const typeChoices = computed(() => mapping.value?.voucher_types.choices ?? []);
const unplacedTypes = computed(() => voucherTypes.value.filter((t) => !draftTypes.value[t.key]));

const kindByKey = computed(() =>
  Object.fromEntries((mapping.value?.kinds ?? []).map((k) => [k.key, k])),
);

const assignedCount = computed(
  () => sheets.value.filter((s) => draft.value[s.name]?.kind && draft.value[s.name]?.kind !== "reference").length,
);
const blockedSheets = computed(() => sheets.value.filter((s) => s.missing.length > 0));

/** The backend's header folding, so tab names compare the way it compares them. */
function fold(text: string): string {
  return text.trim().toLowerCase().replace(/_/g, " ").replace(/[^a-z0-9 ]+/g, " ").replace(/\s+/g, " ").trim();
}

function fieldsFor(sheetName: string): MappingField[] {
  const kind = draft.value[sheetName]?.kind;
  return kind ? (kindByKey.value[kind]?.fields ?? []) : [];
}

function childFields(role: string): MappingField[] {
  return mapping.value?.child_fields[role] ?? [];
}

function continued(sheetName: string): boolean {
  return (draft.value[sheetName]?.continuation?.length ?? 0) > 0;
}

function sameTab(sheetName: string, child: MappingChild): boolean {
  return fold(child.sheet) === fold(sheetName);
}

/** With continuation rows the record is the join, so no document-ID column is asked for. */
function visibleFields(sheetName: string): MappingField[] {
  return fieldsFor(sheetName).filter((f) => !(f.name === "key" && continued(sheetName)));
}

function visibleChildFields(sheetName: string, child: MappingChild): MappingField[] {
  return childFields(child.role).filter(
    (f) => !(f.name === "key" && continued(sheetName) && sameTab(sheetName, child)),
  );
}

async function load(): Promise<void> {
  loading.value = true;
  error.value = null;
  try {
    const { data } = await api.get<MigrationMapping>(`/migration/imports/${props.importId}/mapping`);
    mapping.value = data;
    profileName.value = data.profile.saved ? data.profile.label : "";
    draft.value = Object.fromEntries(
      data.sheets.map((s) => [
        s.name,
        s.assigned
          ? {
              ...s.assigned,
              continuation: [...(s.assigned.continuation ?? [])],
              columns: { ...s.assigned.columns },
              children: s.assigned.children.map((c) => ({ ...c, columns: { ...c.columns } })),
            }
          : null,
      ]),
    );
    // Pre-select what each name suggests; the tester confirms by applying.
    draftTypes.value = Object.fromEntries(
      data.voucher_types.found.map((t) => [t.key, t.mapped ?? t.suggested ?? ""]),
    );
  } catch (e) {
    error.value = e as ErrorEnvelope;
  } finally {
    loading.value = false;
  }
}

function setKind(sheetName: string, kind: string): void {
  if (!kind) {
    draft.value[sheetName] = null;
    return;
  }
  const current = draft.value[sheetName];
  const spec = kindByKey.value[kind];
  const has = (field: string) => (spec?.fields ?? []).some((f) => f.name === field);
  draft.value[sheetName] = {
    kind,
    entity: current?.entity ?? null,
    key: current?.key ?? null,
    reason: current?.reason ?? "",
    constants: current?.constants ?? {},
    continuation: (current?.continuation ?? []).filter(has),
    // Changing the shape changes which fields exist, so a column mapped to a
    // field the new shape does not have would be silently kept and then ignored.
    // Keeping only the ones that still mean something is the honest reset.
    columns: Object.fromEntries(Object.entries(current?.columns ?? {}).filter(([field]) => has(field))),
    children: (current?.children ?? []).filter((c) => spec?.child_roles.includes(c.role)),
  };
}

function setColumn(sheetName: string, field: string, header: string): void {
  const assigned = draft.value[sheetName];
  if (!assigned) return;
  if (header) assigned.columns[field] = header;
  else delete assigned.columns[field];
}

function setChildColumn(child: MappingChild, field: string, header: string): void {
  if (header) child.columns[field] = header;
  else delete child.columns[field];
}

function columnsOf(sheetName: string): MappingColumn[] {
  return sheets.value.find((s) => s.name === sheetName)?.columns ?? [];
}

/** Columns a line field can come from; on a continuation tab an item may take its row's ledger. */
function childOptions(sheetName: string, child: MappingChild, field: string): MappingColumn[] {
  const own = columnsOf(child.sheet);
  if (field === "account" && child.role === "item_lines" && continued(sheetName) && sameTab(sheetName, child)) {
    return [...own, { header: ROW_LEDGER, label: "↳ the ledger this item row sits under", samples: [] }];
  }
  return own;
}

// --- continuation rows ---------------------------------------------------------------

/** What starts a record, by default: the voucher's identity, or a master's name. */
function defaultStarts(sheetName: string): string[] {
  const assigned = draft.value[sheetName];
  if (!assigned) return [];
  const names = fieldsFor(sheetName).map((f) => f.name);
  const mapped = (f: string) => names.includes(f) && !!assigned.columns[f];
  const voucher = VOUCHER_STARTS.filter(mapped);
  if (voucher.length) return voucher;
  if (mapped("name")) return ["name"];
  const required = fieldsFor(sheetName).find((f) => f.required && mapped(f.name));
  return required ? [required.name] : [];
}

function setContinued(sheetName: string, on: boolean): void {
  const assigned = draft.value[sheetName];
  if (!assigned) return;
  assigned.continuation = on ? defaultStarts(sheetName) : [];
  if (on && !assigned.continuation.length) {
    error.value = {
      detail: "Map the column that starts each record first (the voucher date or number, or the name).",
    } as ErrorEnvelope;
  }
}

function toggleStart(sheetName: string, field: string, on: boolean): void {
  const assigned = draft.value[sheetName];
  if (!assigned) return;
  const next = new Set(assigned.continuation);
  if (on) next.add(field);
  else next.delete(field);
  assigned.continuation = fieldsFor(sheetName).map((f) => f.name).filter((f) => next.has(f));
}

/** A start field with no column would make every row a continuation of nothing. */
function unmappedStarts(sheetName: string): string[] {
  const assigned = draft.value[sheetName];
  return (assigned?.continuation ?? []).filter((f) => !assigned?.columns[f]);
}

function fieldLabel(sheetName: string, field: string): string {
  return fieldsFor(sheetName).find((f) => f.name === field)?.label ?? field;
}

// --- line sheets ---------------------------------------------------------------------

function freeRoles(sheetName: string): string[] {
  const assigned = draft.value[sheetName];
  if (!assigned) return [];
  const taken = new Set(assigned.children.map((c) => c.role));
  return (kindByKey.value[assigned.kind]?.child_roles ?? []).filter((r) => !taken.has(r));
}

function addChild(sheetName: string): void {
  const assigned = draft.value[sheetName];
  const role = newRole.value[sheetName] || freeRoles(sheetName)[0];
  if (!assigned || !role) return;
  assigned.children.push({
    sheet: newTab.value[sheetName] || sheetName,
    role,
    key: "",
    constants: {},
    columns: {},
  });
  newRole.value[sheetName] = "";
}

/** A ledger-line constant: which way round a sign-only amount column is written. */
const NEGATIVE_IS_CREDIT = "negative_is_credit";

function setAmountSign(child: { constants: Record<string, string> }, negativeIsCredit: boolean): void {
  const constants = { ...(child.constants ?? {}) };
  if (negativeIsCredit) constants.amount_sign = NEGATIVE_IS_CREDIT;
  else delete constants.amount_sign;
  child.constants = constants;
}

function removeChild(sheetName: string, index: number): void {
  draft.value[sheetName]?.children.splice(index, 1);
}

// --- voucher types -------------------------------------------------------------------

function hasVoucherType(sheetName: string): boolean {
  return fieldsFor(sheetName).some((f) => f.name === "voucher_type");
}

/** "Every voucher on this sheet is a …", for files with no voucher-type column. */
function setTypeConstant(sheetName: string, value: string): void {
  const assigned = draft.value[sheetName];
  if (!assigned) return;
  const constants = { ...assigned.constants };
  if (value) constants.voucher_type = value;
  else delete constants.voucher_type;
  assigned.constants = constants;
}

/** Tally's reserved groups, offered when a ledger sheet has no group column. */
const PARTY_GROUPS = [
  "Sundry Debtors", "Sundry Creditors", "Bank Accounts", "Cash-in-Hand", "Duties & Taxes",
  "Sales Accounts", "Purchase Accounts", "Direct Expenses", "Indirect Expenses",
  "Direct Incomes", "Indirect Incomes", "Capital Account", "Loans (Liability)",
];

/** "Every ledger on this sheet is under …", for files with no group column. */
function setGroupConstant(sheetName: string, value: string): void {
  const assigned = draft.value[sheetName];
  if (!assigned) return;
  const constants = { ...assigned.constants };
  if (value.trim()) constants.parent = value.trim();
  else delete constants.parent;
  assigned.constants = constants;
}

function typeMap(): Record<string, string> {
  const out: Record<string, string> = { ...(mapping.value?.voucher_types.mapped ?? {}) };
  for (const t of voucherTypes.value) {
    const chosen = draftTypes.value[t.key];
    if (chosen) out[t.key] = chosen;
    else delete out[t.key];
  }
  return out;
}

// --- the wire format -----------------------------------------------------------------

/**
 * The stored mapping with this screen's edits on top. Starting from the stored
 * definition keeps what this screen never shows (account vocabularies, the
 * signature, tabs recognised by their columns) through Apply and Save.
 */
function definition(): Record<string, unknown> {
  const base = mapping.value;
  if (!base) return {};
  const stored = base.profile.definition ?? {};
  const before = new Map((stored.sheets ?? []).map((s) => [fold(s.sheet), s]));
  return {
    ...stored,
    key: base.profile.key === "custom" ? "custom" : base.profile.key,
    label: base.profile.label,
    app: base.profile.app,
    notes: base.profile.notes,
    defaults: base.defaults,
    voucher_types: typeMap(),
    sheets: sheets.value
      .filter((s) => draft.value[s.name])
      .map((s) => {
        const a = draft.value[s.name]!;
        const fingerprint = before.get(fold(s.name))?.fingerprint;
        return {
          ...(fingerprint?.length ? { fingerprint } : {}),
          sheet: s.name,
          kind: a.kind,
          entity: a.entity,
          key: a.key,
          reason: a.reason,
          constants: a.constants,
          continuation: a.continuation ?? [],
          columns: Object.fromEntries(Object.entries(a.columns).map(([f, h]) => [f, [h]])),
          children: a.children.map((c) => ({
            sheet: c.sheet,
            role: c.role,
            key: c.key || c.columns.key || "",
            constants: c.constants,
            columns: Object.fromEntries(Object.entries(c.columns).map(([f, h]) => [f, [h]])),
          })),
        };
      }),
  };
}

async function act(label: string, run: () => Promise<void>): Promise<void> {
  busy.value = label;
  error.value = null;
  notice.value = "";
  try {
    await run();
  } catch (e) {
    error.value = e as ErrorEnvelope;
  } finally {
    busy.value = "";
  }
}

const apply = () =>
  act("apply", async () => {
    await api.put(`/migration/imports/${props.importId}/mapping`, { definition: definition() });
    notice.value = "Mapping applied — the file was read again into fresh staging rows.";
    await load();
    emit("reparsed");
  });

const usePreset = (key: string) =>
  act("preset", async () => {
    await api.put(`/migration/imports/${props.importId}/mapping`, { profile: key });
    notice.value = "Switched mapping and re-read the file.";
    await load();
    emit("reparsed");
  });

const saveProfile = () =>
  act("save", async () => {
    await api.post("/migration/sources", {
      label: profileName.value.trim(),
      source_app: mapping.value?.profile.app,
      definition: definition(),
    });
    notice.value = `Saved as "${profileName.value.trim()}". The next workbook of this shape is recognised on upload.`;
  });

watch(() => props.importId, load, { immediate: true });
</script>

<template>
  <div>
    <p v-if="loading" class="text-sm text-gray-500">Reading the workbook…</p>

    <div v-else-if="mapping">
      <!-- What we think this file is -->
      <div class="mb-4 rounded border border-blue-100 bg-blue-50 p-3">
        <div class="flex flex-wrap items-start justify-between gap-3">
          <div>
            <p class="text-sm font-medium text-blue-900">
              Reading this as: {{ mapping.profile.label }}
              <span v-if="mapping.profile.saved" class="ml-1 rounded bg-blue-200 px-1.5 py-0.5 text-xs">
                your saved mapping
              </span>
            </p>
            <p class="mt-0.5 text-xs text-blue-800">
              {{ assignedCount }} of {{ sheets.length }} sheet(s) will be imported.
              <span v-if="blockedSheets.length" class="font-medium">
                {{ blockedSheets.length }} still need a required column.
              </span>
            </p>
            <p v-if="mapping.profile.notes" class="mt-1 max-w-3xl text-xs text-blue-700">
              {{ mapping.profile.notes }}
            </p>
          </div>
          <div v-if="editable" class="flex flex-wrap items-center gap-2">
            <label class="text-xs text-blue-900">Use a different mapping</label>
            <select
              class="rounded border border-blue-200 bg-white px-2 py-1 text-xs"
              :disabled="!!busy"
              @change="usePreset(($event.target as HTMLSelectElement).value)"
            >
              <option value="">Choose…</option>
              <option v-for="c in mapping.candidates" :key="c.key" :value="c.key">
                {{ c.label }} — {{ c.confidence }}% match
              </option>
            </select>
          </div>
        </div>
      </div>

      <div v-if="notice" class="mb-3 rounded border border-green-200 bg-green-50 p-2 text-sm text-green-800">
        {{ notice }}
      </div>
      <div v-if="error" class="mb-3 rounded border border-red-200 bg-red-50 p-2 text-sm text-red-800">
        {{ error.detail }}
      </div>

      <div
        v-if="Object.keys(mapping.unreadable_sheets).length"
        class="mb-3 rounded border border-amber-200 bg-amber-50 p-2 text-xs text-amber-800"
      >
        <span class="font-medium">Not read at all:</span>
        <span v-for="(why, name) in mapping.unreadable_sheets" :key="name"> {{ name }} ({{ why }}); </span>
      </div>

      <!-- Voucher types the file uses that OptiERP does not know by name -->
      <div
        v-if="voucherTypes.length"
        class="mb-4 rounded border border-gray-200 p-3"
        data-testid="voucher-types"
      >
        <p class="text-sm font-medium text-gray-900">Voucher types</p>
        <p class="mt-0.5 max-w-3xl text-xs text-gray-600">
          Your file uses voucher types of its own. Say what each one is so its vouchers come
          across as the right document. Where the name says what it is, the choice is filled
          in for you. Check it, then apply.
          <span v-if="unplacedTypes.length" class="font-medium text-amber-700">
            {{ unplacedTypes.length }} type(s) will be skipped as things stand.
          </span>
        </p>
        <table class="mt-2 text-sm">
          <thead class="border-b border-gray-200 text-left text-xs uppercase text-gray-500">
            <tr>
              <th class="py-1 pr-4">In your file</th>
              <th class="py-1 pr-4">Vouchers</th>
              <th class="py-1">Import as</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-gray-100">
            <tr v-for="t in voucherTypes" :key="t.key">
              <td class="py-1 pr-4 font-medium text-gray-900">{{ t.name }}</td>
              <td class="py-1 pr-4 text-gray-600">{{ t.count }}</td>
              <td class="py-1">
                <select
                  v-model="draftTypes[t.key]"
                  class="w-64 rounded border border-gray-300 px-2 py-1 text-sm"
                  :disabled="!editable"
                  :data-testid="`voucher-type-${t.key}`"
                >
                  <option value="">— skip these vouchers —</option>
                  <option v-for="c in typeChoices" :key="c.name" :value="c.name">
                    {{ c.name }} → {{ c.target }}
                  </option>
                </select>
                <span
                  v-if="!t.mapped && t.suggested && draftTypes[t.key] === t.suggested"
                  class="ml-2 text-xs text-gray-500"
                >
                  suggested from the name
                </span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- Sheet by sheet -->
      <div class="space-y-2">
        <div v-for="sheet in sheets" :key="sheet.name" class="rounded border border-gray-200">
          <button
            type="button"
            class="flex w-full items-center justify-between gap-3 px-3 py-2 text-left hover:bg-gray-50"
            @click="expanded = expanded === sheet.name ? null : sheet.name"
          >
            <div class="min-w-0">
              <span class="font-medium text-gray-900">{{ sheet.name }}</span>
              <span class="ml-2 text-xs text-gray-500">
                {{ sheet.rows }} row(s) · {{ sheet.columns.length }} column(s)
                <template v-if="sheet.header_row > 1"> · headings on row {{ sheet.header_row }}</template>
              </span>
              <p
                v-if="draft[sheet.name]?.kind === 'reference' && draft[sheet.name]?.reason"
                class="mt-0.5 max-w-3xl truncate text-xs text-gray-500"
                :title="draft[sheet.name]!.reason"
              >
                {{ draft[sheet.name]!.reason }}
              </p>
            </div>
            <div class="flex shrink-0 items-center gap-2">
              <span
                v-if="sheet.parent"
                class="rounded bg-gray-100 px-2 py-0.5 text-xs text-gray-600"
                :title="`Read as the ${sheet.parent.role.replace('_', ' ')} of ${sheet.parent.sheet}`"
              >
                lines of {{ sheet.parent.sheet }}
              </span>
              <span
                v-else-if="draft[sheet.name]?.kind === 'reference'"
                class="rounded bg-gray-100 px-2 py-0.5 text-xs text-gray-600"
              >
                not imported
              </span>
              <span
                v-else-if="draft[sheet.name]"
                class="rounded bg-green-50 px-2 py-0.5 text-xs text-green-700"
              >
                {{ kindByKey[draft[sheet.name]!.kind]?.label ?? draft[sheet.name]!.kind }}
              </span>
              <span v-else class="rounded bg-amber-50 px-2 py-0.5 text-xs text-amber-700">unassigned</span>
              <span
                v-if="continued(sheet.name)"
                class="rounded bg-indigo-50 px-2 py-0.5 text-xs text-indigo-700"
              >
                multi-row records
              </span>
              <span v-if="sheet.missing.length" class="rounded bg-red-50 px-2 py-0.5 text-xs text-red-700">
                missing {{ sheet.missing.join(", ") }}
              </span>
              <span class="text-gray-400">{{ expanded === sheet.name ? "▾" : "▸" }}</span>
            </div>
          </button>

          <div v-if="expanded === sheet.name" class="border-t border-gray-200 px-3 py-3">
            <p v-if="sheet.parent" class="text-sm text-gray-600">
              These rows are read as the
              <span class="font-medium">{{ sheet.parent.role.replace("_", " ") }}</span>
              of <span class="font-medium">{{ sheet.parent.sheet }}</span>. Change the column
              mapping there.
            </p>

            <template v-else>
              <div
                v-if="draft[sheet.name]?.kind === 'reference' && draft[sheet.name]?.reason"
                class="mb-3 rounded border border-gray-200 bg-gray-50 p-3"
              >
                <p class="text-xs font-semibold uppercase tracking-wide text-gray-500">
                  Why this sheet is not imported
                </p>
                <p class="mt-1 max-w-3xl text-sm text-gray-700">
                  {{ draft[sheet.name]!.reason }}
                </p>
                <p class="mt-2 text-xs text-gray-500">
                  You can still map it yourself below if your file means something
                  different by this sheet — nothing here is locked.
                </p>
              </div>

              <div class="flex flex-wrap items-end gap-3">
                <label class="text-sm">
                  <span class="block text-xs text-gray-500">This sheet is</span>
                  <select
                    class="mt-0.5 rounded border border-gray-300 px-2 py-1 text-sm"
                    :disabled="!editable"
                    :value="draft[sheet.name]?.kind ?? ''"
                    data-testid="sheet-kind"
                    @change="setKind(sheet.name, ($event.target as HTMLSelectElement).value)"
                  >
                    <option value="">— not imported —</option>
                    <option v-for="k in kinds" :key="k.key" :value="k.key">{{ k.label }}</option>
                  </select>
                </label>

                <label v-if="draft[sheet.name] && ENTITY_KINDS.has(draft[sheet.name]!.kind)" class="text-sm">
                  <span class="block text-xs text-gray-500">Becomes</span>
                  <select
                    v-model="draft[sheet.name]!.entity"
                    class="mt-0.5 rounded border border-gray-300 px-2 py-1 text-sm"
                    :disabled="!editable"
                  >
                    <option :value="null">— pick one —</option>
                    <option v-for="e in mapping.entities" :key="e.key" :value="e.key">
                      {{ e.label }} → {{ e.target }}
                    </option>
                  </select>
                </label>
              </div>

              <p v-if="draft[sheet.name] && kindByKey[draft[sheet.name]!.kind]?.notes" class="mt-2 max-w-3xl text-xs text-gray-500">
                {{ kindByKey[draft[sheet.name]!.kind]?.notes }}
              </p>

              <!-- One record over several rows -->
              <div
                v-if="draft[sheet.name] && draft[sheet.name]!.kind !== 'reference'"
                class="mt-3 rounded border border-indigo-100 bg-indigo-50/40 p-3"
              >
                <label class="flex items-start gap-2 text-sm">
                  <input
                    type="checkbox"
                    class="mt-0.5"
                    :checked="continued(sheet.name)"
                    :disabled="!editable"
                    data-testid="continuation-toggle"
                    @change="setContinued(sheet.name, ($event.target as HTMLInputElement).checked)"
                  />
                  <span>
                    <span class="font-medium text-gray-900">One record spans several rows</span>
                    <span class="block text-xs text-gray-600">
                      Tick this when a voucher's date, type or number is written on its first row
                      only, with one row per further ledger or item below it, as Tally and Busy
                      write them. A row with the fields below all blank continues the record above.
                    </span>
                  </span>
                </label>
                <div v-if="continued(sheet.name)" class="mt-2 pl-6">
                  <p class="text-xs text-gray-500">A new record starts on a row with any of:</p>
                  <div class="mt-1 flex flex-wrap gap-3">
                    <label
                      v-for="f in fieldsFor(sheet.name).filter((x) => draft[sheet.name]!.columns[x.name] || draft[sheet.name]!.continuation.includes(x.name))"
                      :key="f.name"
                      class="flex items-center gap-1 text-sm"
                    >
                      <input
                        type="checkbox"
                        :checked="draft[sheet.name]!.continuation.includes(f.name)"
                        :disabled="!editable"
                        @change="toggleStart(sheet.name, f.name, ($event.target as HTMLInputElement).checked)"
                      />
                      {{ f.label }}
                    </label>
                  </div>
                  <p v-if="unmappedStarts(sheet.name).length" class="mt-1 text-xs text-red-700">
                    {{ unmappedStarts(sheet.name).map((f) => fieldLabel(sheet.name, f)).join(", ") }}
                    has no column, so it can never start a record. Map it, or untick it.
                  </p>
                  <p class="mt-1 text-xs text-gray-500">
                    Lines on this same sheet are joined to their record automatically. Add them
                    below with "this sheet" as the source.
                  </p>
                </div>
              </div>

              <!-- Column mapping -->
              <table v-if="draft[sheet.name]" class="mt-3 w-full text-sm">
                <thead class="border-b border-gray-200 text-left text-xs uppercase text-gray-500">
                  <tr>
                    <th class="py-1 pr-3">Field</th>
                    <th class="py-1 pr-3">Column in your file</th>
                    <th class="py-1">Sample values</th>
                  </tr>
                </thead>
                <tbody class="divide-y divide-gray-100">
                  <tr v-for="f in visibleFields(sheet.name)" :key="f.name">
                    <td class="py-1 pr-3 align-top">
                      <span :class="f.required ? 'font-medium text-gray-900' : 'text-gray-700'">
                        {{ f.label }}
                      </span>
                      <span v-if="f.required" class="ml-1 text-xs text-red-600">required</span>
                    </td>
                    <td class="py-1 pr-3 align-top">
                      <select
                        class="w-56 rounded border border-gray-300 px-2 py-1 text-sm"
                        :disabled="!editable"
                        :value="draft[sheet.name]!.columns[f.name] ?? ''"
                        :data-testid="`field-${f.name}`"
                        @change="setColumn(sheet.name, f.name, ($event.target as HTMLSelectElement).value)"
                      >
                        <option value="">—</option>
                        <option v-for="c in columnsOf(sheet.name)" :key="c.header" :value="c.header">
                          {{ c.label }}
                        </option>
                      </select>
                      <div
                        v-if="f.name === 'voucher_type' && hasVoucherType(sheet.name) && !draft[sheet.name]!.columns.voucher_type"
                        class="mt-1"
                      >
                        <label class="text-xs text-gray-500">
                          or every voucher on this sheet is a
                          <select
                            class="ml-1 rounded border border-gray-300 px-1 py-0.5 text-xs"
                            :disabled="!editable"
                            :value="draft[sheet.name]!.constants.voucher_type ?? ''"
                            data-testid="voucher-type-constant"
                            @change="setTypeConstant(sheet.name, ($event.target as HTMLSelectElement).value)"
                          >
                            <option value="">—</option>
                            <option v-for="c in typeChoices" :key="c.name" :value="c.name">{{ c.name }}</option>
                          </select>
                        </label>
                      </div>
                      <div
                        v-if="f.name === 'parent' && draft[sheet.name]!.kind === 'ledger_master' && !draft[sheet.name]!.columns.parent"
                        class="mt-1"
                      >
                        <label class="text-xs text-gray-500">
                          or every ledger on this sheet is under
                          <input
                            class="ml-1 w-40 rounded border border-gray-300 px-1 py-0.5 text-xs"
                            list="tally-reserved-groups"
                            :disabled="!editable"
                            :value="draft[sheet.name]!.constants.parent ?? ''"
                            data-testid="group-constant"
                            @change="setGroupConstant(sheet.name, ($event.target as HTMLInputElement).value)"
                          />
                          <datalist id="tally-reserved-groups">
                            <option v-for="g in PARTY_GROUPS" :key="g" :value="g" />
                          </datalist>
                        </label>
                      </div>
                    </td>
                    <td class="py-1 align-top text-xs text-gray-500">
                      {{
                        (columnsOf(sheet.name).find(
                          (c) => c.header === draft[sheet.name]!.columns[f.name],
                        )?.samples ?? []).join(" · ")
                      }}
                    </td>
                  </tr>
                </tbody>
              </table>

              <!-- Line sheets -->
              <div
                v-for="(child, index) in draft[sheet.name]?.children ?? []"
                :key="child.sheet + child.role"
                class="mt-4 rounded bg-gray-50 p-3"
                :data-testid="`lines-${child.role}`"
              >
                <div class="flex items-center justify-between gap-3">
                  <p class="text-sm font-medium text-gray-900">
                    {{ ROLE_LABELS[child.role] ?? child.role.replace("_", " ") }} —
                    <span class="font-normal text-gray-600">
                      {{ sameTab(sheet.name, child) ? "from this sheet" : `from ${child.sheet}` }}
                    </span>
                  </p>
                  <button
                    v-if="editable"
                    type="button"
                    class="text-xs text-red-700 hover:underline"
                    @click="removeChild(sheet.name, index)"
                  >
                    Remove
                  </button>
                </div>
                <p
                  v-if="!sameTab(sheet.name, child) || !continued(sheet.name)"
                  class="mt-1 text-xs text-gray-500"
                >
                  Lines are joined to their record by the Document ID: map it here and on the
                  sheet above.
                </p>
                <table class="mt-2 w-full text-sm">
                  <tbody class="divide-y divide-gray-200">
                    <tr v-for="f in visibleChildFields(sheet.name, child)" :key="f.name">
                      <td class="w-56 py-1 pr-3 align-top">
                        <span :class="f.required ? 'font-medium text-gray-900' : 'text-gray-700'">
                          {{ f.label }}
                        </span>
                        <span v-if="f.required" class="ml-1 text-xs text-red-600">required</span>
                      </td>
                      <td class="py-1">
                        <select
                          class="w-56 rounded border border-gray-300 px-2 py-1 text-sm"
                          :disabled="!editable"
                          :value="child.columns[f.name] ?? ''"
                          :data-testid="`line-${child.role}-${f.name}`"
                          @change="setChildColumn(child, f.name, ($event.target as HTMLSelectElement).value)"
                        >
                          <option value="">—</option>
                          <option
                            v-for="c in childOptions(sheet.name, child, f.name)"
                            :key="c.header"
                            :value="c.header"
                          >
                            {{ c.label }}
                          </option>
                        </select>
                      </td>
                    </tr>
                  </tbody>
                </table>
                <label
                  v-if="child.role === 'ledger_lines' && child.columns.amount && !child.columns.dr_cr"
                  class="mt-2 flex items-start gap-2 text-sm"
                >
                  <input
                    type="checkbox"
                    class="mt-0.5"
                    :checked="child.constants?.amount_sign === NEGATIVE_IS_CREDIT"
                    :disabled="!editable"
                    data-testid="negative-is-credit"
                    @change="setAmountSign(child, ($event.target as HTMLInputElement).checked)"
                  />
                  <span>
                    <span class="font-medium text-gray-900">Negative amounts are credits</span>
                    <span class="block text-xs text-gray-600">
                      With no Dr/Cr column the sign says the side. Left unticked, a negative
                      amount is a debit, as in a Tally XML export. Tick it for sheets written
                      the other way round, such as Tally's "Amount in Same Column" layout.
                    </span>
                  </span>
                </label>
              </div>

              <div
                v-if="editable && draft[sheet.name] && freeRoles(sheet.name).length"
                class="mt-3 flex flex-wrap items-end gap-2"
              >
                <label class="text-sm">
                  <span class="block text-xs text-gray-500">Add lines</span>
                  <select
                    v-model="newRole[sheet.name]"
                    class="mt-0.5 rounded border border-gray-300 px-2 py-1 text-sm"
                    data-testid="add-lines-role"
                  >
                    <option value="">{{ ROLE_LABELS[freeRoles(sheet.name)[0]] }}</option>
                    <option v-for="r in freeRoles(sheet.name).slice(1)" :key="r" :value="r">
                      {{ ROLE_LABELS[r] ?? r }}
                    </option>
                  </select>
                </label>
                <label class="text-sm">
                  <span class="block text-xs text-gray-500">from</span>
                  <select
                    v-model="newTab[sheet.name]"
                    class="mt-0.5 rounded border border-gray-300 px-2 py-1 text-sm"
                  >
                    <option value="">this sheet</option>
                    <option v-for="s in sheets.filter((x) => x.name !== sheet.name)" :key="s.name" :value="s.name">
                      {{ s.name }}
                    </option>
                  </select>
                </label>
                <button
                  type="button"
                  class="btn-secondary"
                  data-testid="add-lines"
                  @click="addChild(sheet.name)"
                >
                  Add
                </button>
              </div>
            </template>
          </div>
        </div>
      </div>

      <!-- Apply / save -->
      <div v-if="editable" class="mt-4 flex flex-wrap items-end gap-3 border-t border-gray-200 pt-3">
        <button class="btn-primary" :disabled="!!busy" data-testid="apply-mapping" @click="apply">
          {{ busy === "apply" ? "Re-reading…" : "Apply mapping & re-read the file" }}
        </button>
        <div class="flex items-end gap-2">
          <label class="text-sm">
            <span class="block text-xs text-gray-500">Save this mapping as</span>
            <input
              v-model="profileName"
              class="mt-0.5 w-56 rounded border border-gray-300 px-2 py-1 text-sm"
              placeholder="e.g. Busy 21 export"
            />
          </label>
          <button
            class="btn-secondary"
            :disabled="!!busy || !profileName.trim()"
            @click="saveProfile"
          >
            {{ busy === "save" ? "Saving…" : "Save profile" }}
          </button>
        </div>
      </div>
      <p v-else class="mt-4 text-sm text-gray-500">
        This import has already run, so its mapping is fixed. Roll it back to change it.
      </p>
    </div>
  </div>
</template>
