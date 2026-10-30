<script setup lang="ts">
// What a practice's client sees when they open their link.
//
// This exists to answer one question without a phone call: "where do we stand?"
// So the first thing on the page is whether anything is late, said plainly, and
// the numbers are the same ones the firm sees on its own calendar. A portal that
// softened them would leave the firm trusting a screen that lies to their client.
//
// No login, no navigation, no way to change anything. The reader is probably on a
// phone, has never seen this product, and is not going to explore.
import { computed, ref } from "vue";
import { useRoute } from "vue-router";
import { api } from "@/api/client";
import PortalShell from "./PortalShell.vue";

interface Obligation {
  title: string;
  form_code: string | null;
  fy: string;
  due_on: string;
  status: string;
  is_overdue: boolean;
}
interface Filing {
  form_code: string;
  fy: string | null;
  srn: string | null;
  filed_on: string | null;
}
interface Officer {
  name: string;
  din: string | null;
  designation: string | null;
  appointed_on: string | null;
}
interface Overview {
  entity_name: string;
  registration_no: string | null;
  viewer_name: string;
  upcoming: Obligation[];
  overdue_count: number;
  recent_filings: Filing[];
  officers: Officer[];
  document_count: number;
}
interface ClientDocument {
  id: string;
  title: string;
  document_type: string | null;
  document_date: string | null;
  version: number;
}

const route = useRoute();
const token = route.params.token as string;

const overview = ref<Overview | null>(null);
const documents = ref<ClientDocument[]>([]);
const loading = ref(true);
const error = ref<string | null>(null);
const tab = ref<"position" | "documents" | "officers">("position");

const headline = computed(() => {
  if (!overview.value) return "";
  const n = overview.value.overdue_count;
  if (n === 0) return "Nothing is overdue.";
  return n === 1 ? "1 filing is overdue." : `${n} filings are overdue.`;
});

function pretty(iso: string | null): string {
  if (!iso) return "—";
  const [y, m, d] = iso.slice(0, 10).split("-");
  const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  return `${Number(d)} ${months[Number(m) - 1]} ${y}`;
}

async function load(): Promise<void> {
  try {
    overview.value = (await api.get<Overview>(`/portal/v/${token}`)).data;
    documents.value = (await api.get<ClientDocument[]>(`/portal/v/${token}/documents`)).data;
  } catch (e) {
    error.value =
      (e as { response?: { data?: { detail?: string } } }).response?.data?.detail ??
      "This link is not valid.";
  } finally {
    loading.value = false;
  }
}

