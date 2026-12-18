<script setup lang="ts">
// Pre-filing checks for the selected GST period: what the portal would reject (errors) and
// what to review (warnings), each with the documents to open and fix.
import { computed, ref } from "vue";
import type { GstCheckDoc, GstCheckReport } from "@/types/compliance";

const props = defineProps<{ report: GstCheckReport | null; loading?: boolean }>();

const SHOW = 8; // documents shown per check before "show all"
const expanded = ref<Record<string, boolean>>({});
const showAll = ref<Record<string, boolean>>({});
const showPassed = ref(false);

const status = computed(() => {
  const r = props.report;
  if (!r) return null;
  if (r.error_count)
    return {
      tone: "border-red-200 bg-red-50",
      icon: "✕",
      iconTone: "bg-red-600",
      title: `${r.error_count} ${r.error_count === 1 ? "problem" : "problems"} to fix before filing`,
      text: "The GST portal would reject the file, or the return would report the wrong tax.",
    };
  if (r.warning_count)
    return {
      tone: "border-amber-200 bg-amber-50",
      icon: "!",
      iconTone: "bg-amber-500",
      title: "Nothing blocks filing",
      text: `${r.warning_count} ${r.warning_count === 1 ? "point" : "points"} to review first.`,
    };
  return {
    tone: "border-green-200 bg-green-50",
    icon: "✓",
    iconTone: "bg-green-600",
    title: "Ready to file",
    text: `All ${r.passed.length} checks passed for this period.`,
  };
});

const ROUTES: Record<string, (id: string) => string> = {
  "Sales Invoice": (id) => `/sales-invoices/${id}`,
  "Purchase Invoice": (id) => `/purchase-invoices/${id}`,
  Customer: (id) => `/m/customer/${id}`,
  Supplier: (id) => `/m/supplier/${id}`,
  Item: (id) => `/items/${id}`,
  Company: (id) => `/companies/${id}`,
};

function linkOf(d: GstCheckDoc): string | null {
  const to = ROUTES[d.doc_type];
  return d.id && to ? to(d.id) : null;
}

function toggle(code: string): void {
  expanded.value[code] = !expanded.value[code];
}
</script>

<template>
  <section v-if="report && status" class="rounded-lg border p-4 text-sm" :class="status.tone" data-testid="gst-checks">
    <div class="flex items-start gap-3">
      <span
        class="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-bold text-white"
        :class="status.iconTone"
        aria-hidden="true"
      >{{ status.icon }}</span>
      <div class="flex-1">
        <h2 class="font-semibold text-gray-900">Pre-filing check — {{ status.title }}</h2>
        <p class="text-gray-600">{{ status.text }}</p>
      </div>
      <span v-if="loading" class="text-xs text-gray-400">Checking…</span>
    </div>

    <ul v-if="report.checks.length" class="mt-3 divide-y divide-gray-200 rounded-md border border-gray-200 bg-white">
      <li v-for="c in report.checks" :key="c.code">
        <button
          type="button"
          class="flex w-full items-center gap-3 px-3 py-2 text-left hover:bg-gray-50"
          :aria-expanded="!!expanded[c.code]"
          @click="toggle(c.code)"
        >
          <span
            class="rounded px-1.5 py-0.5 text-xs font-medium"
            :class="c.severity === 'error' ? 'bg-red-100 text-red-700' : 'bg-amber-100 text-amber-800'"
          >{{ c.severity === "error" ? "Fix" : "Review" }}</span>
          <span class="flex-1 font-medium text-gray-900">{{ c.title }}</span>
          <span class="text-xs text-gray-500">{{ c.count }} {{ c.count === 1 ? "document" : "documents" }}</span>
          <span class="text-gray-400" aria-hidden="true">{{ expanded[c.code] ? "▾" : "▸" }}</span>
        </button>
        <div v-if="expanded[c.code]" class="space-y-2 px-3 pb-3 pl-14">
          <p class="text-gray-600"><span class="font-medium text-gray-700">Why it matters:</span> {{ c.why }}</p>
          <p class="text-gray-600"><span class="font-medium text-gray-700">How to fix:</span> {{ c.fix }}</p>
          <ul class="space-y-0.5">
            <li
              v-for="(d, i) in showAll[c.code] ? c.documents : c.documents.slice(0, SHOW)"
              :key="`${c.code}-${i}`"
              class="flex gap-2"
            >
              <span class="w-32 shrink-0 text-xs text-gray-400">{{ d.doc_type }}</span>
              <RouterLink v-if="linkOf(d)" :to="linkOf(d)!" class="text-blue-700 hover:underline">{{ d.name }}</RouterLink>
              <span v-else>{{ d.name }}</span>
              <span v-if="d.detail" class="text-gray-500">— {{ d.detail }}</span>
            </li>
          </ul>
          <button
            v-if="c.documents.length > SHOW && !showAll[c.code]"
            type="button"
            class="text-xs text-blue-700 hover:underline"
            @click="showAll[c.code] = true"
          >
            Show all {{ c.documents.length }}
          </button>
          <p v-if="c.count > c.documents.length" class="text-xs text-gray-500">
            Showing the first {{ c.documents.length }} of {{ c.count }}.
          </p>
        </div>
      </li>
    </ul>

    <div v-if="report.passed.length && report.checks.length" class="mt-2">
      <button type="button" class="text-xs text-gray-600 hover:underline" @click="showPassed = !showPassed">
        {{ showPassed ? "Hide" : "Show" }} the {{ report.passed.length }} checks that passed
      </button>
      <ul v-if="showPassed" class="mt-1 grid gap-x-6 gap-y-0.5 text-xs text-gray-600 sm:grid-cols-2">
        <li v-for="p in report.passed" :key="p">✓ {{ p }}</li>
      </ul>
    </div>
  </section>
</template>
