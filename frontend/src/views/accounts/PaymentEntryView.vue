<script setup lang="ts">
// Payment Entry list + creation: Receive / Pay with invoice allocation (on-account advances
// via an independent amount field), Internal Transfer between own bank/cash accounts, the
// cheque or UTR number the bank statement will show, mode of payment, and deductions
// (TDS or charges withheld).

import { computed, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import DataTable, { type Column } from "@/components/shared/DataTable.vue";
import PaginationFooter from "@/components/shared/PaginationFooter.vue";
import StatusBadge from "@/components/shared/StatusBadge.vue";
import { useList } from "@/composables/useList";
import { useCompanyCurrency } from "@/composables/useCompanyCurrency";
import { useAccountsStore } from "@/stores/accounts";
import { api } from "@/api/client";
import { formatCurrency, formatDate } from "@/utils/format";
import type { ErrorEnvelope, ListResponse } from "@/types/core";
import type { InvoiceListItem, PaymentEntryListItem } from "@/types/accounts";
import { useAccessStore } from "@/stores/access";

const access = useAccessStore();

const store = useAccountsStore();
const route = useRoute();
const router = useRouter();
const openDetail = (row: PaymentEntryListItem): void => void router.push(`/payment-entries/${row.id}`);
const companyCurrency = useCompanyCurrency();
const { error: listError, items, total, page, pageSize, loading, filters, fetchList, goToPage } =
  useList<PaymentEntryListItem>("/payment-entries");
const showCancelled = ref(false);
async function onShowCancelled(): Promise<void> {
  filters.value = showCancelled.value ? { include_cancelled: true } : {};
  page.value = 1;
  await fetchList();
}

const showForm = ref(false);
const paymentType = ref<"Receive" | "Pay" | "Internal Transfer">("Receive");
const transferToId = ref(""); // Internal Transfer: the receiving account
const referenceNo = ref("");
const referenceDate = ref("");
const modeOfPaymentId = ref("");
const remarks = ref("");
interface ModeOfPayment { id: string; mode_name?: string; name?: string }
const modes = ref<ModeOfPayment[]>([]);
interface DeductionRow { kind: string; account_id: string; amount: number | null; description: string; section_code?: string }
// What a deduction is, so its loop is followed (TDS → 26AS, GST-TDS → cash ledger) in Settlement control.
const DEDUCTION_KINDS = ["TDS", "GST TDS", "GST TCS", "Discount", "Bank Charges", "Retention", "Write Off", "Round Off", "Other"];
const deductions = ref<DeductionRow[]>([]);
const totalDeductions = computed(() => deductions.value.reduce((s, d) => s + (Number(d.amount) || 0), 0));
const partyId = ref("");
const bankAccountId = ref("");
const postingDate = ref(new Date().toISOString().slice(0, 10));
const paidAmount = ref<number | null>(null); // null = follow allocations
const openInvoices = ref<InvoiceListItem[]>([]);
const allocations = ref<Record<string, number>>({});
// GST on advances: a Receive with an unallocated remainder can carry output GST if it is a
// service advance (a bare advance has no HSN, so the rate is explicit).
const advanceSupplyType = ref<"Goods" | "Services">("Goods");
const advanceGstRate = ref<number | null>(null);
const error = ref<ErrorEnvelope | null>(null);
const saving = ref(false);

const parties = computed(() => (paymentType.value === "Receive" ? store.customers : store.suppliers));
const invoiceEndpoint = computed(() =>
  paymentType.value === "Receive" ? "/sales-invoices" : "/purchase-invoices",
);
const refDoctype = computed(() =>
  paymentType.value === "Receive" ? "Sales Invoice" : "Purchase Invoice",
);
const bankAccounts = computed(() =>
  store.leafAccounts.filter((a) => a.account_type === "Bank" || a.account_type === "Cash"),
);
const totalAllocated = computed(() =>
  Object.values(allocations.value).reduce((s, v) => s + (Number(v) || 0), 0),
);
const effectiveAmount = computed(() =>
  paidAmount.value !== null && paidAmount.value > 0 ? paidAmount.value : totalAllocated.value,
);
const unallocatedPreview = computed(() => effectiveAmount.value - totalAllocated.value);
// what actually moves through the bank: the party amount less anything withheld
const bankAmount = computed(() => effectiveAmount.value - totalDeductions.value);
const amountTooLow = computed(() => totalAllocated.value > effectiveAmount.value + 0.005);

watch(paymentType, () => {
  partyId.value = "";
  openInvoices.value = [];
  allocations.value = {};
  deductions.value = [];
});

watch(partyId, async () => {
  openInvoices.value = [];
  allocations.value = {};
  if (!partyId.value || paymentType.value === "Internal Transfer") return;
  // submitted invoices with an outstanding amount, for the selected party only
  const partyParam =
    paymentType.value === "Receive"
      ? { customer_id: partyId.value }
      : { supplier_id: partyId.value };
  const resp = await api.get<ListResponse<InvoiceListItem>>(invoiceEndpoint.value, {
    params: { page_size: 200, ...partyParam },
  });
  openInvoices.value = resp.data.items.filter(
    (i) => i.docstatus === 1 && Number(i.outstanding_amount) > 0,
  );
});

async function save(): Promise<void> {
  saving.value = true;
  error.value = null;
  try {
    const payload: Record<string, unknown> = {
      posting_date: postingDate.value,
      payment_type: paymentType.value,
      reference_no: referenceNo.value || null,
      reference_date: referenceDate.value || (referenceNo.value ? postingDate.value : null),
      mode_of_payment_id: modeOfPaymentId.value || null,
      remarks: remarks.value || null,
    };
    if (paymentType.value === "Internal Transfer") {
      Object.assign(payload, {
        paid_from_id: bankAccountId.value, paid_to_id: transferToId.value,
        paid_amount: paidAmount.value, received_amount: paidAmount.value,
      });
    } else {
      const references = Object.entries(allocations.value)
        .filter(([, amount]) => Number(amount) > 0)
        .map(([referenceId, amount]) => ({
          reference_doctype: refDoctype.value,
          reference_id: referenceId,
          allocated_amount: Number(amount),
        }));
      const ded = deductions.value.filter((d) => d.account_id && Number(d.amount) > 0);
      // Receive: the customer pays the full amount, the bank gets it less what was withheld.
      // Pay: the supplier is settled in full, the bank pays it less what we withhold.
      const party = effectiveAmount.value;
      const bank = party - ded.reduce((s, d) => s + Number(d.amount), 0);
      Object.assign(payload, {
        party_type: paymentType.value === "Receive" ? "Customer" : "Supplier",
        party_id: partyId.value,
        paid_amount: paymentType.value === "Receive" ? party : bank,
        received_amount: paymentType.value === "Receive" ? bank : party,
        references,
        deductions: ded.map((d) => ({
          account_id: d.account_id,
          amount: paymentType.value === "Receive" ? Number(d.amount) : -Number(d.amount),
          description: d.description || null,
          kind: d.kind || null,
          section_code: d.kind === "TDS" && d.section_code ? d.section_code : null,
          // one invoice settled: the deduction belongs to it
          ...(references.length === 1 ? { reference_doctype: references[0].reference_doctype, reference_id: references[0].reference_id } : {}),
        })),
      });
      if (paymentType.value === "Receive") {
        payload.paid_to_id = bankAccountId.value;
        // book GST on a service advance (only when there's an unallocated remainder)
        if (advanceSupplyType.value === "Services" && unallocatedPreview.value > 0.005 && advanceGstRate.value) {
          payload.advance_supply_type = "Services";
          payload.advance_gst_rate = advanceGstRate.value;
        }
      } else payload.paid_from_id = bankAccountId.value;
    }

    const resp = await api.post("/payment-entries", payload);
    await api.post(`/payment-entries/${(resp.data as { id: string }).id}/submit`);
    showForm.value = false;
    allocations.value = {};
    paidAmount.value = null;
    advanceSupplyType.value = "Goods";
    advanceGstRate.value = null;
    referenceNo.value = "";
    referenceDate.value = "";
    remarks.value = "";
    deductions.value = [];
    transferToId.value = "";
    await fetchList();
  } catch (e) {
    error.value = e as ErrorEnvelope;
  } finally {
    saving.value = false;
  }
}

const canSave = computed(() => {
  if (saving.value || !bankAccountId.value) return false;
  if (paymentType.value === "Internal Transfer") {
    return !!transferToId.value && transferToId.value !== bankAccountId.value && Number(paidAmount.value) > 0;
  }
  return !!partyId.value && effectiveAmount.value > 0 && !amountTooLow.value && bankAmount.value > 0;
});

const columns: Column[] = [
  { key: "name", label: "Payment" },
  { key: "party", label: "Party" },
  { key: "posting_date", label: "Date" },
  { key: "payment_type", label: "Type" },
  { key: "reference_no", label: "Reference" },
  { key: "paid_amount", label: "Amount", class: "text-right" },
  { key: "unallocated_amount", label: "Unallocated", class: "text-right" },
  { key: "status", label: "Status" },
];

const partyNames = computed(() => {
  const map = new Map<string, string>();
  for (const c of store.customers) map.set(c.id, c.customer_name);
  for (const s of store.suppliers) map.set(s.id, s.supplier_name);
  return map;
});

function partyName(row: PaymentEntryListItem): string {
  if (!row.party_id) return row.payment_type === "Internal Transfer" ? "Internal transfer" : "—";
  return partyNames.value.get(row.party_id) ?? "—";
}

// Deep link from an invoice's "Pay" button: ?type=Receive&party_id=...
// Applied reactively because the sidebar's bare /payment-entries link only drops
// the query without remounting the view, and must close the prefilled form.
function applyPrefillFromRoute(): void {
  const queryType = route.query.type;
  const queryParty = route.query.party_id;
  if (queryType !== "Receive" && queryType !== "Pay" && queryType !== "Internal Transfer") {
    showForm.value = false;
    return;
  }
  paymentType.value = queryType;
  showForm.value = true;
  if (typeof queryParty === "string") partyId.value = queryParty;
}

watch(() => [route.query.type, route.query.party_id], applyPrefillFromRoute);

onMounted(async () => {
  // allSettled: a lookup this user may not read must not throw past the list's own message
  await Promise.allSettled([
    fetchList(), store.fetchAccounts(), store.fetchCustomers(), store.fetchSuppliers(),
    api.get<{ items: ModeOfPayment[] }>("/registry/mode-of-payment", { params: { page_size: 100 } })
      .then((r) => (modes.value = r.data.items ?? [])),
  ]);
  applyPrefillFromRoute();
});
</script>

<template>
  <div>
    <div class="mb-4 flex items-center justify-between">
      <div>
        <h1 class="text-xl font-semibold text-gray-900">Payment Entries</h1>
        <p class="text-sm text-gray-500">{{ total }} total</p>
      </div>
      <div v-if="listError?.code !== 'ERR_PERMISSION_DENIED'" class="flex items-center gap-4">
        <label class="flex items-center gap-2 text-sm text-gray-600">
          <input v-model="showCancelled" type="checkbox" @change="onShowCancelled" /> Show cancelled
        </label>
        <button v-if="access.can('Payment Entry', 'create')" class="btn-primary" @click="showForm = !showForm">
          {{ showForm ? "Close" : "New Payment" }}
        </button>
      </div>
    </div>

    <form v-if="showForm" class="mb-6 rounded-lg border border-gray-200 bg-white p-5 shadow-sm" @submit.prevent="save">
      <div class="grid grid-cols-5 gap-4">
        <div>
          <label class="form-label">Type</label>
          <select v-model="paymentType" class="form-input">
            <option>Receive</option>
            <option>Pay</option>
            <option value="Internal Transfer">Internal Transfer</option>
          </select>
        </div>
        <div v-if="paymentType !== 'Internal Transfer'">
          <label class="form-label">{{ paymentType === "Receive" ? "Customer" : "Supplier" }}*</label>
          <select v-model="partyId" required class="form-input">
            <option value="" disabled>Select…</option>
            <option v-for="p in parties" :key="p.id" :value="p.id">
              {{ "customer_name" in p ? p.customer_name : p.supplier_name }}
            </option>
          </select>
        </div>
        <div>
          <label class="form-label">{{ paymentType === "Internal Transfer" ? "From account*" : "Bank/Cash Account*" }}</label>
          <select v-model="bankAccountId" required class="form-input">
            <option value="" disabled>Select…</option>
            <option v-for="a in bankAccounts" :key="a.id" :value="a.id">{{ a.account_name }}</option>
          </select>
        </div>
        <div v-if="paymentType === 'Internal Transfer'">
          <label class="form-label">To account*</label>
          <select v-model="transferToId" required class="form-input">
            <option value="" disabled>Select…</option>
            <option v-for="a in bankAccounts.filter((x) => x.id !== bankAccountId)" :key="a.id" :value="a.id">{{ a.account_name }}</option>
          </select>
        </div>
        <div>
          <label class="form-label">Posting Date*</label>
          <input v-model="postingDate" type="date" required class="form-input" />
        </div>
        <div>
          <label class="form-label">Amount{{ paymentType === "Internal Transfer" ? "*" : "" }}</label>
          <input
            v-model.number="paidAmount"
            type="number"
            min="0"
            step="any"
            class="form-input"
            :placeholder="totalAllocated ? totalAllocated.toFixed(2) : paymentType === 'Internal Transfer' ? '' : 'e.g. advance'"
          />
        </div>
      </div>

      <div class="mt-4 grid grid-cols-5 gap-4">
        <div>
          <label class="form-label">Cheque / UTR no.</label>
          <input v-model="referenceNo" class="form-input" placeholder="as the bank will show it" />
        </div>
        <div>
          <label class="form-label">Reference date</label>
          <input v-model="referenceDate" type="date" class="form-input" />
        </div>
        <div>
          <label class="form-label">Mode of payment</label>
          <select v-model="modeOfPaymentId" class="form-input">
            <option value="">—</option>
            <option v-for="m in modes" :key="m.id" :value="m.id">{{ m.mode_name || m.name }}</option>
          </select>
          <p v-if="!modes.length" class="mt-1 text-xs text-gray-400">None set up yet: add them under Mode of Payment.</p>
        </div>
        <div class="col-span-2">
          <label class="form-label">Remarks</label>
          <input v-model="remarks" class="form-input" />
        </div>
      </div>

      <div v-if="openInvoices.length && paymentType !== 'Internal Transfer'" class="mt-4">
        <h2 class="mb-2 text-sm font-semibold text-gray-900">Allocate against open invoices</h2>
        <div
          v-for="invoice in openInvoices"
          :key="invoice.id"
          class="mb-1 grid grid-cols-12 items-center gap-2 text-sm"
        >
          <span class="col-span-4 font-medium text-gray-900">{{ invoice.name }}</span>
          <span class="col-span-3 text-gray-500">{{ formatDate(invoice.posting_date) }}</span>
          <span class="col-span-2 text-right">{{ formatCurrency(invoice.outstanding_amount, companyCurrency) }}</span>
          <input
            v-model.number="allocations[invoice.id]"
            type="number"
            min="0"
            step="any"
            :max="Number(invoice.outstanding_amount)"
            placeholder="Allocate"
            class="form-input col-span-3"
          />
        </div>
      </div>
      <p v-else-if="partyId && paymentType !== 'Internal Transfer'" class="mt-4 text-sm text-gray-500">
        No open invoices for this party — the payment will be recorded on account
        (reconcile it later from the Reconciliation page).
      </p>

      <div
        v-if="paymentType === 'Receive' && unallocatedPreview > 0.005"
        class="mt-4 rounded-md border border-gray-200 bg-gray-50 p-3"
      >
        <h2 class="mb-2 text-sm font-semibold text-gray-900">Advance ({{ formatCurrency(unallocatedPreview, companyCurrency) }} on account)</h2>
        <div class="grid grid-cols-2 gap-4">
          <div>
            <label class="form-label">Supply type</label>
            <select v-model="advanceSupplyType" class="form-input">
              <option value="Goods">Goods (no GST on advance)</option>
              <option value="Services">Services (GST on advance)</option>
            </select>
          </div>
          <div v-if="advanceSupplyType === 'Services'">
            <label class="form-label">GST rate %</label>
            <input v-model.number="advanceGstRate" type="number" min="0" step="0.01" placeholder="e.g. 18" class="form-input" />
          </div>
        </div>
        <p class="mt-2 text-xs text-gray-500">
          A service advance is treated as GST-inclusive — output GST is booked now and reported in
          GSTR-1 Table 11, then reversed when the advance is adjusted to an invoice.
        </p>
      </div>

      <div v-if="paymentType !== 'Internal Transfer' && partyId" class="mt-4">
        <div class="flex items-center justify-between">
          <h2 class="text-sm font-semibold text-gray-900">
            Deductions <span class="font-normal text-gray-500">(TDS or charges {{ paymentType === "Receive" ? "the customer withheld" : "you withhold" }})</span>
          </h2>
          <button type="button" class="text-xs font-medium text-primary hover:underline"
                  @click="deductions.push({ kind: 'TDS', account_id: '', amount: null, description: '' })">+ Add deduction</button>
        </div>
        <div v-for="(d, i) in deductions" :key="i" class="mt-1 grid grid-cols-12 items-center gap-2 text-sm">
          <select v-model="d.kind" class="form-input col-span-2" title="What the deduction is">
            <option v-for="k in DEDUCTION_KINDS" :key="k" :value="k">{{ k }}</option>
          </select>
          <select v-model="d.account_id" class="form-input col-span-4">
            <option value="">Account (e.g. TDS Receivable, Bank Charges)…</option>
            <option v-for="a in store.accountOptions" :key="a.value" :value="a.value">{{ a.label }}</option>
          </select>
          <input v-model.number="d.amount" type="number" min="0" step="any" placeholder="Amount" class="form-input col-span-2" />
          <input v-if="d.kind === 'TDS'" v-model="d.section_code" placeholder="194J" class="form-input col-span-1" />
          <input v-model="d.description" placeholder="Description (optional)" :class="d.kind === 'TDS' ? 'form-input col-span-2' : 'form-input col-span-3'" />
          <button type="button" class="text-gray-400 hover:text-red-600" @click="deductions.splice(i, 1)">✕</button>
        </div>
      </div>

      <div class="mt-3 flex items-center justify-between text-sm">
        <p :class="amountTooLow ? 'text-red-600' : 'text-gray-600'">
          Paying {{ formatCurrency(effectiveAmount, companyCurrency) }}
          <template v-if="totalAllocated > 0">
            · allocated {{ formatCurrency(totalAllocated, companyCurrency) }}
          </template>
          <template v-if="unallocatedPreview > 0.005">
            · {{ formatCurrency(unallocatedPreview, companyCurrency) }} on account
          </template>
          <template v-if="totalDeductions > 0"> · less deductions {{ formatCurrency(totalDeductions, companyCurrency) }} = the bank
            {{ paymentType === "Receive" ? "receives" : "pays" }} {{ formatCurrency(bankAmount, companyCurrency) }}</template>
          <template v-if="amountTooLow"> — amount is less than the allocations</template>
        </p>
        <button
          type="submit"
          class="btn-primary"
          :disabled="!canSave"
        >
          {{ saving ? "Posting…" : "Save & Submit" }}
        </button>
      </div>
      <p v-if="error" class="mt-2 text-sm text-red-600">{{ error.detail }}</p>
    </form>

    <DataTable :error="listError" :columns="columns" :rows="items" :loading="loading" @row-click="openDetail">
      <template #cell-name="{ row }">
        <span class="font-medium text-primary">{{ row.name }}</span>
      </template>
      <template #cell-party="{ row }">
        {{ partyName(row) }}
      </template>
      <template #cell-posting_date="{ value }">
        {{ formatDate(String(value)) }}
      </template>
      <template #cell-reference_no="{ value }">
        {{ value ?? "—" }}
      </template>
      <template #cell-paid_amount="{ value }">
        {{ formatCurrency(String(value), companyCurrency) }}
      </template>
      <template #cell-unallocated_amount="{ row }">
        <!-- a transfer between own accounts has no party, so nothing to allocate -->
        <span v-if="row.payment_type === 'Internal Transfer'" class="text-gray-400">—</span>
        <span v-else :class="Number(row.unallocated_amount) > 0 ? 'font-medium text-amber-700' : 'text-gray-400'">
          {{ formatCurrency(row.unallocated_amount ?? 0, companyCurrency) }}
        </span>
      </template>
      <template #cell-payment_type="{ value }">
        {{ value === "Internal Transfer" ? "Transfer" : value }}
      </template>
      <template #cell-status="{ value }">
        <StatusBadge :status="String(value)" />
      </template>
    </DataTable>
    <PaginationFooter :page="page" :page-size="pageSize" :total="total" @go-to="goToPage" />
  </div>
</template>
