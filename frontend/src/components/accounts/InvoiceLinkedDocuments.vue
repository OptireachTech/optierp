<script setup lang="ts">
// The invoice's Preview tab: the invoice as printed, then everything linked to it, end to end, on
// one page — the document flow (order → delivery challan → invoice → payment → tax deposit), the
// GST it charged and where that is reported, the TDS/TCS withheld on it or at settlement, its
// ledger postings, and a print preview of every linked document stacked below the invoice.
// Data: GET {endpoint}/{id}/linked-documents (backend services/document_links.py), which only
// returns documents the reader may open.
import { computed, onMounted, ref } from "vue";
import { RouterLink, useRouter } from "vue-router";
import { api, openPdf } from "@/api/client";
import InlinePrintPreview from "@/components/shared/InlinePrintPreview.vue";
import StatusBadge from "@/components/shared/StatusBadge.vue";
import { useCompanyCurrency } from "@/composables/useCompanyCurrency";
import { formatCurrency, formatDate } from "@/utils/format";
import type { ErrorEnvelope } from "@/types/core";
import type { InvoiceLinks, LinkedDocument, LinkStage, TrackItem, TrackState } from "@/types/documentLinks";

const props = defineProps<{
  kind: "sales" | "purchase";
  invoiceId: string;
  invoiceName: string;
  invoiceStatus?: string | null;
  invoiceDate?: string | null;
  invoiceAmount?: string | number | null;
  currency: string;
}>();

const companyCurrency = useCompanyCurrency();
const router = useRouter();
const endpoint = computed(() => (props.kind === "sales" ? "/sales-invoices" : "/purchase-invoices"));
const invoiceDoctype = computed(() => (props.kind === "sales" ? "Sales Invoice" : "Purchase Invoice"));

const links = ref<InvoiceLinks | null>(null);
const loading = ref(true);
const error = ref<ErrorEnvelope | null>(null);
const collapsed = ref<Set<string>>(new Set());
const showLedger = ref(false);
const downloading = ref<string | null>(null);

onMounted(async () => {
  try {
    links.value = (await api.get<InvoiceLinks>(`${endpoint.value}/${props.invoiceId}/linked-documents`)).data;
  } catch (e) {
    error.value = e as ErrorEnvelope;
  } finally {
    loading.value = false;
  }
});

const STAGES: { key: LinkStage; label: string; empty: string }[] = [
  { key: "order", label: "Order", empty: "No order" },
  { key: "delivery", label: "Delivery / Receipt", empty: "No challan" },
  { key: "invoice", label: "Invoice", empty: "" },
  { key: "payment", label: "Payment", empty: "Not paid yet" },
  { key: "tax", label: "Tax deposit", empty: "No deposit yet" },
];

const byStage = computed(() => {
  const out: Record<LinkStage, LinkedDocument[]> = { order: [], delivery: [], invoice: [], payment: [], tax: [] };
  for (const d of links.value?.documents ?? []) out[d.stage].push(d);
  return out;
});

const ROUTES: Record<string, string> = {
  Quotation: "/quotations",
  "Sales Order": "/sales-orders",
  "Delivery Note": "/delivery-notes",
  "Purchase Order": "/purchase-orders",
  "Purchase Receipt": "/purchase-receipts",
  "Material Request": "/material-requests",
  "Payment Entry": "/payment-entries",
  "Journal Entry": "/journal-entries",
  "Sales Invoice": "/sales-invoices",
  "Purchase Invoice": "/purchase-invoices",
};
const openRoute = (d: LinkedDocument): string | null => (ROUTES[d.doctype] ? `${ROUTES[d.doctype]}/${d.id}` : null);
const printPath = (doctype: string, id: string): string => `/print/${doctype}/${id}`;
const anchor = (d: LinkedDocument): string => `linked-${d.id}`;

// "Delivery Note" reads as a challan in India; keep the doctype visible but lead with the common name
const LABELS: Record<string, string> = {
  "Delivery Note": "Delivery Challan",
  "Purchase Receipt": "Goods Receipt",
  "Payment Entry": "Payment",
  "Journal Entry": "Journal",
};
const label = (d: LinkedDocument): string => LABELS[d.doctype] ?? d.doctype;

