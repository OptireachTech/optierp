<script setup lang="ts">
// Read-only payment due-date breakdown for a chosen Payment Terms Template.
// Fetches the template's installments once, then derives rows from the document
// total + posting date (see utils/paymentSchedule), plus the early-payment discount
// and late-payment interest the terms agree (a template may carry both), so what
// settlement later books is visible on the invoice. Renders nothing when no
// template is selected.

import { computed, ref, watch } from "vue";
import { api } from "@/api/client";
import { formatCurrency, formatDate } from "@/utils/format";
import {
  buildPaymentSchedule,
  totalPortion,
  type PaymentInstallment,
} from "@/utils/paymentSchedule";

const props = defineProps<{
  templateId: string | null | undefined;
  total: number;
  postingDate: string;
  currency: string;
}>();

interface TermsTemplate {
  terms?: PaymentInstallment[];
  template_name?: string;
  discount_percentage?: number | string | null;
  discount_days?: number | string | null;
  discount_gst_mode?: string | null;
  interest_rate?: number | string | null;
  interest_grace_days?: number | string | null;
}

const installments = ref<PaymentInstallment[]>([]);
const templateName = ref<string>("");
const template = ref<TermsTemplate | null>(null);
const loading = ref(false);

watch(
  () => props.templateId,
  async (id) => {
    installments.value = [];
    templateName.value = "";
    template.value = null;
    if (!id) return;
    loading.value = true;
    try {
      const resp = await api.get<TermsTemplate>(`/registry/payment-terms-template/${id}`);
      template.value = resp.data;
      installments.value = resp.data.terms ?? [];
      templateName.value = resp.data.template_name ?? "";
    } catch {
      installments.value = [];
    } finally {
      loading.value = false;
    }
  },
  { immediate: true },
);

const rows = computed(() =>
  buildPaymentSchedule(installments.value, props.total, props.postingDate),
);
const portionSum = computed(() => totalPortion(installments.value));

function addDays(iso: string, days: number): string {
  const d = new Date(`${iso}T00:00:00Z`);
  if (Number.isNaN(d.getTime())) return iso;
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}
const discount = computed(() => {
  const pct = Number(template.value?.discount_percentage) || 0;
  if (pct <= 0 || !props.postingDate) return null;
  return {
    pct,
    amount: Math.round(((Number(props.total) || 0) * pct) / 100 * 100) / 100,
    until: addDays(props.postingDate, Number(template.value?.discount_days) || 0),
    creditNote: template.value?.discount_gst_mode === "Credit Note",
  };
});
const interest = computed(() => {
  const rate = Number(template.value?.interest_rate) || 0;
  return rate > 0 ? { rate, grace: Number(template.value?.interest_grace_days) || 0 } : null;
});
</script>

<template>
  <div v-if="templateId && (rows.length || discount || interest)" class="mt-3" data-testid="payment-terms">
    <div class="mb-1 text-xs font-semibold uppercase tracking-wide text-gray-400">
      Payment Terms<span v-if="templateName" class="ml-1 normal-case text-gray-600">· {{ templateName }}</span>
    </div>
    <table v-if="rows.length" class="min-w-full max-w-lg text-sm">
      <thead class="text-left text-xs uppercase text-gray-500">
        <tr>
          <th class="py-1 pr-4">Installment</th>
          <th class="py-1 pr-4 text-right">%</th>
          <th class="py-1 pr-4">Due Date</th>
          <th class="py-1 text-right">Amount</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="(r, i) in rows" :key="i" class="border-t border-gray-100">
          <td class="py-1 pr-4 text-gray-700">{{ r.label }}</td>
          <td class="py-1 pr-4 text-right tabular-nums text-gray-500">{{ r.portion }}%</td>
          <td class="py-1 pr-4 text-gray-700">{{ formatDate(r.dueDate) }}</td>
          <td class="py-1 text-right tabular-nums text-gray-900">{{ formatCurrency(r.amount, currency) }}</td>
        </tr>
      </tbody>
    </table>
    <p v-if="discount" class="mt-1 text-xs text-green-700" data-testid="payment-terms-discount">
      Early payment: {{ discount.pct }}% ({{ formatCurrency(discount.amount, currency) }}) off if paid in full by
      {{ formatDate(discount.until) }}<template v-if="discount.creditNote">; a GST credit note is issued for it</template>.
    </p>
    <p v-if="interest" class="mt-1 text-xs text-amber-700" data-testid="payment-terms-interest">
      Late payment: interest at {{ interest.rate }}% a year on the amount overdue<template v-if="interest.grace">,
      from {{ interest.grace }} days after the due date</template><template v-else> after the due date</template>.
    </p>
    <p v-if="rows.length && Math.abs(portionSum - 100) > 0.001" class="mt-1 text-xs text-amber-600">
      ⚠ Installments add up to {{ portionSum }}%, not 100% — check the template.
    </p>
  </div>
</template>
