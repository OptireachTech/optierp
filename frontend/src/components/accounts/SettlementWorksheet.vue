<script setup lang="ts">
// Settle a bank line against a party's invoices so that every part closes
// (docs/BANK_RECONCILIATION_SETTLEMENT_PLAN.md). Each invoice is taken apart into what the bank
// should show (net), the TDS the customer keeps back and the GST in it; the difference between
// the line and the invoices is explained as typed adjustments (TDS, GST-TDS, discount, interest,
// charges, write-off, rounding) that close the invoice instead of leaving it open.

import { computed, ref, watch } from "vue";
import { api } from "@/api/client";
import { formatCurrency, formatDate } from "@/utils/format";
import { useCompanyCurrency } from "@/composables/useCompanyCurrency";
import { useAccountsStore } from "@/stores/accounts";
import type { ErrorEnvelope } from "@/types/core";

interface InvoiceSplit {
  invoice_type: string;
  invoice_id: string;
  name: string;
  posting_date: string;
  due_date: string | null;
  grand_total: string;
  outstanding_amount: string;
  taxable_open: string;
  gst_open: string;
  tcs_open: string;
  tds_booked: string;
  expected_tds: string;
  expected_gst_tds: string;
  expected_gst_tcs: string;
  expected_ecom_tds: string;
  expected_net: string;
  tds_section: string | null;
  discount_until: string | null;
  discount_amount: string;
  days_late: number;
  interest_due: string;
  selected: boolean;
  allocate: string;
}
interface Adjustment {
  kind: string;
  amount: number | null;
  invoice_id: string | null;
  account_id: string;
  section_code: string | null;
  rate: string | number | null;
  base_amount: string | number | null;
  gst_mode: string | null;
  gst_rate: number | null;
  description: string;
  guessed?: boolean;
  // what the system proposed, to tell a row the user has changed from one it has not
  original?: Pick<Adjustment, "kind" | "amount" | "invoice_id" | "section_code" | "rate" | "base_amount" | "description" | "guessed">;
}
interface Proposal {
  line_amount: string;
  party_type: string;
  party_id: string | null;
  party_name: string | null;
  invoices: InvoiceSplit[];
  adjustments: (Omit<Adjustment, "amount" | "account_id"> & { amount: string; account_name: string | null })[];
  settles: string;
  on_account: string;
  unexplained: string;
  explained: boolean;
  notes: string[];
}

const props = defineProps<{
  txnId: string; isDeposit: boolean; lineAmount: number; partyId: string; doubts: string[];
  initialInvoiceIds?: string[] | null;
}>();
const emit = defineEmits<{ done: [message: string]; error: [err: ErrorEnvelope] }>();

const store = useAccountsStore();
const currency = useCompanyCurrency();
const money = (v: string | number | null | undefined): string => formatCurrency(v, currency.value);
const n = (v: string | number | null | undefined): number => Number(v ?? 0) || 0;
const r2 = (x: number): number => Math.round(x * 100) / 100;

const KINDS_IN = ["TDS", "GST TDS", "GST TCS", "Discount", "Bank Charges", "Retention", "Write Off", "Round Off", "Interest", "Other"];
const KINDS_OUT = ["Discount", "Interest", "Bank Charges", "TDS", "Write Off", "Round Off", "Retention", "Other"];
const kinds = computed(() => (props.isDeposit ? KINDS_IN : KINDS_OUT));
// Which way an adjustment usually goes: + the bank shows less than the invoices, - more.
const usuallyMore = new Set(["Interest"]);

const loading = ref(false);
const working = ref(false);
const proposal = ref<Proposal | null>(null);
const chosen = ref<Record<string, boolean>>({});
const alloc = ref<Record<string, number | null>>({});
const adjustments = ref<Adjustment[]>([]);

