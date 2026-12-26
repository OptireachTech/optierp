<script setup lang="ts">
// Time and fees (workbench plan 3.3): finished work not yet billed, fees per assignment, the firm's standard
// fee for each kind of task, and fees invoiced as a draft Sales Invoice in the firm's own books.
import { computed, reactive, ref, watch } from "vue";
import { RouterLink } from "vue-router";
import { api } from "@/api/client";
import { useSecretarialStore } from "@/stores/secretarial";
import type { ErrorEnvelope } from "@/types/core";

interface Work { task_id: string; title: string; task_type: string | null; entity_id: string; entity_name: string; completed_on: string | null; minutes: number; standard_fee: string | null }
interface Fee {
  id: string; entity_id: string; entity_name: string; task_id: string | null; task_title: string | null; fy: string | null;
  description: string; amount: string; item_id: string | null; item_name: string | null; sac_code: string | null;
  customer_id: string | null; customer_name: string | null; status: "unbilled" | "invoiced" | "cancelled";
  sales_invoice_id: string | null; invoice_name: string | null; invoice_status: string | null; invoice_history: string | null;
  minutes: number; per_hour: string | null;
}
interface Rate { id: string; task_type: string; description: string; amount: string; item_id: string | null; item_name: string | null }
interface Party { id: string; name: string }
interface Summary { total_minutes: number; people: { user_id: string | null; user_name: string | null; minutes: number; billable_minutes: number }[]; clients: { entity_id: string | null; entity_name: string; minutes: number }[] }

const TASK_TYPES: [string, string][] = [
  ["ANNUAL-FILING", "Annual ROC filings"], ["AGM", "Annual General Meeting"], ["BOARD-MEETING", "Board meeting"],
  ["DIR-APPOINT", "Director appointment"], ["DIR-RESIGN", "Director resignation"], ["DIR-3-KYC", "Director KYC"],
  ["AUDITOR-APPOINT", "Auditor appointment"], ["CHARGE", "Charge creation or satisfaction"], ["ONBOARDING", "New client onboarding"],
];

const store = useSecretarialStore();
void store.load(); // opened directly or refreshed: the "Working on" picker and its client come from here
const entityId = computed(() => store.entityId);
const allClients = ref(false);
const work = ref<Work[]>([]);
const fees = ref<Fee[]>([]);
const rates = ref<Rate[]>([]);
const customers = ref<Party[]>([]);
const summary = ref<Summary | null>(null);
const error = ref<ErrorEnvelope | null>(null);
const busy = ref(false);
const picked = ref<string[]>([]);
const made = ref<{ sales_invoice_id: string; name: string; grand_total: string; customer_name: string } | null>(null);
const today = new Date().toISOString().slice(0, 10);
const monthStart = today.slice(0, 8) + "01";
const invoiceForm = reactive({ posting_date: today, due_date: "" });
const rateForm = reactive({ task_type: "ANNUAL-FILING", description: "", amount: "" });
const feeForm = reactive({ description: "", amount: "", sac_code: "", fy: "" });
const amounts = reactive<Record<string, string>>({});

const scope = computed(() => (allClients.value || !entityId.value ? {} : { entity_id: entityId.value }));
const pickedFees = computed(() => fees.value.filter((f) => picked.value.includes(f.id)));
const pickedCustomers = computed(() => new Set(pickedFees.value.map((f) => f.customer_id)));
const canInvoice = computed(() => pickedFees.value.length > 0 && pickedCustomers.value.size === 1 && !pickedCustomers.value.has(null));

