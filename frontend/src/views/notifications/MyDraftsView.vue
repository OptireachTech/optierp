<script setup lang="ts">
// Drafts waiting for me to submit (GET /me/pending). The "drafts waiting" reminder opens this page.
import { onMounted, ref } from "vue";
import { api } from "@/api/client";
import { errorText } from "@/api/reminders";

interface PendingItem {
  doctype: string;
  id: string;
  number: string | null;
  party_name: string | null;
  amount: string | number | null;
  posting_date: string | null;
  created_at: string;
  created_by_name: string | null;
  path: string;
}

const items = ref<PendingItem[]>([]);
const total = ref(0);
const byDoctype = ref<Record<string, number>>({});
const doctype = ref("");
const page = ref(1);
const loading = ref(false);
const error = ref<string | null>(null);
const PAGE_SIZE = 50;

async function load(): Promise<void> {
  loading.value = true;
  error.value = null;
  try {
    const params: Record<string, unknown> = { page: page.value, page_size: PAGE_SIZE };
    if (doctype.value) params.doctype = doctype.value;
    const res = (await api.get("/me/pending", { params })).data;
    items.value = res.items;
    total.value = res.total;
    if (!doctype.value) byDoctype.value = res.by_doctype;
  } catch (e) {
    error.value = errorText(e);
  } finally {
    loading.value = false;
  }
}

function pick(d: string): void {
  doctype.value = d;
  page.value = 1;
  void load();
}

function money(v: string | number | null): string {
  if (v === null || v === undefined) return "";
  return Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

onMounted(load);
</script>

<template>
  <div class="max-w-5xl">
    <h1 class="text-xl font-semibold text-gray-900">My drafts</h1>
    <p class="mb-4 text-sm text-gray-500">Drafts you may submit, newest first. Open one to check it and submit it.</p>

    <p v-if="error" class="mb-3 rounded border border-red-200 bg-red-50 p-3 text-sm text-red-800">{{ error }}</p>

    <div class="mb-3 flex flex-wrap gap-1 text-sm">
      <button class="rounded-full border px-3 py-0.5" :class="!doctype ? 'border-gray-800 bg-gray-800 text-white' : 'border-gray-300 text-gray-600'" @click="pick('')">
        All
      </button>
      <button
        v-for="(n, d) in byDoctype"
        :key="d"
        class="rounded-full border px-3 py-0.5"
        :class="doctype === d ? 'border-gray-800 bg-gray-800 text-white' : 'border-gray-300 text-gray-600'"
        @click="pick(String(d))"
      >{{ d }} · {{ n }}</button>
    </div>

    <p v-if="!loading && !items.length" class="rounded-lg border border-gray-200 bg-white p-6 text-center text-sm text-gray-500">
      No drafts are waiting for you.
    </p>
    <div v-else class="overflow-x-auto rounded-lg border border-gray-200 bg-white shadow-sm">
      <table class="w-full text-sm">
        <thead class="bg-gray-50 text-left text-xs text-gray-500">
          <tr>
            <th class="px-3 py-2">Document</th>
            <th class="px-3 py-2">Number</th>
            <th class="px-3 py-2">Party</th>
            <th class="px-3 py-2">Date</th>
            <th class="px-3 py-2 text-right">Amount</th>
            <th class="px-3 py-2">Made by</th>
          </tr>
        </thead>
        <tbody class="divide-y divide-gray-100">
          <tr v-for="d in items" :key="d.doctype + d.id" class="hover:bg-gray-50">
            <td class="px-3 py-1.5">{{ d.doctype }}</td>
            <td class="px-3 py-1.5">
              <RouterLink :to="`${d.path}/${d.id}`" class="text-primary hover:underline">{{ d.number || "Draft" }}</RouterLink>
            </td>
            <td class="px-3 py-1.5">{{ d.party_name }}</td>
            <td class="whitespace-nowrap px-3 py-1.5">{{ d.posting_date }}</td>
            <td class="px-3 py-1.5 text-right tabular-nums">{{ money(d.amount) }}</td>
            <td class="px-3 py-1.5 text-gray-500">{{ d.created_by_name }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <div v-if="total > PAGE_SIZE" class="mt-2 flex items-center gap-2 text-sm">
      <button class="rounded border border-gray-300 px-2 py-1" :disabled="page === 1" @click="page--; load()">Previous</button>
      <span class="text-xs text-gray-500">Page {{ page }} of {{ Math.ceil(total / PAGE_SIZE) }}</span>
      <button class="rounded border border-gray-300 px-2 py-1" :disabled="page * PAGE_SIZE >= total" @click="page++; load()">Next</button>
    </div>
  </div>
</template>
