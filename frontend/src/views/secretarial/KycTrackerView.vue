<script setup lang="ts">
// Every serving director once, across the whole practice, with where DIR-3 KYC stands.
// The due date is the one on each company's calendar, so it is whatever the reviewed rule says.
import { onMounted, ref } from "vue";
import { api } from "@/api/client";
import type { ErrorEnvelope } from "@/types/core";

interface Row {
  person_id: string;
  name: string;
  din: string | null;
  email: string | null;
  kyc_status: string;
  kyc_verified_on: string | null;
  companies: string[];
  next_due: string | null;
  days_since_verified: number | null;
  overdue: boolean;
}

const rows = ref<Row[]>([]);
const status = ref("");
const search = ref("");
const loading = ref(false);
const busy = ref("");
const error = ref<ErrorEnvelope | null>(null);

const TONE: Record<string, string> = {
  pending: "bg-amber-100 text-amber-800",
  submitted: "bg-blue-100 text-blue-800",
  verified: "bg-green-100 text-green-800",
  expired: "bg-red-100 text-red-800",
};

async function load(): Promise<void> {
  loading.value = true;
  error.value = null;
  try {
    rows.value = (
      await api.get<Row[]>("/secretarial/kyc-tracker", {
        params: { status: status.value || undefined, search: search.value || undefined },
      })
    ).data;
  } catch (e) {
    error.value = (e as { response?: { data: ErrorEnvelope } }).response?.data ?? (e as ErrorEnvelope);
  } finally {
    loading.value = false;
  }
}

async function mark(row: Row, kyc_status: string): Promise<void> {
  busy.value = row.person_id;
  try {
    await api.patch(`/secretarial/persons/${row.person_id}`, {
      kyc_status,
      kyc_verified_on: kyc_status === "verified" ? new Date().toISOString().slice(0, 10) : null,
    });
    await load();
  } catch (e) {
    error.value = (e as { response?: { data: ErrorEnvelope } }).response?.data ?? (e as ErrorEnvelope);
  } finally {
    busy.value = "";
  }
}

onMounted(load);
</script>

<template>
  <div class="max-w-6xl">
    <div class="mb-4">
      <h1 class="text-xl font-semibold text-gray-900">Director KYC</h1>
      <p class="max-w-3xl text-sm text-gray-500">
        Every serving director once, with the companies they sit on and what is recorded for DIR-3 KYC.
        Mark a director verified when the KYC is done; the due date comes from the calendar.
      </p>
    </div>
    <div class="mb-3 flex flex-wrap items-end gap-2">
      <div>
        <label class="block text-xs text-gray-500">Status</label>
        <select v-model="status" class="rounded border border-gray-300 px-2 py-1.5 text-sm" @change="load">
          <option value="">All</option>
          <option v-for="s in Object.keys(TONE)" :key="s" :value="s">{{ s }}</option>
        </select>
      </div>
      <div>
        <label class="block text-xs text-gray-500">Search name, DIN, email or company</label>
        <input v-model="search" class="w-72 rounded border border-gray-300 px-2 py-1.5 text-sm" @keyup.enter="load" />
      </div>
      <button class="rounded bg-gray-800 px-3 py-1.5 text-sm text-white hover:bg-gray-700" @click="load">Search</button>
    </div>
    <p v-if="error" class="mb-3 rounded border border-red-200 bg-red-50 p-3 text-sm text-red-800">{{ error.detail }}</p>
    <p v-if="loading" class="text-sm text-gray-500">Loading…</p>
    <div v-else class="overflow-x-auto rounded-lg border border-gray-200 bg-white shadow-sm">
      <table class="w-full text-sm">
        <thead class="bg-gray-50 text-left text-xs text-gray-500">
          <tr><th class="px-3 py-2">Director</th><th>DIN</th><th>Sits on</th><th>KYC</th><th>Last verified</th><th>Next due</th><th></th></tr>
        </thead>
        <tbody class="divide-y divide-gray-100">
          <tr v-for="r in rows" :key="r.person_id">
            <td class="px-3 py-2"><p class="font-medium text-gray-900">{{ r.name }}</p><p class="text-xs text-gray-400">{{ r.email }}</p></td>
            <td>{{ r.din ?? "—" }}</td>
            <td class="text-xs text-gray-600">{{ r.companies.join(", ") }}</td>
            <td><span class="rounded px-1.5 py-0.5 text-xs" :class="TONE[r.kyc_status]">{{ r.kyc_status }}</span></td>
            <td class="text-xs text-gray-500">{{ r.kyc_verified_on ?? "—" }}<span v-if="r.days_since_verified !== null"> ({{ r.days_since_verified }}d ago)</span></td>
            <td class="text-xs" :class="r.overdue ? 'font-medium text-red-700' : 'text-gray-500'">{{ r.next_due ?? "—" }}<span v-if="r.overdue"> overdue</span></td>
            <td class="whitespace-nowrap px-3 text-right text-xs">
              <button v-if="r.kyc_status !== 'verified'" class="text-blue-600 hover:underline" :disabled="busy === r.person_id" @click="mark(r, 'verified')">Mark verified</button>
              <button v-else class="text-gray-500 hover:underline" :disabled="busy === r.person_id" @click="mark(r, 'pending')">Reopen</button>
            </td>
          </tr>
        </tbody>
      </table>
      <p v-if="!rows.length" class="p-4 text-center text-sm text-gray-400">No directors match.</p>
    </div>
  </div>
</template>