function envelope(e: unknown): ErrorEnvelope {
  return (e as { response?: { data: ErrorEnvelope } }).response?.data ?? (e as ErrorEnvelope);
}
function rupees(v: string | null): string {
  return v === null ? "—" : `₹${Number(v).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
}
function hours(m: number): string {
  return m ? `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, "0")}m` : "—";
}

async function run(fn: () => Promise<void>): Promise<void> {
  busy.value = true;
  error.value = null;
  try {
    await fn();
  } catch (e) {
    error.value = envelope(e);
  } finally {
    busy.value = false;
  }
}

async function load(): Promise<void> {
  await run(async () => {
    work.value = (await api.get<Work[]>("/secretarial/fees/unbilled-work", { params: scope.value })).data;
    fees.value = (await api.get<Fee[]>("/secretarial/fees", { params: scope.value })).data;
    rates.value = (await api.get<Rate[]>("/secretarial/fee-rates")).data;
    summary.value = (await api.get<Summary>("/secretarial/time-summary", { params: { start: monthStart, end: today } })).data;
    if (!customers.value.length) {
      const r = await api.get<{ items: Record<string, string>[] }>("/customers", { params: { page_size: 200 } });
      customers.value = r.data.items.map((c) => ({ id: c.id, name: c.customer_name }));
    }
    for (const w of work.value) if (!(w.task_id in amounts)) amounts[w.task_id] = w.standard_fee ?? "";
    picked.value = picked.value.filter((id) => fees.value.some((f) => f.id === id && f.status === "unbilled"));
  });
}

async function bill(w: Work): Promise<void> {
  await run(async () => {
    const body: Record<string, unknown> = { entity_id: w.entity_id, task_id: w.task_id };
    if (amounts[w.task_id]) body.amount = amounts[w.task_id];
    await api.post("/secretarial/fees", body);
  });
  await load();
}

async function addFee(): Promise<void> {
  if (!entityId.value) return;
  await run(async () => {
    await api.post("/secretarial/fees", {
      entity_id: entityId.value, description: feeForm.description, amount: feeForm.amount,
      sac_code: feeForm.sac_code || null, fy: feeForm.fy || null,
    });
    Object.assign(feeForm, { description: "", amount: "", sac_code: "", fy: "" });
  });
  await load();
}

async function setCustomer(fee: Fee, customerId: string): Promise<void> {
  await run(async () => {
    await api.patch(`/secretarial/fees/${fee.id}`, { customer_id: customerId || null });
  });
  await load();
}

async function cancel(fee: Fee): Promise<void> {
  await run(async () => {
    await api.post(`/secretarial/fees/${fee.id}/cancel`);
  });
  await load();
}

async function invoice(): Promise<void> {
  await run(async () => {
    made.value = (await api.post("/secretarial/fees/invoice", {
      fee_ids: picked.value, posting_date: invoiceForm.posting_date, due_date: invoiceForm.due_date || null,
    })).data;
    picked.value = [];
  });
  await load();
}

async function saveRate(): Promise<void> {
  await run(async () => {
    rates.value = (await api.put<Rate[]>("/secretarial/fee-rates", {
      task_type: rateForm.task_type,
      description: rateForm.description || TASK_TYPES.find(([k]) => k === rateForm.task_type)?.[1] || rateForm.task_type,
      amount: rateForm.amount,
    })).data;
    rateForm.amount = "";
    rateForm.description = "";
  });
}

async function removeRate(rate: Rate): Promise<void> {
  await run(async () => {
    await api.delete(`/secretarial/fee-rates/${rate.id}`);
    rates.value = rates.value.filter((r) => r.id !== rate.id);
  });
}

watch([entityId, allClients], () => void load(), { immediate: true });
</script>

<template>
  <div>
    <div class="mb-4 flex flex-wrap items-end justify-between gap-2">
      <div>
        <h1 class="text-xl font-semibold text-gray-900">Time and fees</h1>
        <p class="max-w-3xl text-sm text-gray-500">
          Finished work not yet billed, the fee for each assignment, and the time behind it. Fees for one customer go
          on one draft Sales Invoice in your books: check its GST there and submit it in Selling.
        </p>
      </div>
      <label class="flex items-center gap-1 text-sm text-gray-600">
        <input v-model="allClients" type="checkbox" /> Every client
      </label>
    </div>
    <p v-if="error" class="mb-3 rounded border border-red-200 bg-red-50 p-3 text-sm text-red-700">{{ error.detail }}</p>

    <div class="grid gap-4 xl:grid-cols-3">
      <div class="space-y-4 xl:col-span-2">
        <div class="overflow-hidden rounded-lg border border-gray-200 bg-white shadow-sm">
          <h2 class="border-b border-gray-100 bg-gray-50 px-4 py-2 text-sm font-semibold text-gray-900">Finished, not billed</h2>
          <p v-if="!work.length" class="p-4 text-sm text-gray-500">Every finished task has a fee.</p>
          <table v-else class="w-full text-sm">
            <thead class="text-left text-xs text-gray-500">
              <tr><th class="px-4 py-2">Task</th><th class="px-2">Client</th><th class="px-2">Time</th><th class="px-2">Fee</th><th></th></tr>
            </thead>
            <tbody>
              <tr v-for="w in work" :key="w.task_id" class="border-t border-gray-100">
                <td class="px-4 py-2">{{ w.title }}<span v-if="w.completed_on" class="block text-xs text-gray-500">done {{ w.completed_on }}</span></td>
                <td class="px-2">{{ w.entity_name }}</td>
                <td class="px-2">{{ hours(w.minutes) }}</td>
                <td class="px-2">
                  <input v-model="amounts[w.task_id]" :placeholder="w.standard_fee ? '' : 'Amount'" class="w-28 rounded border border-gray-300 px-2 py-1 text-sm" />
                </td>
                <td class="px-2 text-right">
                  <button class="rounded border border-gray-300 px-2 py-1 text-xs hover:bg-gray-50" :disabled="busy" @click="bill(w)">Raise fee</button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="overflow-hidden rounded-lg border border-gray-200 bg-white shadow-sm">
          <div class="flex flex-wrap items-center justify-between gap-2 border-b border-gray-100 bg-gray-50 px-4 py-2">
            <h2 class="text-sm font-semibold text-gray-900">Fees</h2>
            <div class="flex flex-wrap items-center gap-2 text-xs">
              <input v-model="invoiceForm.posting_date" type="date" title="Invoice date" class="rounded border border-gray-300 px-2 py-1" />
              <input v-model="invoiceForm.due_date" type="date" title="Due date (optional)" class="rounded border border-gray-300 px-2 py-1" />
              <button class="rounded bg-blue-600 px-3 py-1 text-white hover:bg-blue-500 disabled:opacity-50" :disabled="!canInvoice || busy" @click="invoice">
                Invoice {{ picked.length || "" }} selected
              </button>
            </div>
          </div>
          <p v-if="picked.length && !canInvoice" class="px-4 pt-2 text-xs text-amber-800">
            One invoice is for one customer: pick fees that all have the same customer.
          </p>
          <p v-if="made" class="m-3 rounded border border-green-300 bg-green-50 p-2 text-sm">
            Draft invoice <strong>{{ made.name }}</strong> for {{ made.customer_name }}, {{ rupees(made.grand_total) }}.
            <RouterLink :to="`/sales-invoices/${made.sales_invoice_id}`" class="underline">Open it in Selling</RouterLink> to check the GST and submit it.
          </p>
          <p v-if="!fees.length" class="p-4 text-sm text-gray-500">No fees yet.</p>
          <table v-else class="w-full text-sm">
            <thead class="text-left text-xs text-gray-500">
              <tr><th class="w-8 px-4 py-2"></th><th class="px-2">Fee</th><th class="px-2">Amount</th><th class="px-2">Time</th><th class="px-2">Customer</th><th class="px-2">Invoice</th><th></th></tr>
            </thead>
            <tbody>
              <tr v-for="f in fees" :key="f.id" class="border-t border-gray-100" :class="f.status === 'cancelled' ? 'text-gray-400' : ''">
                <td class="px-4 py-2"><input v-if="f.status === 'unbilled'" v-model="picked" type="checkbox" :value="f.id" /></td>
                <td class="px-2 py-2">
                  {{ f.description }}
                  <span class="block text-xs text-gray-500">{{ f.entity_name }}<template v-if="f.item_name"> · {{ f.item_name }}</template><template v-else-if="f.sac_code"> · SAC {{ f.sac_code }}</template></span>
                  <span v-if="f.invoice_history" class="block whitespace-pre-line text-xs text-amber-800">{{ f.invoice_history }}</span>
                </td>
                <td class="px-2">{{ rupees(f.amount) }}</td>
                <td class="px-2">{{ hours(f.minutes) }}<span v-if="f.per_hour" class="block text-xs text-gray-500">{{ rupees(f.per_hour) }}/h</span></td>
                <td class="px-2">
                  <select v-if="f.status === 'unbilled'" :value="f.customer_id ?? ''" class="max-w-[12rem] rounded border border-gray-300 px-1 py-1 text-xs" @change="setCustomer(f, ($event.target as HTMLSelectElement).value)">
                    <option value="">— pick a customer —</option>
                    <option v-for="c in customers" :key="c.id" :value="c.id">{{ c.name }}</option>
                  </select>
                  <span v-else>{{ f.customer_name ?? "—" }}</span>
                </td>
                <td class="px-2">
                  <template v-if="f.invoice_name">{{ f.invoice_name }}<span class="block text-xs text-gray-500">{{ f.invoice_status }}</span></template>
                  <span v-else class="text-xs text-gray-500">{{ f.status }}</span>
                </td>
                <td class="px-2 text-right">
                  <button v-if="f.status === 'unbilled'" class="text-xs text-red-700 hover:underline" @click="cancel(f)">Cancel</button>
                </td>
              </tr>
            </tbody>
          </table>
          <div v-if="entityId && !allClients" class="grid gap-2 border-t border-gray-100 p-3 sm:grid-cols-5">
            <input v-model="feeForm.description" placeholder="A fee with no task: what for" class="rounded border border-gray-300 px-2 py-1 text-sm sm:col-span-2" />
            <input v-model="feeForm.amount" placeholder="Amount" class="rounded border border-gray-300 px-2 py-1 text-sm" />
            <input v-model="feeForm.sac_code" placeholder="SAC (optional)" class="rounded border border-gray-300 px-2 py-1 text-sm" />
            <button class="rounded border border-gray-300 px-2 py-1 text-xs hover:bg-gray-50 disabled:opacity-50" :disabled="!feeForm.description || !feeForm.amount || busy" @click="addFee">Add fee</button>
          </div>
        </div>
      </div>

      <div class="space-y-4">
        <div class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
          <h2 class="mb-2 text-sm font-semibold text-gray-900">Standard fees</h2>
          <p class="mb-2 text-xs text-gray-500">Offered when a finished task of that kind is billed.</p>
          <ul class="mb-3 space-y-1 text-sm">
            <li v-for="r in rates" :key="r.id" class="flex items-center justify-between gap-2">
              <span>{{ r.description }} <span class="text-xs text-gray-500">({{ r.task_type }})</span></span>
              <span class="flex items-center gap-2">{{ rupees(r.amount) }}<button class="text-xs text-red-700 hover:underline" @click="removeRate(r)">Remove</button></span>
            </li>
            <li v-if="!rates.length" class="text-gray-500">None set.</li>
          </ul>
          <div class="grid gap-2 text-sm">
            <select v-model="rateForm.task_type" class="rounded border border-gray-300 px-2 py-1">
              <option v-for="[k, label] in TASK_TYPES" :key="k" :value="k">{{ label }}</option>
            </select>
            <input v-model="rateForm.amount" placeholder="Fee, ₹" class="rounded border border-gray-300 px-2 py-1" />
            <button class="rounded border border-gray-300 px-2 py-1 text-xs hover:bg-gray-50 disabled:opacity-50" :disabled="!rateForm.amount || busy" @click="saveRate">Set</button>
          </div>
        </div>

        <div v-if="summary" class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
          <h2 class="mb-2 text-sm font-semibold text-gray-900">Time this month: {{ hours(summary.total_minutes) }}</h2>
          <p class="text-xs font-medium text-gray-700">By person</p>
          <ul class="mb-2 text-sm">
            <li v-for="p in summary.people" :key="p.user_id ?? 'none'" class="flex justify-between"><span>{{ p.user_name ?? "—" }}</span><span>{{ hours(p.minutes) }}</span></li>
          </ul>
          <p class="text-xs font-medium text-gray-700">By client</p>
          <ul class="text-sm">
            <li v-for="c in summary.clients" :key="c.entity_id ?? 'none'" class="flex justify-between"><span>{{ c.entity_name }}</span><span>{{ hours(c.minutes) }}</span></li>
          </ul>
          <p v-if="!summary.people.length" class="text-sm text-gray-500">No time logged. Log it on a task under Work.</p>
        </div>
      </div>
    </div>
  </div>
</template>
