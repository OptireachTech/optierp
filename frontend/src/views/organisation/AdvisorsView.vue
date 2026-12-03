<script setup lang="ts">
// A business's advisors: the CA / CS practices with access to its records.
// A practice asks by email; the owner answers through the consent link in that email
// (docs/CA_CS_ADVISOR_CONSENT_PLAN.md §6.3). Requests waiting for an answer are listed
// here too, so a careful owner never has to trust a link: "Email me the link again"
// sends a fresh one to their own address. Access can be ended at any time.
import { computed, onMounted, ref } from "vue";
import { api, downloadFile } from "@/api/client";
import AppointAdvisorWizard from "@/components/organisation/AppointAdvisorWizard.vue";
import { useOrganisationStore } from "@/stores/organisation";
import type { ErrorEnvelope } from "@/types/core";
import type { Advisor, Appointment, PendingAdvisorRequest } from "@/types/organisation";
import { SERVICE_LABEL, type Service } from "@/types/practice";

const org = useOrganisationStore();
const isOwner = computed(() => org.isAdmin);
const advisors = ref<Advisor[]>([]);
const pending = ref<PendingAdvisorRequest[]>([]);
const requests = ref<Appointment[]>([]);
const appointing = ref(false);

function stageLabel(r: Appointment): { text: string; cls: string } {
  if (r.status === "pending" && r.stage === "awaiting_consent") return { text: "Waiting for an owner's consent", cls: "bg-amber-100 text-amber-800" };
  if (r.status === "pending" && r.stage === "awaiting_firm")
    return { text: r.firm_invited ? `Invited; waiting for ${r.firm_name} to join and accept` : `Waiting for ${r.firm_name} to accept`, cls: "bg-blue-100 text-blue-800" };
  return ({
    redeemed: { text: "Accepted: access is live", cls: "bg-green-100 text-green-800" },
    refused: { text: "Not approved by an owner", cls: "bg-red-100 text-red-700" },
    declined: { text: `Declined by ${r.firm_name}`, cls: "bg-red-100 text-red-700" },
    withdrawn: { text: "Withdrawn", cls: "bg-gray-100 text-gray-600" },
    expired: { text: "Expired", cls: "bg-gray-100 text-gray-600" },
  } as Record<string, { text: string; cls: string }>)[r.status] ?? { text: r.status, cls: "bg-gray-100 text-gray-600" };
}
const error = ref("");
const notice = ref("");

const SCOPE: Record<string, string> = {
  accounting: "Accounting, GST, TDS and income tax",
  secretarial: "Secretarial compliance",
  both: "Accounting and secretarial",
};

function services(a: Advisor): string {
  if (!a.services_recorded) return SCOPE[a.scope] ?? a.scope;
  return a.services.map((s) => SERVICE_LABEL[s as Service] ?? s).join(", ");
}

function shortDate(iso: string | null): string {
  return iso ? new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "";
}

async function load(): Promise<void> {
  try {
    const [a, p, r] = await Promise.all([
      api.get<Advisor[]>("/organisation/advisors"),
      api.get<PendingAdvisorRequest[]>("/organisation/advisors/pending"),
      api.get<Appointment[]>("/organisation/advisors/appointments"),
    ]);
    advisors.value = a.data;
    pending.value = p.data;
    requests.value = r.data;
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not load advisors";
  }
}

async function resend(p: PendingAdvisorRequest): Promise<void> {
  error.value = "";
  notice.value = "";
  try {
    const sent = (await api.post<{ sent: boolean }>(`/organisation/advisors/pending/${p.id}/resend`)).data.sent;
    notice.value = sent
      ? "We have emailed you a fresh link. Earlier links for this request no longer work."
      : "The email could not be sent just now. Please try again in a few minutes.";
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not send the link";
  }
}

async function resendRequest(r: Appointment): Promise<void> {
  error.value = "";
  notice.value = "";
  try {
    await api.post(`/organisation/advisors/appointments/${r.id}/resend`);
    notice.value = "The consent letter was emailed to the owners again. Earlier links no longer work.";
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not send it again";
  }
}

async function withdrawRequest(r: Appointment): Promise<void> {
  if (!confirm(`Withdraw the request to ${r.firm_name}? Nothing has been shared yet.`)) return;
  error.value = "";
  try {
    await api.post(`/organisation/advisors/appointments/${r.id}/withdraw`);
    await load();
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not withdraw the request";
  }
}

async function certificate(a: Advisor): Promise<void> {
  error.value = "";
  try {
    await downloadFile(`/organisation/advisors/${a.engagement_id}/consent.pdf`, `consent-${a.consent_reference}.pdf`);
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "The certificate could not be produced";
  }
}

async function end(a: Advisor): Promise<void> {
  if (!confirm(`End ${a.firm_name}'s access? They will no longer be able to open your records.`)) return;
  try {
    advisors.value = (
      await api.post<Advisor[]>(`/organisation/advisors/${a.engagement_id}/end`, { reason: "Ended by the business" })
    ).data;
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not end access";
  }
}

onMounted(async () => {
  await org.load();
  await load();
});
</script>

