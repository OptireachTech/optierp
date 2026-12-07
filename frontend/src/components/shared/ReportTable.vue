<script setup lang="ts">
// Renders any report from the standard envelope: columns drive the formatting, so a new report
// needs no screen code of its own. Used by Business Reports (analytics) and Financial Reports.
//
// Interactive by default: click a column heading to sort (again to reverse, a third time to go back
// to the report's own order), type in the search box to narrow the rows, and — when the parent
// passes `rowClickable` — click a row to drill into it. `totalKeys` adds a totals row that adds up
// only the rows on screen, so it stays right while you search.
import { computed, ref, watch } from "vue";
import { RouterLink } from "vue-router";
import InfoTip from "@/components/shared/InfoTip.vue";
import { formatCurrency, formatDate, formatNumber, formatQty } from "@/utils/format";
import type { DrillLink, ReportColumn, ReportResult } from "@/types/analytics";

type Row = Record<string, unknown>;

const props = withDefaults(
  defineProps<{
    report: ReportResult;
    currency?: string;
    sortable?: boolean;
    searchable?: boolean;
    /** Columns to add up into a totals row (over the rows on screen). */
    totalKeys?: string[];
    /** Which rows count towards the totals row (e.g. leaf accounts only). */
    totalFilter?: (row: Row) => boolean;
    /** Extra totals-row cells worked out from the sums, e.g. a margin %. */
    totalDerive?: (sums: Record<string, number>) => Row;
    /** Rows to hide before search/sort (e.g. folded groups, zero balances). */
    rowFilter?: (row: Row) => boolean;
    rowClass?: (row: Row) => string;
    cellClass?: (key: string, row: Row) => string;
    /** Indent level of the first column, for account trees. */
    indent?: (row: Row) => number;
    rowClickable?: (row: Row) => boolean;
    emptyText?: string;
  }>(),
  {
    currency: "INR",
    sortable: true,
    searchable: true,
    emptyText: "Nothing to show for these filters.",
  },
);
const emit = defineEmits<{ rowClick: [row: Row] }>();
const search = defineModel<string>("search", { default: "" });

function cell(col: ReportColumn, value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  switch (col.type) {
    case "money":
      return formatCurrency(value as string | number, props.currency);
    case "percent":
      return `${formatNumber(value as string | number)}%`;
    case "qty":
      return formatQty(value as string | number);
    case "int":
      return String(Number(value));
    case "date":
      return formatDate(String(value));
    default:
      return String(value);
  }
}

// A column can take its format from a field on each row (type_key), for mixed money/count tables.
function typeOf(col: ReportColumn, row: Row): ReportColumn["type"] {
  const own = col.type_key ? row[col.type_key] : undefined;
  return typeof own === "string" ? (own as ReportColumn["type"]) : col.type;
}

const numericType = (t: ReportColumn["type"]): boolean =>
  t === "money" || t === "percent" || t === "qty" || t === "int";
const numeric = (col: ReportColumn): boolean => numericType(col.type);

// --- search & sort ---------------------------------------------------------------------------
const sortKey = ref<string | null>(null);
const sortDir = ref<1 | -1>(1);

// A different report starts in its own order with no search.
watch(
  () => props.report.id,
  () => {
    sortKey.value = null;
    search.value = "";
  },
);

function toggleSort(col: ReportColumn): void {
  if (!props.sortable) return;
  if (sortKey.value !== col.key) {
    sortKey.value = col.key;
    sortDir.value = numeric(col) ? -1 : 1; // biggest numbers first, names A→Z
  } else if (sortDir.value === (numeric(col) ? -1 : 1)) {
    sortDir.value = sortDir.value === 1 ? -1 : 1;
  } else {
    sortKey.value = null;
  }
}

function ariaSort(col: ReportColumn): "ascending" | "descending" | "none" {
  if (sortKey.value !== col.key) return "none";
  return sortDir.value === 1 ? "ascending" : "descending";
}

const baseRows = computed<Row[]>(() =>
  props.rowFilter ? props.report.rows.filter(props.rowFilter) : props.report.rows,
);