const STAGE_TONE: Record<LinkStage, string> = {
  order: "bg-sky-50 text-sky-700 ring-sky-200",
  delivery: "bg-amber-50 text-amber-700 ring-amber-200",
  invoice: "bg-indigo-50 text-indigo-700 ring-indigo-200",
  payment: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  tax: "bg-rose-50 text-rose-700 ring-rose-200",
};

function scrollTo(id: string): void {
  collapsed.value.delete(id.replace(/^linked-/, ""));
  const el = document.getElementById(id);
  if (!el) return;
  el.scrollIntoView({ behavior: "smooth", block: "start" });
  // Previews above the target load as the page scrolls past them and grow, pushing it down:
  // settle on it again once they have.
  for (const ms of [700, 1500]) {
    window.setTimeout(() => {
      if (Math.abs(el.getBoundingClientRect().top) > 24) el.scrollIntoView({ block: "start" });
    }, ms);
  }
}
function toggle(id: string): void {
  const next = new Set(collapsed.value);
  if (next.has(id)) next.delete(id);
  else next.add(id);
  collapsed.value = next;
}
function setAll(collapse: boolean): void {
  collapsed.value = collapse ? new Set((links.value?.documents ?? []).map((d) => d.id)) : new Set();
}

async function download(doctype: string, id: string): Promise<void> {
  downloading.value = id;
  try {
    await openPdf(`${printPath(doctype, id)}?format=pdf`);
  } catch (e) {
    error.value = e as ErrorEnvelope;
  } finally {
    downloading.value = null;
  }
}

// --- status tracker -------------------------------------------------------------------
const TRACK_STYLE: Record<TrackState, { badge: string; card: string; dot: string; text: string }> = {
  done: { badge: "bg-emerald-100 text-emerald-800", card: "border-emerald-200", dot: "bg-emerald-500", text: "Done" },
  partial: { badge: "bg-amber-100 text-amber-800", card: "border-amber-200", dot: "bg-amber-500", text: "Partly" },
  pending: { badge: "bg-sky-100 text-sky-800", card: "border-sky-200", dot: "bg-sky-500", text: "Pending" },
  overdue: { badge: "bg-red-100 text-red-800", card: "border-red-300", dot: "bg-red-500", text: "Overdue" },
  na: { badge: "bg-gray-100 text-gray-500", card: "border-gray-200", dot: "bg-gray-300", text: "Not applicable" },
};
const tracker = computed<TrackItem[]>(() => links.value?.tracker ?? []);
const trackSummary = computed(() => {
  const live = tracker.value.filter((t) => t.state !== "na");
  return {
    total: live.length,
    done: live.filter((t) => t.state === "done").length,
    overdue: live.filter((t) => t.state === "overdue").length,
    open: live.filter((t) => t.state === "pending" || t.state === "partial").length,
  };
});
const expanded = ref<Set<string>>(new Set());
function toggleTrack(key: string): void {
  const next = new Set(expanded.value);
  if (next.has(key)) next.delete(key);
  else next.add(key);
  expanded.value = next;
}
// a tracker link jumps to the document's preview on this page when it is there, else opens it
function goToRef(r: { doctype: string; id: string }): void {
  const onPage = links.value?.documents.some((d) => d.id === r.id);
  if (onPage) {
    scrollTo(`linked-${r.id}`);
  } else if (ROUTES[r.doctype]) {
    void router.push(`${ROUTES[r.doctype]}/${r.id}`);
  }
}

const money = (v: string | number | null | undefined, cur?: string | null): string =>
  formatCurrency(v ?? 0, cur || props.currency);
const base = (v: string | number | null | undefined): string => formatCurrency(v ?? 0, companyCurrency.value);

