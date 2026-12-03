<script setup lang="ts">
// Platform admin: check a practice's professional numbers before it appears in the CA list
// (docs/CA_CS_ADVISOR_CONSENT_PLAN.md §6.1). The check is manual, against the institutes'
// own public member lookups; nothing here calls ICAI or ICSI.
//
// Phase 4: reports from businesses ("I was not expecting this request"), and pausing a
// practice. A paused practice is not listed or found and cannot send requests; the access it
// already has is unchanged (each business ends its own).
import { onMounted, ref } from "vue";
import { api } from "@/api/client";
import type { ErrorEnvelope } from "@/types/core";
import type { AbuseReport, AdminPractice } from "@/types/organisation";
import { SERVICE_LABEL, type Service } from "@/types/practice";

const rows = ref<AdminPractice[]>([]);
const reports = ref<AbuseReport[]>([]);
const error = ref("");

async function load(): Promise<void> {
  try {
    const [p, r] = await Promise.all([
      api.get<AdminPractice[]>("/platform/practices"),
      api.get<AbuseReport[]>("/platform/practices/reports"),
    ]);
    rows.value = p.data;
    reports.value = r.data;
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

async function suspend(p: AdminPractice, suspended: boolean): Promise<void> {
  error.value = "";
  const reason = suspended ? prompt(`Why pause ${p.display_name}? (kept on record)`) : null;
  if (suspended && !reason) return;
  try {
    await api.post(`/platform/practices/${p.company_id}/suspend`, { suspended, reason });
    await load();
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not update";
  }
}

async function resolve(r: AbuseReport, action: "dismiss" | "suspend"): Promise<void> {
  error.value = "";
  const note = prompt(action === "suspend" ? `Pause ${r.firm_name}? Reason (kept on record):` : "Note (optional):");
  if (note === null || (action === "suspend" && !note.trim())) return;
  try {
    await api.post(`/platform/practices/reports/${r.id}/resolve`, { action, note });
    await load();
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not update";
  }
}

const day = (iso: string) => new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });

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

    <section v-if="reports.length" class="mt-6" data-testid="abuse-reports">
      <h2 class="mb-2 text-sm font-semibold uppercase tracking-wide text-gray-500">Reports from businesses</h2>
      <div class="overflow-hidden rounded-xl border border-gray-200 bg-white">
        <div v-for="r in reports" :key="r.id" class="flex flex-wrap items-start justify-between gap-3 border-b border-gray-100 p-4 last:border-0"
             :data-testid="`report-${r.firm_name}`">
          <div class="text-sm">
            <div class="font-medium text-gray-900">{{ r.firm_name }}</div>
            <div class="text-xs text-gray-500">
              {{ day(r.created) }} · reported by {{ r.reporter }}<template v-if="r.request_reference"> · {{ r.request_reference }}</template>
            </div>
            <p v-if="r.reason" class="mt-1 italic text-gray-700">"{{ r.reason }}"</p>
            <p v-if="r.resolution" class="mt-1 text-xs" :class="r.resolution === 'suspended' ? 'text-red-700' : 'text-gray-500'">
              {{ r.resolution === "suspended" ? "Practice paused" : "Dismissed" }} {{ r.resolved_at ? day(r.resolved_at) : "" }}
              <template v-if="r.resolution_note"> · {{ r.resolution_note }}</template>
            </p>
          </div>
          <div v-if="!r.resolution" class="flex gap-3">
            <button class="text-sm text-gray-600 hover:underline" :data-testid="`dismiss-${r.firm_name}`" @click="resolve(r, 'dismiss')">Dismiss</button>
            <button class="rounded-md bg-red-600 px-3 py-1.5 text-sm font-medium text-white" :data-testid="`pause-${r.firm_name}`"
                    @click="resolve(r, 'suspend')">Pause the practice</button>
          </div>
        </div>
      </div>
    </section>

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
              <div v-if="p.suspended" class="font-medium text-red-700" :title="p.suspended_reason ?? ''">Paused</div>
              <div v-if="p.open_reports" class="text-red-700">{{ p.open_reports }} open report{{ p.open_reports === 1 ? "" : "s" }}</div>
            </td>
            <td class="whitespace-nowrap px-4 py-3 text-right">
              <button v-if="!p.verified" class="btn-primary" :data-testid="`verify-${p.display_name}`" @click="verify(p, true)">Mark checked</button>
              <button v-else class="text-sm text-red-600 hover:underline" @click="verify(p, false)">Remove check</button>
              <div class="mt-2">
                <button v-if="!p.suspended" class="text-xs text-gray-600 hover:underline" :data-testid="`suspend-${p.display_name}`"
                        @click="suspend(p, true)">Pause</button>
                <button v-else class="text-xs text-primary hover:underline" :data-testid="`unsuspend-${p.display_name}`"
                        @click="suspend(p, false)">Lift the pause</button>
              </div>
            </td>
          </tr>
          <tr v-if="!rows.length"><td colspan="4" class="px-4 py-6 text-center text-gray-500">No practice profiles yet.</td></tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