const invoices = computed(() => proposal.value?.invoices ?? []);
const adjTotal = computed(() => adjustments.value.reduce((s, a) => s + n(a.amount), 0));
// the party's side: the bank amount plus what was taken off (or less what was added)
const partySide = computed(() => r2(props.lineAmount + adjTotal.value));
const allocTotal = computed(() => invoices.value.filter((i) => chosen.value[i.invoice_id]).reduce((s, i) => s + n(alloc.value[i.invoice_id]), 0));
const onAccount = computed(() => r2(partySide.value - allocTotal.value));
const closes = computed(() => invoices.value.filter((i) => chosen.value[i.invoice_id] && Math.abs(n(alloc.value[i.invoice_id]) - n(i.outstanding_amount)) < 0.005));

async function load(invoiceIds: string[] | null = null): Promise<void> {
  if (!props.partyId) {
    proposal.value = null;
    return;
  }
  loading.value = true;
  try {
    const resp = await api.post<Proposal>(`/bank-transactions/${props.txnId}/settlement-proposal`, {
      party_id: props.partyId, invoice_ids: invoiceIds,
    });
    apply(resp.data);
  } catch (e) {
    emit("error", e as ErrorEnvelope);
  } finally {
    loading.value = false;
  }
}

function apply(p: Proposal): void {
  proposal.value = p;
  chosen.value = Object.fromEntries(p.invoices.map((i) => [i.invoice_id, i.selected]));
  alloc.value = Object.fromEntries(p.invoices.map((i) => [i.invoice_id, i.selected ? r2(n(i.allocate)) : null]));
  adjustments.value = p.adjustments.map((a) => {
    const row = {
      kind: a.kind, amount: r2(n(a.amount)), invoice_id: a.invoice_id, account_id: "", section_code: a.section_code,
      rate: a.rate, base_amount: a.base_amount, gst_mode: a.gst_mode, gst_rate: a.gst_rate ? n(a.gst_rate) : null,
      description: a.description, guessed: a.guessed,
    };
    return { ...row, original: { ...row } };
  });
}

// A row the user changes no longer says what the system worked out: its rate, base and
// description are saved with the deduction (the TDS receivable, the 26AS loop), so they are
// worked out again from what was typed. Put back as proposed, the proposal's own text returns.
const ON_TAXABLE = new Set(["TDS", "GST TDS", "GST TCS"]);
function sameAsProposed(a: Adjustment): boolean {
  const o = a.original;
  return !!o && a.kind === o.kind && r2(n(a.amount)) === r2(n(o.amount)) && a.invoice_id === o.invoice_id &&
    (a.section_code || "") === (o.section_code || "");
}
function refreshRow(a: Adjustment): void {
  if (sameAsProposed(a)) {
    const o = a.original!;
    Object.assign(a, { rate: o.rate, base_amount: o.base_amount, description: o.description, guessed: o.guessed });
    return;
  }
  a.guessed = false;
  const inv = invoices.value.find((i) => i.invoice_id === a.invoice_id);
  const parts: string[] = [a.kind];
  if (a.kind === "TDS" && a.section_code) parts.push(a.section_code);
  if (ON_TAXABLE.has(a.kind) && inv && n(inv.taxable_open) > 0) {
    a.base_amount = n(inv.taxable_open);
    a.rate = a.amount ? Math.round((Math.abs(n(a.amount)) / a.base_amount) * 1000000) / 10000 : null;
    if (a.rate !== null) parts.push(`${a.rate}% of taxable ${money(a.base_amount)}`);
  } else {
    a.rate = null;
    a.base_amount = null;
  }
  if (inv) parts.push(`on ${inv.name}`);
  const expected = !inv ? 0 : a.kind === "TDS" ? n(inv.expected_tds) : a.kind === "GST TDS" ? n(inv.expected_gst_tds)
    : a.kind === "GST TCS" ? n(inv.expected_gst_tcs) : 0;
  let text = `${parts.join(" ")} (entered)`;
  if (expected > 0 && Math.abs(expected - Math.abs(n(a.amount))) > 0.005) text += `; ${money(expected)} expected`;
  a.description = text;
}
watch(
  () => adjustments.value.map((a) => [a.kind, a.amount, a.invoice_id, a.section_code].join("|")).join(";"),
  () => adjustments.value.forEach(refreshRow),
);