const visibleRows = computed<Row[]>(() => {
  let rows = baseRows.value;
  const q = search.value.trim().toLowerCase();
  if (q) {
    rows = rows.filter((row) =>
      props.report.columns.some((c) => {
        const v = row[c.key];
        if (v === null || v === undefined) return false;
        return String(v).toLowerCase().includes(q) || cell({ ...c, type: typeOf(c, row) }, v).toLowerCase().includes(q);
      }),
    );
  }
  const key = sortKey.value;
  if (key) {
    const col = props.report.columns.find((c) => c.key === key);
    const isNum = col ? numeric(col) : false;
    rows = [...rows].sort((a, b) => {
      const av = a[key];
      const bv = b[key];
      const aEmpty = av === null || av === undefined || av === "";
      const bEmpty = bv === null || bv === undefined || bv === "";
      if (aEmpty || bEmpty) return aEmpty === bEmpty ? 0 : aEmpty ? 1 : -1; // blanks always last
      const cmp = isNum ? Number(av) - Number(bv) : String(av).localeCompare(String(bv), undefined, { numeric: true });
      return cmp * sortDir.value;
    });
  }
  return rows;
});

const showSearch = computed(() => props.searchable && props.report.rows.length > 5);
const filtered = computed(() => visibleRows.value.length !== baseRows.value.length);

// --- totals ----------------------------------------------------------------------------------
const totalsRow = computed<Row | null>(() => {
  if (!props.totalKeys?.length || !visibleRows.value.length) return null;
  const counted = props.totalFilter ? visibleRows.value.filter(props.totalFilter) : visibleRows.value;
  const sums: Record<string, number> = {};
  for (const k of props.totalKeys) {
    // Sum in paise so 0.1 + 0.2 style float noise never reaches the screen.
    const paise = counted.reduce((acc, r) => acc + Math.round(Number(r[k] ?? 0) * 100), 0);
    sums[k] = paise / 100;
  }
  return { ...sums, ...(props.totalDerive ? props.totalDerive(sums) : {}) };
});

// Totals are a free-form map, not column-aligned; show them as labelled figures. A key such
// as "total_liquidity" is shown as "Total liquidity". Format: the report's explicit
// total_types entry, else the column with the same key, else a plain number for JSON numbers
// (counts) and money for decimal strings.
const totals = computed(() =>
  Object.entries(props.report.totals).map(([key, value]) => {
    const type =
      props.report.total_types?.[key] ??
      props.report.columns.find((c) => c.key === key)?.type ??
      (typeof value === "number" ? "int" : "money");
    return {
      label: key.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase()),
      value: cell({ key, label: key, type }, value),
    };
  }),
);

// Drill targets we can open today.
function drillTo(link: DrillLink): string | null {
  if (link.report_id === "general-ledger") return "/reports?tab=general-ledger";
  return null;
}
// The dates the server actually used — a blank From/To box means "the default period".
const period = computed(() => {
  const r = props.report;
  if (r.from_date && r.to_date) return `${formatDate(r.from_date)} to ${formatDate(r.to_date)}`;
  if (r.as_of) return `as on ${formatDate(r.as_of)}`;
  return null;
});
const drills = computed(() =>
  props.report.drill
    .map((link) => ({ label: link.label, to: drillTo(link) }))
    .filter((d): d is { label: string; to: string } => d.to !== null),
);

const clickable = (row: Row): boolean => Boolean(props.rowClickable?.(row));
function onRow(row: Row): void {
  if (clickable(row)) emit("rowClick", row);
}
</script>