<template>
  <div class="mx-auto max-w-4xl">
    <div class="flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 class="text-2xl font-semibold text-gray-900">Advisors</h1>
        <p class="mt-1 text-sm text-gray-500">
          Your CA or CS practice can work in your records here, with the access you approve. You can end it at any time,
          and you can see everything they do.
        </p>
      </div>
      <button class="btn-primary" data-testid="appoint-advisor" @click="appointing = true">Appoint an advisor</button>
    </div>
    <AppointAdvisorWizard v-if="appointing" @close="appointing = false" @done="load" />

    <p v-if="notice" class="mt-4 rounded-md bg-green-50 p-3 text-sm text-green-800">{{ notice }}</p>
    <p v-if="error" class="mt-4 rounded-md bg-red-50 p-3 text-sm text-red-700">{{ error }}</p>

    <section class="mt-6" data-testid="pending-advisors">
      <h2 class="mb-2 text-sm font-semibold uppercase tracking-wide text-gray-500">Waiting for your answer</h2>
      <p v-if="pending.length === 0" class="rounded-xl border border-dashed border-gray-300 bg-white p-5 text-sm text-gray-500">
        No practice is asking for access. When your CA or CS asks, we email you a formal request with a link to review
        it and give or refuse consent.
      </p>
      <div v-for="p in pending" :key="p.id" class="mb-3 rounded-xl border border-amber-200 bg-amber-50 p-5"
           :data-testid="`pending-${p.firm_name}`">
        <div class="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div class="font-semibold text-gray-900">{{ p.firm_name }}</div>
            <div class="text-xs text-gray-600">{{ p.firm_kind }} · {{ p.services.join(", ") }}</div>
            <div class="mt-1 text-xs text-gray-500">
              Sent {{ shortDate(p.sent_at) }} · open until {{ shortDate(p.expires_at) }} · {{ p.reference }}
            </div>
          </div>
          <button class="rounded-md border border-gray-300 bg-white px-3 py-1.5 text-sm hover:bg-gray-50"
                  :data-testid="`resend-${p.firm_name}`" @click="resend(p)">Email me the link again</button>
        </div>
        <p class="mt-3 text-sm text-gray-700">
          Open the email from OptiERP to review exactly what they would be able to do, and give or refuse consent.
          Nothing is shared until you consent.
        </p>
      </div>
    </section>

    <section v-if="requests.length" class="mt-6" data-testid="your-requests">
      <h2 class="mb-2 text-sm font-semibold uppercase tracking-wide text-gray-500">Your requests</h2>
      <div class="overflow-hidden rounded-xl border border-gray-200 bg-white">
        <div v-for="r in requests" :key="r.id" class="flex flex-wrap items-start justify-between gap-3 border-b border-gray-100 p-4 last:border-0"
             :data-testid="`request-${r.firm_name}`">
          <div>
            <div class="font-medium text-gray-900">{{ r.firm_name }} <span class="text-xs font-normal text-gray-500">· {{ r.firm_kind }}</span></div>
            <div class="text-xs text-gray-500">
              {{ r.services.map((s) => SERVICE_LABEL[s as Service] ?? s).join(", ") }} · {{ r.reference }}
              <template v-if="r.requested_by"> · set up by {{ r.requested_by }}</template> · {{ shortDate(r.sent_at) }}
            </div>
            <span class="mt-1 inline-block rounded-full px-2 py-0.5 text-xs font-medium" :class="stageLabel(r).cls">{{ stageLabel(r).text }}</span>
            <div v-if="r.decided_reason" class="mt-1 text-xs italic text-gray-500">"{{ r.decided_reason }}"</div>
          </div>
          <div v-if="r.status === 'pending'" class="flex gap-3">
            <button v-if="r.stage === 'awaiting_consent'" class="text-sm text-primary hover:underline" @click="resendRequest(r)">Email the owners again</button>
            <button class="text-sm text-red-600 hover:underline" @click="withdrawRequest(r)">Withdraw</button>
          </div>
        </div>
      </div>
    </section>

    <section class="mt-6">
      <h2 class="mb-2 text-sm font-semibold uppercase tracking-wide text-gray-500">Connected</h2>
      <p v-if="advisors.length === 0" class="rounded-xl border border-dashed border-gray-300 bg-white p-6 text-center text-sm text-gray-500">
        No practice has access to your records.
      </p>
      <div v-for="a in advisors" :key="a.engagement_id" class="mb-3 rounded-xl border border-gray-200 bg-white p-5"
           :data-testid="`advisor-${a.firm_name}`">
        <div class="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div class="font-semibold text-gray-900">{{ a.firm_name }}</div>
            <div class="text-xs text-gray-500">
              {{ services(a) }} · {{ a.status }}<template v-if="a.since"> · since {{ shortDate(a.since) }}</template>
            </div>
          </div>
          <div class="flex gap-4">
            <button v-if="a.consent_reference" class="text-sm text-primary hover:underline"
                    data-testid="consent-certificate" @click="certificate(a)">Certificate of consent</button>
            <button v-if="isOwner" class="text-sm text-red-600 hover:underline" @click="end(a)">End access</button>
          </div>
        </div>
        <ul class="mt-2 list-disc pl-5 text-sm text-gray-700">
          <li v-for="(line, i) in a.summary" :key="i">{{ line }}</li>
        </ul>
        <div class="mt-3 text-xs text-gray-500">
          People from {{ a.firm_name }} with access: {{ a.people.length ? a.people.join(", ") : "none yet" }}
          <template v-if="a.consent_reference"> · consent {{ a.consent_reference }}</template>
        </div>
      </div>
    </section>
  </div>
</template>