function reexplain(): void {
  void load(invoices.value.filter((i) => chosen.value[i.invoice_id]).map((i) => i.invoice_id));
}

function toggle(inv: InvoiceSplit): void {
  const on = !chosen.value[inv.invoice_id];
  chosen.value = { ...chosen.value, [inv.invoice_id]: on };
  alloc.value = { ...alloc.value, [inv.invoice_id]: on ? r2(n(inv.outstanding_amount)) : null };
}

function addAdjustment(kind = props.isDeposit ? "Bank Charges" : "Discount"): void {
  const firstChosen = invoices.value.find((i) => chosen.value[i.invoice_id]);
  const gap = r2(allocTotal.value - partySide.value); // what is still not explained (+ short)
  adjustments.value.push({
    kind, amount: gap > 0 ? gap : null, invoice_id: firstChosen?.invoice_id ?? null, account_id: "",
    section_code: null, rate: null, base_amount: null, gst_mode: kind === "Discount" ? "None" : null,
    gst_rate: null, description: "",
  });
}

function onKind(a: Adjustment): void {
  if (usuallyMore.has(a.kind) && a.amount && a.amount > 0) a.amount = -a.amount;
  if (!usuallyMore.has(a.kind) && a.amount && a.amount < 0 && a.kind !== "Round Off" && a.kind !== "Other") a.amount = -a.amount;
  a.gst_mode = a.kind === "Discount" ? "None" : a.kind === "Interest" ? "None" : null;
}

function invName(id: string | null): string {
  return invoices.value.find((i) => i.invoice_id === id)?.name ?? "—";
}

async function record(): Promise<void> {
  const party = proposal.value?.party_name ?? "the party";
  const parts = adjustments.value.filter((a) => n(a.amount) !== 0);
  const summary = [
    `${props.isDeposit ? "Receipt from" : "Payment to"} ${party}: bank ${money(props.lineAmount)}`,
    ...parts.map((a) => `${n(a.amount) > 0 ? "+" : "−"} ${a.kind} ${money(Math.abs(n(a.amount)))}${a.invoice_id ? ` (${invName(a.invoice_id)})` : ""}` +
      (a.kind === "Discount" && a.gst_mode === "Credit Note" ? " — a GST credit note is issued" : "") +
      (a.kind === "Interest" && a.gst_mode === "Invoice" ? " — an interest invoice with GST is raised" : "")),
    `settles ${closes.value.length} invoice(s)` + (onAccount.value > 0.005 ? `, ${money(onAccount.value)} on account` : ""),
  ];
  if (!confirm([...summary, ...(props.doubts.length ? ["", ...props.doubts] : [])].join("\n"))) return;
  working.value = true;
  try {
    await api.post(`/bank-transactions/${props.txnId}/record-payment`, {
      party_type: props.isDeposit ? "Customer" : "Supplier",
      party_id: props.partyId,
      allocations: invoices.value
        .filter((i) => chosen.value[i.invoice_id] && n(alloc.value[i.invoice_id]) > 0)
        .map((i) => ({ invoice_type: i.invoice_type, invoice_id: i.invoice_id, amount: n(alloc.value[i.invoice_id]) })),
      adjustments: parts.map((a) => ({
        kind: a.kind, amount: n(a.amount), invoice_id: a.invoice_id || null, account_id: a.account_id || null,
        section_code: a.section_code || null, rate: a.rate === null || a.rate === "" ? null : n(a.rate),
        base_amount: a.base_amount === null || a.base_amount === "" ? null : n(a.base_amount),
        gst_mode: a.gst_mode || null, gst_rate: a.gst_rate || null, description: a.description || null,
      })),
      confirm_mismatch: true,
    });
    emit("done", `${props.isDeposit ? "Receipt" : "Payment"} recorded for ${party}: ${closes.value.length} invoice(s) settled` +
      (parts.length ? ` with ${parts.map((a) => a.kind).join(", ")}` : "") + ".");
  } catch (e) {
    emit("error", e as ErrorEnvelope);
  } finally {
    working.value = false;
  }
}