const gstRows = computed(() => {
  const g = links.value?.gst;
  if (!g) return [];
  return (
    [
      ["CGST", g.cgst],
      ["SGST / UTGST", g.sgst],
      ["IGST", g.igst],
      ["Cess", g.cess],
    ] as [string, string][]
  ).filter(([, v]) => Number(v) !== 0);
});
const taxRows = computed(() => (links.value?.withholding ?? []).filter((w) => ["TDS", "TCS", "GST TDS", "GST TCS"].includes(w.kind)));
const otherAdjustments = computed(() => (links.value?.withholding ?? []).filter((w) => !taxRows.value.includes(w)));
const ledgerTotals = computed(() =>
  (links.value?.ledger ?? []).reduce(
    (t, l) => ({ dr: t.dr + Number(l.debit), cr: t.cr + Number(l.credit) }),
    { dr: 0, cr: 0 },
  ),
);
</script>

<template>
  <div class="space-y-6" data-testid="invoice-linked-documents">
    <!-- 0. Status tracker: where this invoice stands, question by question -->
    <section v-if="tracker.length" class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm" data-testid="invoice-tracker">
      <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 class="text-sm font-semibold text-gray-900">Where this invoice stands</h2>
        <div class="flex items-center gap-3 text-xs">
          <span class="text-gray-600"><strong class="text-gray-900">{{ trackSummary.done }}</strong> of {{ trackSummary.total }} complete</span>
          <span v-if="trackSummary.overdue" class="rounded-full bg-red-100 px-2 py-0.5 font-medium text-red-800">{{ trackSummary.overdue }} overdue</span>
          <span v-if="trackSummary.open" class="rounded-full bg-amber-100 px-2 py-0.5 font-medium text-amber-800">{{ trackSummary.open }} open</span>
        </div>
      </div>
      <div class="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
        <article
          v-for="t in tracker"
          :key="t.key"
          class="flex flex-col rounded-md border bg-white p-3"
          :class="[TRACK_STYLE[t.state].card, t.state === 'na' ? 'opacity-70' : '']"
          :data-testid="`track-${t.key}`"
          :data-state="t.state"
        >
          <div class="flex items-center gap-2">
            <span class="h-2 w-2 shrink-0 rounded-full" :class="TRACK_STYLE[t.state].dot"></span>
            <h3 class="text-xs font-semibold uppercase tracking-wide text-gray-500">{{ t.label }}</h3>
            <span class="ml-auto rounded-full px-2 py-0.5 text-[11px] font-medium" :class="TRACK_STYLE[t.state].badge">
              {{ TRACK_STYLE[t.state].text }}
            </span>
          </div>
          <p class="mt-1.5 text-sm font-medium text-gray-900">{{ t.headline }}</p>
          <ul v-if="t.lines.length" class="mt-1.5 space-y-0.5 text-xs text-gray-600">
            <li v-for="(ln, i) in (expanded.has(t.key) ? t.lines : t.lines.slice(0, 3))" :key="i" class="leading-snug">{{ ln }}</li>
          </ul>
          <button
            v-if="t.lines.length > 3"
            type="button"
            class="mt-1 self-start text-xs text-primary hover:underline"
            @click="toggleTrack(t.key)"
          >{{ expanded.has(t.key) ? "Show less" : `Show all ${t.lines.length}` }}</button>
          <div v-if="t.refs.length" class="mt-auto flex flex-wrap gap-1.5 pt-2">
            <button
              v-for="r in t.refs"
              :key="r.id"
              type="button"
              class="rounded bg-gray-100 px-1.5 py-0.5 font-mono text-[11px] text-gray-700 hover:bg-gray-200"
              :title="`${r.doctype} ${r.name}`"
              @click="goToRef(r)"
            >{{ r.name }}</button>
          </div>
        </article>
      </div>
    </section>

    <!-- 1. Document flow -->
    <section class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
      <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 class="text-sm font-semibold text-gray-900">Document flow</h2>
        <span v-if="links" class="text-xs text-gray-500">
          {{ links.documents.length }} linked document{{ links.documents.length === 1 ? "" : "s" }} · click one to jump to its preview
        </span>
      </div>
      <p v-if="loading" class="text-sm text-gray-400">Finding linked documents…</p>
      <p v-else-if="error && !links" class="text-sm text-red-600">{{ error.detail || "Linked documents could not be loaded." }}</p>
      <ol v-else class="grid grid-cols-1 gap-3 md:grid-cols-5">
        <li v-for="(s, i) in STAGES" :key="s.key" class="relative">
          <div class="mb-1.5 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-gray-400">
            <span class="flex h-4 w-4 items-center justify-center rounded-full bg-gray-100 text-[10px] text-gray-500">{{ i + 1 }}</span>
            {{ s.label }}
            <span v-if="i < STAGES.length - 1" class="ml-auto hidden text-gray-300 md:inline">→</span>
          </div>
          <div class="space-y-1.5">
            <!-- the invoice itself sits in its own stage -->
            <button
              v-if="s.key === 'invoice'"
              type="button"
              class="w-full rounded-md px-2.5 py-1.5 text-left text-xs ring-2 ring-inset ring-indigo-400 bg-indigo-50"
              @click="scrollTo('linked-self')"
            >
              <div class="font-semibold text-indigo-800">{{ invoiceName }}</div>
              <div class="text-indigo-700/80">
                {{ invoiceDoctype }} · this document<template v-if="invoiceAmount"> · {{ money(invoiceAmount) }}</template>
              </div>
            </button>
            <button
              v-for="d in byStage[s.key]"
              :key="d.id"
              type="button"
              class="w-full rounded-md px-2.5 py-1.5 text-left text-xs ring-1 ring-inset hover:brightness-95"
              :class="STAGE_TONE[d.stage]"
              :title="d.relation"
              @click="scrollTo(anchor(d))"
            >
              <div class="font-semibold">{{ d.name }}</div>
              <div class="opacity-80">
                {{ label(d) }}<template v-if="d.posting_date"> · {{ formatDate(d.posting_date) }}</template>
                <template v-if="d.amount"> · {{ money(d.amount, d.currency) }}</template>
              </div>
            </button>
            <div
              v-if="s.key !== 'invoice' && !byStage[s.key].length"
              class="rounded-md border border-dashed border-gray-200 px-2.5 py-1.5 text-xs text-gray-400"
            >
              {{ s.empty }}
            </div>
          </div>
        </li>
      </ol>
    </section>

    <!-- 2. The invoice as printed -->
    <section id="linked-self" class="scroll-mt-4 overflow-hidden rounded-lg border border-indigo-200 bg-white shadow-sm">
      <header class="flex flex-wrap items-center justify-between gap-2 border-b border-indigo-100 bg-indigo-50/60 px-4 py-2.5">
        <div class="text-sm">
          <span class="font-semibold text-gray-900">{{ invoiceName }}</span>
          <span class="text-gray-500"> · {{ invoiceDoctype }} (this document)</span>
        </div>
        <div class="flex items-center gap-2">
          <StatusBadge v-if="invoiceStatus" :status="invoiceStatus" />
          <button type="button" class="btn-secondary py-1 text-xs" :disabled="downloading === invoiceId" @click="download(invoiceDoctype, invoiceId)">
            {{ downloading === invoiceId ? "Preparing…" : "PDF" }}
          </button>
        </div>
      </header>
      <InlinePrintPreview :path="printPath(invoiceDoctype, invoiceId)" :lazy="false" :title="invoiceName" />
    </section>

    <!-- 3. GST & TDS position -->
    <section v-if="links && (links.gst || links.withholding.length || links.deposits.length || links.ledger.length)" class="grid grid-cols-1 gap-4 lg:grid-cols-2">
      <div v-if="links.gst" class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm" data-testid="gst-position">
        <h3 class="text-sm font-semibold text-gray-900">GST</h3>
        <p class="mt-0.5 text-xs text-gray-500">
          {{ links.gst.reported_in }} · return period {{ links.gst.return_period }}
        </p>
        <dl class="mt-3 space-y-1 text-sm">
          <div class="flex justify-between"><dt class="text-gray-500">Taxable value</dt><dd class="tabular-nums">{{ base(links.gst.taxable_value) }}</dd></div>
          <div v-for="[k, v] in gstRows" :key="k" class="flex justify-between"><dt class="text-gray-500">{{ k }}</dt><dd class="tabular-nums">{{ base(v) }}</dd></div>
          <div class="flex justify-between border-t border-gray-100 pt-1 font-medium"><dt>Total GST</dt><dd class="tabular-nums">{{ base(links.gst.total_tax) }}</dd></div>
        </dl>
        <dl class="mt-3 grid grid-cols-2 gap-x-4 gap-y-1 text-xs">
          <dt class="text-gray-400">Supply</dt><dd class="text-gray-700">{{ links.gst.supply_type }}<template v-if="links.gst.reverse_charge"> · reverse charge</template></dd>
          <dt class="text-gray-400">Place of supply</dt><dd class="text-gray-700">{{ links.gst.place_of_supply || "—" }}</dd>
          <dt class="text-gray-400">{{ kind === "sales" ? "Customer" : "Supplier" }} GSTIN</dt><dd class="font-mono text-gray-700">{{ links.gst.party_gstin || "Unregistered" }}</dd>
        </dl>
      </div>

      <div class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm" data-testid="withholding-position">
        <h3 class="text-sm font-semibold text-gray-900">TDS / TCS &amp; settlement</h3>
        <p v-if="!links.withholding.length && !links.deposits.length" class="mt-2 text-sm text-gray-400">
          No TDS or TCS on this invoice, and nothing was deducted when it was settled.
        </p>
        <table v-if="taxRows.length" class="mt-3 w-full text-xs">
          <thead class="text-left text-[11px] uppercase text-gray-400">
            <tr><th class="pb-1">Kind</th><th class="pb-1">Where</th><th class="pb-1">Section</th><th class="pb-1 text-right">Amount</th></tr>
          </thead>
          <tbody>
            <tr v-for="(w, i) in taxRows" :key="i" class="border-t border-gray-100 align-top">
              <td class="py-1.5 font-medium text-gray-800">{{ w.kind }}</td>
              <td class="py-1.5 text-gray-600">
                {{ w.source }}
                <div v-if="w.status" :class="w.status.startsWith('Open') ? 'text-amber-600' : 'text-emerald-600'">{{ w.status }}</div>
              </td>
              <td class="py-1.5 text-gray-600">
                {{ w.section || "—" }}<template v-if="w.rate"> @ {{ Number(w.rate) }}%</template>
                <div v-if="w.base_amount" class="text-gray-400">on {{ base(w.base_amount) }}</div>
              </td>
              <td class="py-1.5 text-right tabular-nums">{{ base(w.amount) }}</td>
            </tr>
          </tbody>
        </table>
        <div v-if="otherAdjustments.length" class="mt-3">
          <div class="text-[11px] font-semibold uppercase tracking-wide text-gray-400">Other settlement adjustments</div>
          <div v-for="(w, i) in otherAdjustments" :key="i" class="flex justify-between border-t border-gray-100 py-1 text-xs">
            <span class="text-gray-700">{{ w.kind }} <span class="text-gray-400">· {{ w.source }}</span></span>
            <span class="tabular-nums">{{ base(w.amount) }}</span>
          </div>
        </div>
        <div v-if="links.deposits.length" class="mt-3">
          <div class="text-[11px] font-semibold uppercase tracking-wide text-gray-400">Deposited to government</div>
          <div v-for="(d, i) in links.deposits" :key="i" class="border-t border-gray-100 py-1.5 text-xs">
            <div class="flex justify-between">
              <span class="font-medium text-gray-800">{{ d.kind }}<template v-if="d.section_code"> {{ d.section_code }}</template><template v-if="d.challan_no"> · challan {{ d.challan_no }}</template></span>
              <span class="tabular-nums">{{ base(d.amount) }}</span>
            </div>
            <div class="text-gray-500">
              Paid {{ formatDate(d.payment_date) }} for {{ formatDate(d.period_from) }} – {{ formatDate(d.period_to) }}
              <span class="text-gray-400">(covers the whole period, not only this invoice)</span>
            </div>
          </div>
        </div>
      </div>

      <div v-if="links.ledger.length" class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm lg:col-span-2">
        <button type="button" class="flex w-full items-center justify-between text-left" @click="showLedger = !showLedger">
          <h3 class="text-sm font-semibold text-gray-900">Ledger postings of this invoice</h3>
          <span class="text-xs text-gray-500">{{ showLedger ? "Hide" : `Show ${links.ledger.length} lines` }}</span>
        </button>
        <table v-if="showLedger" class="mt-3 w-full text-xs">
          <thead class="text-left text-[11px] uppercase text-gray-400">
            <tr><th class="pb-1">Account</th><th class="pb-1">Party</th><th class="pb-1 text-right">Debit</th><th class="pb-1 text-right">Credit</th></tr>
          </thead>
          <tbody>
            <tr v-for="(l, i) in links.ledger" :key="i" class="border-t border-gray-100">
              <td class="py-1 text-gray-800">{{ l.account }}</td>
              <td class="py-1 text-gray-500">{{ l.party || "" }}</td>
              <td class="py-1 text-right tabular-nums">{{ Number(l.debit) ? base(l.debit) : "" }}</td>
              <td class="py-1 text-right tabular-nums">{{ Number(l.credit) ? base(l.credit) : "" }}</td>
            </tr>
            <tr class="border-t border-gray-200 font-medium">
              <td class="py-1" colspan="2">Total</td>
              <td class="py-1 text-right tabular-nums">{{ base(ledgerTotals.dr) }}</td>
              <td class="py-1 text-right tabular-nums">{{ base(ledgerTotals.cr) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 4. Every linked document, in preview -->
    <section v-if="links && links.documents.length" class="space-y-4">
      <div class="flex items-center justify-between">
        <h2 class="text-sm font-semibold text-gray-900">Linked documents</h2>
        <div class="flex gap-2 text-xs">
          <button type="button" class="text-primary hover:underline" @click="setAll(false)">Expand all</button>
          <span class="text-gray-300">|</span>
          <button type="button" class="text-primary hover:underline" @click="setAll(true)">Collapse all</button>
        </div>
      </div>
      <article
        v-for="d in links.documents"
        :id="anchor(d)"
        :key="d.id"
        class="scroll-mt-4 overflow-hidden rounded-lg border border-gray-200 bg-white shadow-sm"
        :data-testid="`linked-${d.doctype}`"
      >
        <header class="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-gray-100 px-4 py-2.5">
          <button type="button" class="text-gray-400 hover:text-gray-700" :title="collapsed.has(d.id) ? 'Show preview' : 'Hide preview'" @click="toggle(d.id)">
            {{ collapsed.has(d.id) ? "▸" : "▾" }}
          </button>
          <span class="rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase ring-1 ring-inset" :class="STAGE_TONE[d.stage]">{{ label(d) }}</span>
          <span class="text-sm font-semibold text-gray-900">{{ d.name }}</span>
          <span class="text-xs text-gray-500">{{ d.relation }}</span>
          <span class="ml-auto flex items-center gap-2">
            <span v-if="d.posting_date" class="text-xs text-gray-500">{{ formatDate(d.posting_date) }}</span>
            <span v-if="d.amount" class="text-sm tabular-nums text-gray-800">{{ money(d.amount, d.currency) }}</span>
            <StatusBadge v-if="d.status" :status="d.status" />
            <RouterLink v-if="openRoute(d)" :to="openRoute(d)!" class="btn-secondary py-1 text-xs">Open</RouterLink>
            <button
              v-if="d.printable"
              type="button"
              class="btn-secondary py-1 text-xs"
              :disabled="downloading === d.id"
              @click="download(d.doctype, d.id)"
            >{{ downloading === d.id ? "Preparing…" : "PDF" }}</button>
          </span>
          <p v-if="d.detail" class="w-full pl-7 text-xs text-gray-500">{{ d.detail }}</p>
        </header>
        <template v-if="!collapsed.has(d.id)">
          <InlinePrintPreview v-if="d.printable" :path="printPath(d.doctype, d.id)" :title="d.name" />
          <p v-else class="px-4 py-3 text-xs text-gray-500">
            No print preview for this document type, or you may open it but not print it.
          </p>
        </template>
      </article>
    </section>
    <p v-else-if="links && !links.documents.length" class="rounded-lg border border-dashed border-gray-300 bg-white p-6 text-center text-sm text-gray-500">
      Nothing is linked to this invoice yet — no order, delivery challan, payment or journal refers to it.
    </p>
  </div>
</template>
