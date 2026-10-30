<script setup lang="ts">
// Renders any analytics report from the standard envelope: columns drive the formatting,
// so a new report needs no screen code of its own.
import { computed } from "vue";
import { RouterLink } from "vue-router";
import InfoTip from "@/components/shared/InfoTip.vue";
import { formatCurrency, formatDate, formatNumber, formatQty } from "@/utils/format";
import type { DrillLink, ReportColumn, ReportResult } from "@/types/analytics";

const props = defineProps<{ report: ReportResult }>();

function cell(col: ReportColumn, value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  switch (col.type) {
    case "money":
      return formatCurrency(value as string | number);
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
function typeOf(col: ReportColumn, row: Record<string, unknown>): ReportColumn["type"] {
  const own = col.type_key ? row[col.type_key] : undefined;
  return typeof own === "string" ? (own as ReportColumn["type"]) : col.type;
}

const numericType = (t: ReportColumn["type"]): boolean =>
  t === "money" || t === "percent" || t === "qty" || t === "int";
const numeric = (col: ReportColumn): boolean => numericType(col.type);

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

// Drill targets we can open today. The General Ledger screen has no account filter in its URL
// yet, so this lands on the report and the user picks the account.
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
      <p v-if="period" class="mb-2 text-sm text-gray-500" data-testid="report-period">Showing: {{ period }}</p>
      <div v-if="totals.length" class="mb-3 flex flex-wrap gap-3">
        <div
          v-for="t in totals"
          :key="t.label"
          class="rounded-lg border border-gray-200 bg-white px-4 py-2 shadow-sm"
        >
          <div class="text-xs uppercase text-gray-500">{{ t.label }}</div>
          <div class="text-lg font-semibold text-gray-900">{{ t.value }}</div>
        </div>
      </div>

      <div class="overflow-x-auto rounded-lg border border-gray-200 bg-white shadow-sm">
        <table class="min-w-full text-sm">
          <thead class="bg-gray-50 text-left text-xs uppercase text-gray-500">
            <tr>
              <th
                v-for="col in report.columns"
                :key="col.key"
                class="px-4 py-2"
                :class="{ 'text-right': numeric(col) }"
              >
                {{ col.label }}
                <InfoTip v-if="col.help" :text="col.help" :title="col.label" floating />
              </th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(row, i) in report.rows" :key="i" class="border-t border-gray-100">
              <td
                v-for="col in report.columns"
                :key="col.key"
                class="px-4 py-1.5"
                :class="{ 'text-right tabular-nums': numericType(typeOf(col, row)) }"
              >
                {{ cell({ ...col, type: typeOf(col, row) }, row[col.key]) }}
              </td>
            </tr>
            <tr v-if="!report.rows.length">
              <td class="px-4 py-6 text-center text-gray-400" :colspan="report.columns.length || 1">
                Nothing to show for these filters.
              </td>
            </tr>
          </tbody>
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