watch(() => props.partyId, (_now, before) => void load(before === undefined ? props.initialInvoiceIds ?? null : null), { immediate: true });
defineExpose({ load });
</script>

<template>
  <div class="space-y-3" data-testid="settlement-worksheet">
    <div v-if="loading" class="text-gray-500">Taking the invoices apart…</div>
    <template v-else-if="proposal">
      <p v-if="!invoices.length" class="text-gray-500">No open invoices: the whole amount goes on account (an advance).</p>
      <div v-else class="overflow-x-auto">
        <table class="w-full text-xs">
          <thead class="text-left text-gray-500">
            <tr>
              <th class="py-1"></th>
              <th>Invoice</th>
              <th class="text-right">Taxable</th>
              <th class="text-right">GST</th>
              <th class="text-right">Open</th>
              <th class="text-right" :title="isDeposit ? 'TDS, GST-TDS or TCS the customer keeps back' : 'TDS already deducted on the bill'">
                {{ isDeposit ? "Kept back" : "TDS on bill" }}
              </th>
              <th class="text-right">Bank should show</th>
              <th class="text-right">Settle</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="inv in invoices" :key="inv.invoice_id" class="border-t border-gray-100" :data-invoice="inv.name">
              <td class="py-1 pr-1"><input type="checkbox" :checked="chosen[inv.invoice_id]" @change="toggle(inv)" /></td>
              <td>
                <span class="font-medium">{{ inv.name }}</span>
                <span class="text-gray-400"> · {{ formatDate(inv.posting_date) }}</span>
                <span v-if="n(inv.discount_amount) > 0" class="ml-1 rounded bg-green-50 px-1 text-green-700"
                      :title="`Early-payment discount if paid by ${formatDate(inv.discount_until)}`">discount {{ money(inv.discount_amount) }}</span>
                <span v-if="inv.days_late > 0" class="ml-1 rounded bg-amber-50 px-1 text-amber-700">{{ inv.days_late }} days late</span>
                <span v-if="n(inv.interest_due) > 0" class="ml-1 text-amber-700">interest {{ money(inv.interest_due) }}</span>
              </td>
              <td class="text-right tabular-nums">{{ money(inv.taxable_open) }}</td>
              <td class="text-right tabular-nums">{{ money(inv.gst_open) }}</td>
              <td class="text-right tabular-nums">{{ money(inv.outstanding_amount) }}</td>
              <td class="text-right tabular-nums" :title="inv.tds_section ? `TDS ${inv.tds_section}` : ''">
                <template v-if="isDeposit">{{ money(n(inv.expected_tds) + n(inv.expected_gst_tds) + n(inv.expected_gst_tcs) + n(inv.expected_ecom_tds)) }}</template>
                <template v-else>{{ money(inv.tds_booked) }}</template>
              </td>
              <td class="text-right font-medium tabular-nums">{{ money(inv.expected_net) }}</td>
              <td class="text-right">
                <input v-model.number="alloc[inv.invoice_id]" type="number" step="any" min="0" :disabled="!chosen[inv.invoice_id]"
                       class="form-input w-28 py-0.5 text-right text-xs" />
              </td>
            </tr>
          </tbody>
        </table>
        <button class="mt-1 text-xs text-primary hover:underline" @click="reexplain">Explain again for the ticked invoices</button>
      </div>

      <div>
        <div class="mb-1 flex items-center justify-between">
          <span class="text-xs uppercase text-gray-500">Why the bank amount differs</span>
          <button class="text-xs text-primary hover:underline" @click="addAdjustment()">+ Add a difference</button>
        </div>
        <p v-if="!adjustments.length" class="text-xs text-gray-500">None: the bank shows exactly what the invoices need.</p>
        <div v-for="(a, i) in adjustments" :key="i" class="mb-1 grid grid-cols-12 items-center gap-1 text-xs" data-testid="settlement-adjustment">
          <select v-model="a.kind" class="form-input col-span-2 py-0.5 text-xs" @change="onKind(a)">
            <option v-for="k in kinds" :key="k" :value="k">{{ k }}</option>
          </select>
          <input v-model.number="a.amount" type="number" step="any" class="form-input col-span-2 py-0.5 text-right text-xs"
                 :title="'Positive: the bank shows less. Negative: the bank shows more.'" />
          <select v-model="a.invoice_id" class="form-input col-span-2 py-0.5 text-xs">
            <option :value="null">No invoice</option>
            <option v-for="inv in invoices.filter((x) => chosen[x.invoice_id])" :key="inv.invoice_id" :value="inv.invoice_id">{{ inv.name }}</option>
          </select>
          <template v-if="a.kind === 'Discount'">
            <select v-model="a.gst_mode" class="form-input col-span-2 py-0.5 text-xs" title="How the discount is booked">
              <option value="Credit Note">{{ isDeposit ? "GST credit note" : "Supplier credit note (GST)" }}</option>
              <option value="None">Financial, no GST change</option>
            </select>
          </template>
          <template v-else-if="a.kind === 'Interest'">
            <select v-model="a.gst_mode" class="form-input col-span-2 py-0.5 text-xs">
              <option value="Invoice">{{ isDeposit ? "Interest invoice with GST" : "Supplier's interest bill (GST)" }}</option>
              <option value="None">No GST</option>
            </select>
          </template>
          <template v-else-if="a.kind === 'Bank Charges'">
            <select v-model.number="a.gst_rate" class="form-input col-span-2 py-0.5 text-xs" title="GST inside the charge">
              <option :value="null">No GST inside</option>
              <option :value="18">Includes 18% GST</option>
            </select>
          </template>
          <template v-else-if="a.kind === 'TDS'">
            <input v-model="a.section_code" placeholder="Section (194J)" class="form-input col-span-2 py-0.5 text-xs" />
          </template>
          <template v-else-if="a.kind === 'Other'">
            <select v-model="a.account_id" class="form-input col-span-2 py-0.5 text-xs">
              <option value="">Account…</option>
              <option v-for="o in store.accountOptions" :key="o.value" :value="o.value">{{ o.label }}</option>
            </select>
          </template>
          <span v-else class="col-span-2"></span>
          <span class="col-span-3 truncate text-gray-500" :title="a.description">
            <span v-if="a.guessed" class="rounded bg-amber-50 px-1 text-amber-700">guessed</span> {{ a.description }}
          </span>
          <button class="col-span-1 text-gray-400 hover:text-red-600" @click="adjustments.splice(i, 1)">✕</button>
        </div>
      </div>

      <ul v-if="proposal.notes.length" class="list-disc pl-5 text-xs text-gray-600">
        <li v-for="(note, i) in proposal.notes" :key="i">{{ note }}</li>
      </ul>

      <div class="flex flex-wrap items-center justify-between gap-2 border-t border-gray-100 pt-2">
        <span class="text-xs" :class="onAccount < -0.005 ? 'text-red-600' : 'text-gray-700'" data-testid="settlement-summary">
          Bank {{ money(lineAmount) }}
          <template v-if="Math.abs(adjTotal) > 0.005"> {{ adjTotal > 0 ? "+" : "−" }} differences {{ money(Math.abs(adjTotal)) }}</template>
          = {{ money(partySide) }} for {{ proposal.party_name }} · settles {{ money(allocTotal) }}
          <template v-if="closes.length"> ({{ closes.length }} invoice{{ closes.length === 1 ? "" : "s" }} closed)</template>
          <template v-if="onAccount > 0.005"> · {{ money(onAccount) }} on account</template>
          <template v-if="onAccount < -0.005"> — the invoices take more than that: add the difference, or settle less</template>
        </span>
        <button class="btn-primary px-3 py-1 text-xs" :disabled="working || onAccount < -0.005" data-testid="settlement-record" @click="record">
          Record {{ isDeposit ? "receipt" : "payment" }} &amp; match
        </button>
      </div>
    </template>
  </div>
</template>
