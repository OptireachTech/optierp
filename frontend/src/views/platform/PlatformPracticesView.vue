<script setup lang="ts">
// Platform admin: check a practice's professional numbers before it appears in the CA list
// (docs/CA_CS_ADVISOR_CONSENT_PLAN.md §6.1). The check is manual, against the institutes'
// own public member lookups; nothing here calls ICAI or ICSI.
import { onMounted, ref } from "vue";
import { api } from "@/api/client";
import type { ErrorEnvelope } from "@/types/core";
import type { AdminPractice } from "@/types/organisation";
import { SERVICE_LABEL, type Service } from "@/types/practice";

const rows = ref<AdminPractice[]>([]);
const error = ref("");

async function load(): Promise<void> {
  try {
    rows.value = (await api.get<AdminPractice[]>("/platform/practices")).data;
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not load practices";
  }
}

async function verify(p: AdminPractice, verified: boolean): Promise<void> {
  error.value = "";
  try {
    await api.post(`/platform/practices/${p.company_id}/verify`, { verified });
    await load();
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not update";
  }
}

onMounted(load);
</script>

<template>
  <div class="mx-auto max-w-5xl">
    <h1 class="text-2xl font-semibold text-gray-900">Practice verification</h1>
    <p class="mt-1 text-sm text-gray-500">
      A CA practice that opts in appears in businesses' list only after you check its ICAI numbers against ICAI's own
      member and firm lookup. Unchecked practices can still be found by exact number or email, and invited.
    </p>
    <p v-if="error" class="mt-4 rounded-md bg-red-50 p-3 text-sm text-red-700">{{ error }}</p>
    <div class="mt-6 overflow-hidden rounded-xl border border-gray-200 bg-white">
      <table class="min-w-full divide-y divide-gray-200 text-sm">
        <thead class="bg-gray-50 text-left text-xs font-medium uppercase tracking-wide text-gray-500">
          <tr><th class="px-4 py-2">Practice</th><th class="px-4 py-2">Numbers</th><th class="px-4 py-2">Listing</th><th class="px-4 py-2"></th></tr>
        </thead>
        <tbody class="divide-y divide-gray-100">
          <tr v-for="p in rows" :key="p.company_id" :data-testid="`platform-${p.display_name}`">
            <td class="px-4 py-3">
              <div class="font-medium text-gray-900">{{ p.display_name }}</div>
              <div class="text-xs text-gray-500">{{ p.kind_label }} · {{ [p.city, p.state].filter(Boolean).join(", ") || "no city" }}</div>
              <div class="text-xs text-gray-500">{{ p.partners.join(", ") }}</div>
            </td>
            <td class="px-4 py-3 text-xs text-gray-700">
              <div v-if="p.icai_frn">FRN {{ p.icai_frn }}</div>
              <div v-if="p.icai_membership_no">ICAI M.No. {{ p.icai_membership_no }}</div>
              <div v-if="p.icsi_membership_no">ICSI {{ p.icsi_membership_no }}</div>
              <div v-if="p.icsi_cop_no">COP {{ p.icsi_cop_no }}</div>
              <div class="mt-1 text-gray-500">{{ p.services_offered.map((s) => SERVICE_LABEL[s as Service] ?? s).join(", ") }}</div>
            </td>
            <td class="px-4 py-3 text-xs">
              <div>{{ p.listed ? "Wants to be listed" : p.can_be_listed ? "Not listed" : "Cannot be listed (CS)" }}</div>
              <div :class="p.verified ? 'text-green-700' : 'text-amber-700'">{{ p.verified ? "✓ Checked" : "Not checked" }}</div>
            </td>
            <td class="whitespace-nowrap px-4 py-3 text-right">
              <button v-if="!p.verified" class="btn-primary" :data-testid="`verify-${p.display_name}`" @click="verify(p, true)">Mark checked</button>
              <button v-else class="text-sm text-red-600 hover:underline" @click="verify(p, false)">Remove check</button>
            </td>
          </tr>
          <tr v-if="!rows.length"><td colspan="4" class="px-4 py-6 text-center text-gray-500">No practice profiles yet.</td></tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