<template>
  <div>
    <p
      v-if="report.status === 'not_tracked'"
      class="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800"
    >
      {{ report.notes[0] }}
    </p>

    <template v-else>
      <div v-if="totals.length" class="mb-3 grid grid-cols-[repeat(auto-fill,minmax(10rem,1fr))] gap-3">
        <div
          v-for="t in totals"
          :key="t.label"
          class="rounded-lg border border-gray-200 bg-white px-4 py-2 shadow-sm"
        >
          <div class="text-xs uppercase text-gray-500">{{ t.label }}</div>
          <div class="text-lg font-semibold tabular-nums text-gray-900">{{ t.value }}</div>
        </div>
      </div>

      <div class="mb-2 flex flex-wrap items-center gap-3 text-sm">
        <div v-if="showSearch" class="relative">
          <input
            v-model="search"
            type="search"
            placeholder="Search rows…"
            aria-label="Search rows"
            data-testid="report-search"
            class="form-input w-64 py-1 pl-7"
          />
          <svg class="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-gray-400" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">
            <path fill-rule="evenodd" d="M9 3.5a5.5 5.5 0 1 0 3.47 9.77l3.63 3.63a.75.75 0 1 0 1.06-1.06l-3.63-3.63A5.5 5.5 0 0 0 9 3.5ZM5 9a4 4 0 1 1 8 0 4 4 0 0 1-8 0Z" clip-rule="evenodd" />
          </svg>
        </div>
        <span class="text-xs text-gray-500" data-testid="report-row-count">
          <template v-if="filtered">{{ visibleRows.length }} of {{ baseRows.length }} rows</template>
          <template v-else>{{ baseRows.length }} {{ baseRows.length === 1 ? "row" : "rows" }}</template>
          <template v-if="period"> · <span data-testid="report-period">Showing: {{ period }}</span></template>
        </span>
        <div class="ml-auto flex items-center gap-4"><slot name="toolbar" /></div>
      </div>

      <div class="max-h-[70vh] overflow-auto rounded-lg border border-gray-200 bg-white shadow-sm">
        <table class="min-w-full text-sm">
          <thead class="sticky top-0 z-10 bg-gray-50 text-left text-xs uppercase text-gray-500 shadow-[inset_0_-1px_0_theme(colors.gray.200)]">
            <tr>
              <th
                v-for="col in report.columns"
                :key="col.key"
                class="whitespace-nowrap px-4 py-2 font-medium"
                :class="{ 'text-right': numeric(col) }"
                :aria-sort="sortable ? ariaSort(col) : undefined"
              >
                <span class="inline-flex items-center gap-1" :class="{ 'flex-row-reverse': numeric(col) }">
                  <button
                    v-if="sortable"
                    type="button"
                    class="inline-flex items-center gap-1 uppercase hover:text-gray-900"
                    :class="{ 'text-gray-900': sortKey === col.key }"
                    :title="`Sort by ${col.label}`"
                    @click="toggleSort(col)"
                  >
                    {{ col.label }}
                    <span class="w-2 text-[9px]" aria-hidden="true">{{
                      sortKey === col.key ? (sortDir === 1 ? "▲" : "▼") : ""
                    }}</span>
                  </button>
                  <template v-else>{{ col.label }}</template>
                  <InfoTip v-if="col.help" :text="col.help" :title="col.label" floating />
                </span>
              </th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="(row, i) in visibleRows"
              :key="i"
              class="border-t border-gray-100"
              :class="[
                rowClass?.(row),
                clickable(row) ? 'cursor-pointer hover:bg-primary/5 focus:bg-primary/5 focus:outline-none' : 'hover:bg-gray-50',
              ]"
              :tabindex="clickable(row) ? 0 : undefined"
              @click="onRow(row)"
              @keydown.enter="onRow(row)"
            >
              <td
                v-for="(col, ci) in report.columns"
                :key="col.key"
                class="px-4 py-1.5"
                :class="[
                  {
                    'text-right tabular-nums': numericType(typeOf(col, row)),
                    // dates, figures and short codes stay on one line; sentences may wrap
                    'whitespace-nowrap': col.type !== 'text' || String(row[col.key] ?? '').length <= 32,
                  },
                  cellClass?.(col.key, row),
                ]"
                :style="ci === 0 && indent ? { paddingLeft: `${16 + indent(row) * 16}px` } : undefined"
              >
                {{ cell({ ...col, type: typeOf(col, row) }, row[col.key]) }}
              </td>
            </tr>
            <tr v-if="!visibleRows.length">
              <td class="px-4 py-6 text-center text-gray-400" :colspan="report.columns.length || 1">
                {{ filtered ? "No rows match your search." : emptyText }}
              </td>
            </tr>
          </tbody>
          <tfoot v-if="totalsRow" class="sticky bottom-0 bg-gray-50 font-semibold shadow-[inset_0_1px_0_theme(colors.gray.300)]">
            <tr data-testid="report-totals-row">
              <td
                v-for="(col, ci) in report.columns"
                :key="col.key"
                class="px-4 py-2"
                :class="{ 'text-right tabular-nums': numeric(col) }"
              >
                <template v-if="ci === 0 && !(col.key in totalsRow)">
                  Total<span v-if="filtered" class="font-normal text-gray-500"> (shown rows)</span>
                </template>
                <template v-else-if="col.key in totalsRow">{{ cell(col, totalsRow[col.key]) }}</template>
              </td>
            </tr>
          </tfoot>
        </table>
      </div>

      <div v-if="drills.length" class="mt-3 flex flex-wrap gap-3 text-sm">
        <RouterLink v-for="d in drills" :key="d.label" :to="d.to" class="text-primary hover:underline">
          {{ d.label }} →
        </RouterLink>
      </div>

      <ul v-if="report.notes.length" class="mt-4 list-disc space-y-1 pl-5 text-xs text-gray-500">
        <li v-for="(n, i) in report.notes" :key="i">{{ n }}</li>
      </ul>
    </template>
  </div>
</template>
