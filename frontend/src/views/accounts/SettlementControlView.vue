<script setup lang="ts">
// Settlement control: every loop a payment, an invoice or a bank line has opened and nobody
// has closed yet (docs/BANK_RECONCILIATION_SETTLEMENT_PLAN.md §4.6). TDS customers kept back
// until Form 26AS shows it, TDS/TCS to deposit, GST-TDS to be credited, retention, supplier
// credit notes, invoices paid in part, supplier bills at risk (180 days ITC, MSME 45 days),
// advances, and bank lines not reconciled.

import { computed, onMounted, ref } from "vue";
import { api } from "@/api/client";
import { formatCurrency, formatDate } from "@/utils/format";
import { useCompanyCurrency } from "@/composables/useCompanyCurrency";
import type { ErrorEnvelope } from "@/types/core";

interface OpenItem {
  loop: string;
  reference: string;
  reference_type: string | null;
  reference_id: string | null;
  deduction_id: string | null;
  party_name: string | null;
  detail: string | null;
  posting_date: string | null;
  due_date: string | null;
  amount: string;
  age_days: number;
  overdue: boolean;
  action: string;
}
interface Group { loop: string; explanation: string; count: number; total: string; items: OpenItem[] }
interface Report { as_of: string; groups: Group[] }

const currency = useCompanyCurrency();
const money = (v: string | number | null | undefined): string => formatCurrency(v, currency.value);
const report = ref<Report | null>(null);
const loading = ref(true);
const error = ref<string | null>(null);
const message = ref<string | null>(null);
const asOf = ref<string>("");
const showEmpty = ref(false);
const open = ref<Record<string, boolean>>({});

const groups = computed(() => (report.value?.groups ?? []).filter((g) => showEmpty.value || g.count > 0));
const openCount = computed(() => (report.value?.groups ?? []).reduce((s, g) => s + g.count, 0));

function link(i: OpenItem): string | null {
  if (!i.reference_id) return i.loop.endsWith("to deposit") ? "/bank-reconciliation" : null;
  switch (i.reference_type) {
    case "Payment Entry": return `/payment-entries/${i.reference_id}`;
    case "Sales Invoice": return `/sales-invoices/${i.reference_id}`;
    case "Purchase Invoice": return `/purchase-invoices/${i.reference_id}`;
    case "Bank Transaction": return "/bank-reconciliation";
    default: return null;
  }
}

async function load(): Promise<void> {
  loading.value = true;
  error.value = null;
  try {
    const resp = await api.get<Report>("/settlement/open-items", { params: asOf.value ? { as_of: asOf.value } : {} });
    report.value = resp.data;
    asOf.value = resp.data.as_of;
    for (const g of resp.data.groups) if (open.value[g.loop] === undefined) open.value[g.loop] = g.count > 0 && g.count <= 15;
  } catch (e) {
    const env = e as ErrorEnvelope;
    error.value = env?.code === "ERR_PERMISSION_DENIED" ? `You don't have access to settlement control: ${env.detail}` : env?.detail ?? "Could not load the open items.";
  } finally {
    loading.value = false;
  }
}

async function close(i: OpenItem): Promise<void> {
  const what = i.action.replace(/^Mark /, "");
  const ref = prompt(`${i.action}: ${i.reference}${i.party_name ? ` (${i.party_name})` : ""}, ${money(i.amount)}.\n\nReference (e.g. 26AS quarter, GST portal date, credit note no.):`, "");
  if (ref === null) return;
  try {
    await api.post(`/settlement/deductions/${i.deduction_id}/close`, { closed_on: asOf.value, closure_ref: ref || null });
    message.value = `${i.reference}: ${what}.`;
    await load();
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not close it.";
  }
}

onMounted(load);
</script>

<template>
  <div class="space-y-4">
    <div class="flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 class="text-2xl font-semibold text-gray-900">Settlement control</h1>
        <p class="text-sm text-gray-500">
          Every part of a bill closes somewhere: the net through the bank, TDS in Form 26AS or a challan, GST in the return,
          discounts and interest in their notes. This lists what has not closed yet.
        </p>
      </div>
      <div class="flex items-center gap-2 text-sm">
        <label class="text-gray-600">As of</label>
        <input v-model="asOf" type="date" class="form-input w-40 py-1.5" @change="load" />
        <label class="flex items-center gap-1 text-gray-600"><input v-model="showEmpty" type="checkbox" /> show closed loops</label>
      </div>
    </div>
    <p v-if="message" class="rounded bg-green-50 px-3 py-2 text-sm text-green-800">{{ message }}</p>
    <p v-if="error" class="rounded bg-red-50 px-3 py-2 text-sm text-red-700">{{ error }}</p>
    <div v-if="loading" class="text-gray-500">Loading…</div>
    <template v-else-if="report">
      <p class="text-sm text-gray-600" data-testid="open-count">
        {{ openCount ? `${openCount} open item${openCount === 1 ? "" : "s"} across ${groups.filter((g) => g.count).length} loop(s).` : "Every loop is closed." }}
      </p>
      <div v-for="g in groups" :key="g.loop" class="rounded-lg border border-gray-200 bg-white" :data-loop="g.loop">
        <button class="flex w-full items-center justify-between px-4 py-3 text-left" @click="open[g.loop] = !open[g.loop]">
          <span>
            <span class="font-medium text-gray-900">{{ g.loop }}</span>
            <span class="ml-2 rounded-full px-2 py-0.5 text-xs" :class="g.count ? 'bg-amber-100 text-amber-800' : 'bg-green-100 text-green-800'">{{ g.count }}</span>
            <span class="block text-xs text-gray-500">{{ g.explanation }}</span>
          </span>
          <span class="tabular-nums text-gray-700">{{ money(g.total) }}</span>
        </button>
        <table v-if="open[g.loop] && g.items.length" class="w-full border-t border-gray-100 text-sm">
          <thead class="bg-gray-50 text-left text-xs text-gray-500">
            <tr><th class="px-4 py-1.5">Reference</th><th>Party</th><th>Detail</th><th>Date</th><th>Due</th><th class="text-right">Amount</th><th class="text-right">Age</th><th class="px-4"></th></tr>
          </thead>
          <tbody>
            <tr v-for="(i, k) in g.items" :key="k" class="border-t border-gray-100">
              <td class="px-4 py-1.5">
                <router-link v-if="link(i)" :to="link(i)!" class="text-primary hover:underline">{{ i.reference }}</router-link>
                <span v-else>{{ i.reference }}</span>
              </td>
              <td>{{ i.party_name ?? "" }}</td>
              <td class="max-w-xs truncate text-gray-600" :title="i.detail ?? ''">{{ i.detail }}</td>
              <td>{{ i.posting_date ? formatDate(i.posting_date) : "" }}</td>
              <td :class="i.overdue ? 'text-red-600' : ''">{{ i.due_date ? formatDate(i.due_date) : "" }}</td>
              <td class="text-right tabular-nums">{{ money(i.amount) }}</td>
              <td class="text-right tabular-nums" :class="i.overdue ? 'text-red-600' : 'text-gray-500'">{{ i.age_days }}d</td>
              <td class="px-4 text-right">
                <button v-if="i.deduction_id" class="btn-secondary px-2 py-0.5 text-xs" @click="close(i)">{{ i.action }}</button>
                <span v-else class="text-xs text-gray-500">{{ i.action }}</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
  </div>
</template>