async function download(doc: ClientDocument): Promise<void> {
  // Fetched rather than linked: the same reason as everywhere else in this app —
  // a raw navigation would not carry what the API needs, and here the token is in
  // the path, so a plain href would also put it in the browser history of whatever
  // machine they are on.
  const resp = await api.get<Blob>(`/portal/v/${token}/documents/${doc.id}?fmt=pdf`, {
    responseType: "blob",
  });
  const url = URL.createObjectURL(resp.data);
  const link = document.createElement("a");
  link.href = url;
  link.download = `${doc.title}.pdf`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

void load();
</script>

<template>
  <PortalShell
    :entity-name="overview?.entity_name"
    heading="Your compliance position"
    :loading="loading"
    :error="error"
  >
    <template v-if="overview">
      <div
        class="mb-4 rounded-lg p-4 shadow-sm"
        :class="overview.overdue_count ? 'bg-red-50 ring-1 ring-red-200' : 'bg-green-50 ring-1 ring-green-200'"
      >
        <p
          class="text-lg font-semibold"
          :class="overview.overdue_count ? 'text-red-800' : 'text-green-800'"
        >
          {{ headline }}
        </p>
        <p class="mt-1 text-sm text-gray-600">
          Prepared for {{ overview.viewer_name }}.
          <span v-if="overview.registration_no">CIN {{ overview.registration_no }}.</span>
        </p>
      </div>

      <div class="mb-4 flex gap-1 rounded-lg bg-white p-1 shadow-sm">
        <button
          v-for="t in (['position', 'documents', 'officers'] as const)"
          :key="t"
          class="flex-1 rounded px-3 py-2 text-sm capitalize"
          :class="tab === t ? 'bg-gray-900 text-white' : 'text-gray-600 hover:bg-gray-100'"
          @click="tab = t"
        >
          {{ t === "position" ? "What's due" : t }}
        </button>
      </div>

      <!-- What's due -->
      <section v-if="tab === 'position'" class="space-y-4">
        <div class="rounded-lg bg-white p-4 shadow-sm">
          <h2 class="mb-2 text-sm font-semibold text-gray-900">Coming up</h2>
          <p v-if="!overview.upcoming.length" class="text-sm text-gray-500">
            Nothing is outstanding in the next four months.
          </p>
          <ul v-else class="divide-y divide-gray-100">
            <li
              v-for="(o, i) in overview.upcoming"
              :key="i"
              class="flex items-baseline justify-between gap-3 py-2"
            >
              <span>
                <span class="text-sm text-gray-900">{{ o.title }}</span>
                <span v-if="o.form_code" class="ml-1 text-xs text-gray-500">{{ o.form_code }}</span>
                <span class="block text-xs text-gray-500">{{ o.fy }}</span>
              </span>
              <span
                class="whitespace-nowrap text-sm"
                :class="o.is_overdue ? 'font-semibold text-red-700' : 'text-gray-600'"
              >
                {{ pretty(o.due_on) }}
                <span v-if="o.is_overdue" class="block text-xs">overdue</span>
              </span>
            </li>
          </ul>
        </div>

        <div v-if="overview.recent_filings.length" class="rounded-lg bg-white p-4 shadow-sm">
          <h2 class="mb-2 text-sm font-semibold text-gray-900">Recently filed</h2>
          <ul class="divide-y divide-gray-100">
            <li
              v-for="(f, i) in overview.recent_filings"
              :key="i"
              class="flex items-baseline justify-between gap-3 py-2 text-sm"
            >
              <span class="text-gray-900">
                {{ f.form_code }}
                <span v-if="f.fy" class="text-xs text-gray-500">{{ f.fy }}</span>
                <!-- The SRN is the receipt. It is the thing a client is asked for
                     by a bank or a buyer, so it belongs on the page. -->
                <span v-if="f.srn" class="block text-xs text-gray-500">SRN {{ f.srn }}</span>
              </span>
              <span class="whitespace-nowrap text-gray-600">{{ pretty(f.filed_on) }}</span>
            </li>
          </ul>
        </div>
      </section>

      <!-- Documents -->
      <section v-else-if="tab === 'documents'" class="rounded-lg bg-white p-4 shadow-sm">
        <p v-if="!documents.length" class="text-sm text-gray-500">
          Nothing has been issued for you yet.
        </p>
        <ul v-else class="divide-y divide-gray-100">
          <li
            v-for="d in documents"
            :key="d.id"
            class="flex items-center justify-between gap-3 py-2"
          >
            <span>
              <span class="text-sm text-gray-900">{{ d.title }}</span>
              <span class="block text-xs text-gray-500">{{ pretty(d.document_date) }}</span>
            </span>
            <button
              class="whitespace-nowrap rounded border border-gray-300 px-3 py-1.5 text-sm text-gray-700 hover:bg-gray-50"
              @click="download(d)"
            >
              Download
            </button>
          </li>
        </ul>
      </section>

      <!-- Officers -->
      <section v-else class="rounded-lg bg-white p-4 shadow-sm">
        <p v-if="!overview.officers.length" class="text-sm text-gray-500">
          No directors are on record.
        </p>
        <ul v-else class="divide-y divide-gray-100">
          <li v-for="(o, i) in overview.officers" :key="i" class="py-2">
            <p class="text-sm text-gray-900">{{ o.name }}</p>
            <p class="text-xs text-gray-500">
              {{ o.designation ?? "Director" }}
              <span v-if="o.din"> · DIN {{ o.din }}</span>
              <span v-if="o.appointed_on"> · since {{ pretty(o.appointed_on) }}</span>
            </p>
          </li>
        </ul>
      </section>

      <p class="mt-5 text-center text-xs text-gray-500">
        This page is read-only. If something here looks wrong, speak to your Company
        Secretary — corrections are made in the register, not here.
      </p>
    </template>
  </PortalShell>
</template>
