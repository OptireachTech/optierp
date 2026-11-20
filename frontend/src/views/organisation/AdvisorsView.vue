<script setup lang="ts">
// A business's advisors: the CA / CS practices with access to its records. A practice
// gives the business a connection code; the business previews exactly what it allows,
// accepts it here, and can end the access at any time.
import { onMounted, ref } from "vue";
import { api } from "@/api/client";
import type { ErrorEnvelope } from "@/types/core";
import type { Advisor, AdvisorPreview } from "@/types/organisation";

const advisors = ref<Advisor[]>([]);
const code = ref("");
const preview = ref<AdvisorPreview | null>(null);
const busy = ref(false);
const error = ref("");
const done = ref("");

const SCOPE: Record<string, string> = {
  accounting: "Accounting, GST, TDS and income tax",
  secretarial: "Secretarial compliance",
  both: "Accounting and secretarial",
};

async function load(): Promise<void> {
  try {
    advisors.value = (await api.get<Advisor[]>("/organisation/advisors")).data;
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not load advisors";
  }
}

async function check(): Promise<void> {
  busy.value = true;
  error.value = "";
  done.value = "";
  try {
    preview.value = (await api.post<AdvisorPreview>("/organisation/advisors/preview", { code: code.value.trim() })).data;
  } catch (e) {
    preview.value = null;
    error.value = (e as ErrorEnvelope).detail ?? "That code is not valid";
  } finally {
    busy.value = false;
  }
}

async function accept(): Promise<void> {
  busy.value = true;
  error.value = "";
  try {
    advisors.value = (await api.post<Advisor[]>("/organisation/advisors/accept", { code: code.value.trim() })).data;
    done.value = `${preview.value?.firm_name ?? "The practice"} is now connected.`;
    preview.value = null;
    code.value = "";
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not accept the code";
  } finally {
    busy.value = false;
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

onMounted(load);
</script>

<template>
  <div class="mx-auto max-w-4xl">
    <h1 class="text-2xl font-semibold text-gray-900">Advisors</h1>
    <p class="mt-1 text-sm text-gray-500">
      Your CA or CS practice can work in your records here, with the access you approve. You can end it at any time,
      and you can see everything they do.
    </p>

    <section class="mt-6 rounded-xl border border-gray-200 bg-white p-5">
      <h2 class="text-sm font-semibold text-gray-900">Connect a practice</h2>
      <p class="mt-1 text-xs text-gray-500">Ask your CA or CS for their connection code (it looks like ABCD-EFGH-JKLM).</p>
      <div class="mt-3 flex flex-wrap gap-2">
        <input v-model="code" placeholder="Connection code" class="form-input max-w-xs font-mono uppercase"
               data-testid="connection-code" @keyup.enter="check" />
        <button class="rounded-md border border-gray-300 px-4 py-2 text-sm hover:bg-gray-50" :disabled="!code || busy"
                data-testid="check-code" @click="check">Check code</button>
      </div>
      <div v-if="preview" class="mt-4 rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm" data-testid="code-preview">
        <div class="font-semibold text-gray-900">{{ preview.firm_name }} is asking for: {{ SCOPE[preview.scope] ?? preview.scope }}</div>
        <p v-if="preview.message" class="mt-1 italic text-gray-700">"{{ preview.message }}"</p>
        <ul class="mt-2 list-disc pl-5 text-gray-700">
          <li v-for="(line, i) in preview.summary" :key="i">{{ line }}</li>
        </ul>
        <div class="mt-3 flex gap-2">
          <button class="btn-primary" :disabled="busy" data-testid="accept-code" @click="accept">Give access</button>
          <button class="rounded-md px-4 py-2 text-sm text-gray-700 hover:bg-white" @click="preview = null">Not now</button>
        </div>
      </div>
      <p v-if="done" class="mt-3 rounded-md bg-green-50 p-3 text-sm text-green-800">{{ done }}</p>
      <p v-if="error" class="mt-3 rounded-md bg-red-50 p-3 text-sm text-red-700">{{ error }}</p>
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
            <div class="text-xs text-gray-500">{{ SCOPE[a.scope] ?? a.scope }} · {{ a.status }}</div>
          </div>
          <button class="text-sm text-red-600 hover:underline" @click="end(a)">End access</button>
        </div>
        <ul class="mt-2 list-disc pl-5 text-sm text-gray-700">
          <li v-for="(line, i) in a.summary" :key="i">{{ line }}</li>
        </ul>
        <div class="mt-3 text-xs text-gray-500">
          People from {{ a.firm_name }} with access: {{ a.people.length ? a.people.join(", ") : "none yet" }}
        </div>
      </div>
    </section>
  </div>
</template>
