<script setup lang="ts">
// Practice home: set the firm up once, then add clients and track each one's onboarding.
// POC — docs/CA_CS_CLIENT_ONBOARDING_PLAN.md §11.
import { computed, onMounted, reactive, ref } from "vue";
import { useRouter } from "vue-router";
import { usePracticeStore } from "@/stores/practice";
import type { ErrorEnvelope } from "@/types/core";
import {
  CONSTITUTION_LABEL,
  SERVICE_LABEL,
  type Constitution,
  type FirmType,
  type PracticeClientCreate,
  type Service,
} from "@/types/practice";

const store = usePracticeStore();
const router = useRouter();
const loading = ref(true);
const error = ref<string>("");
const search = ref("");

// --- firm setup --------------------------------------------------------------------
const firmType = ref<FirmType>("both");
const firmName = ref("");
const savingFirm = ref(false);

async function saveFirm(): Promise<void> {
  savingFirm.value = true;
  error.value = "";
  try {
    await store.saveFirm(firmType.value, firmName.value || null);
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not save";
  } finally {
    savingFirm.value = false;
  }
}

// --- add client --------------------------------------------------------------------
const showAdd = ref(false);
const creating = ref(false);
const addError = ref("");
const form = reactive<PracticeClientCreate>({
  client_name: "",
  constitution: "company",
  pan: null,
  gstin: null,
  cin: null,
  services: ["books", "gst"],
  source_system: "tally",
  cut_off_date: null,
  notes: null,
});

const SOURCES = [
  { value: "tally", label: "Tally" },
  { value: "busy", label: "Busy" },
  { value: "zoho", label: "Zoho Books" },
  { value: "marg", label: "Marg" },
  { value: "excel", label: "Excel / other" },
  { value: "none", label: "Starting fresh" },
];

const canSecretarial = computed(() => ["company", "llp"].includes(form.constitution));
const canItr = computed(() => form.constitution === "company");

function serviceAllowed(s: Service): boolean {
  if (s === "secretarial") return canSecretarial.value;
  if (s === "itr") return canItr.value;
  return true;
}

function serviceHint(s: Service): string {
  if (s === "secretarial" && !canSecretarial.value) return "Companies and LLPs only";
  if (s === "itr" && !canItr.value) return "Companies (ITR-6) only in this version";
  return "";
}

function onConstitution(c: Constitution): void {
  form.constitution = c;
  form.services = form.services.filter((s) => serviceAllowed(s));
}

function toggleService(s: Service): void {
  if (!serviceAllowed(s)) return;
  form.services = form.services.includes(s) ? form.services.filter((x) => x !== s) : [...form.services, s];
}

function resetForm(): void {
  Object.assign(form, {
    client_name: "", constitution: "company", pan: null, gstin: null, cin: null,
    services: ["books", "gst"], source_system: "tally", cut_off_date: null, notes: null,
  });
  addError.value = "";
}

async function createClient(): Promise<void> {
  creating.value = true;
  addError.value = "";
  try {
    const created = await store.createClient({ ...form });
    showAdd.value = false;
    resetForm();
    void router.push(`/practice/clients/${created.id}`);
  } catch (e) {
    addError.value = (e as ErrorEnvelope).detail ?? "Could not add the client";
  } finally {
    creating.value = false;
  }
}

// --- list ----------------------------------------------------------------------------
const visible = computed(() => {
  const q = search.value.trim().toLowerCase();
  return store.clients.filter((c) => !q || c.client_name.toLowerCase().includes(q));
});

function pct(done: number, total: number): number {
  return total ? Math.round((done / total) * 100) : 0;
}

onMounted(async () => {
  if (store.inClientBooks) return; // see PracticeClientView: the guard handles the switch back
  try {
    const firm = await store.loadFirm();
    firmName.value = firm.firm_name ?? "";
    if (firm.configured) await store.loadClients();
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not load the practice";
  } finally {
    loading.value = false;
  }
});
</script>

<template>
  <div class="mx-auto max-w-6xl">
    <div class="mb-6 flex items-start justify-between gap-4">
      <div>
        <h1 class="text-2xl font-semibold text-gray-900">Practice</h1>
        <p class="mt-1 text-sm text-gray-500">
          Onboard your clients, bring their data across, check it, and test every feature on real books.
        </p>
      </div>
      <button
        v-if="store.firm?.configured"
        class="rounded-md bg-primary px-4 py-2 text-sm font-medium text-white hover:opacity-90"
        data-testid="add-client"
        @click="showAdd = true"
      >
        + Add client
      </button>
    </div>

    <p v-if="error" class="mb-4 rounded-md bg-red-50 p-3 text-sm text-red-700">{{ error }}</p>
    <p v-if="loading" class="text-sm text-gray-500">Loading…</p>

    <!-- Step 0: firm setup -->
    <section v-else-if="!store.firm?.configured" class="rounded-xl border border-gray-200 bg-white p-6 shadow-sm">
      <h2 class="text-lg font-semibold text-gray-900">Set up your practice</h2>
      <p class="mt-1 text-sm text-gray-500">One question, once. You can add clients straight after.</p>
      <div class="mt-5 grid gap-4 sm:grid-cols-3">
        <label
          v-for="opt in [
            { v: 'ca', t: 'Chartered Accountant', d: 'Books, GST, TDS and income tax for clients' },
            { v: 'cs', t: 'Company Secretary', d: 'Meetings, registers and MCA compliance' },
            { v: 'both', t: 'Both', d: 'A combined CA and CS practice' },
          ]"
          :key="opt.v"
          class="cursor-pointer rounded-lg border p-4"
          :class="firmType === opt.v ? 'border-primary bg-primary/5' : 'border-gray-200 hover:border-gray-300'"
        >
          <input v-model="firmType" type="radio" class="sr-only" :value="opt.v" />
          <div class="text-sm font-semibold text-gray-900">{{ opt.t }}</div>
          <div class="mt-1 text-xs text-gray-500">{{ opt.d }}</div>
        </label>
      </div>
      <label class="mt-5 block max-w-md text-sm">
        <span class="font-medium text-gray-700">Firm name</span>
        <input v-model="firmName" class="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 text-sm" />
      </label>
      <button
        class="mt-5 rounded-md bg-primary px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
        :disabled="savingFirm"
        data-testid="save-firm"
        @click="saveFirm"
      >
        {{ savingFirm ? "Saving…" : "Continue" }}
      </button>
    </section>

    <!-- Client list -->
    <section v-else>
      <div v-if="store.clients.length === 0" class="rounded-xl border border-dashed border-gray-300 bg-white p-10 text-center">
        <p class="text-sm font-medium text-gray-900">No clients yet</p>
        <p class="mt-1 text-sm text-gray-500">
          Add your first client. For bookkeeping, GST, TDS or income tax we create their books; for
          secretarial work we create their statutory record. Then follow the checklist.
        </p>
        <button class="mt-4 rounded-md bg-primary px-4 py-2 text-sm font-medium text-white" @click="showAdd = true">
          + Add client
        </button>
      </div>

      <template v-else>
        <input
          v-model="search"
          placeholder="Search clients"
          class="mb-4 w-full max-w-sm rounded-md border border-gray-300 px-3 py-2 text-sm"
        />
        <div class="overflow-hidden rounded-xl border border-gray-200 bg-white shadow-sm">
          <table class="min-w-full divide-y divide-gray-200 text-sm">
            <thead class="bg-gray-50 text-left text-xs font-semibold uppercase tracking-wide text-gray-500">
              <tr>
                <th class="px-4 py-3">Client</th>
                <th class="px-4 py-3">Services</th>
                <th class="px-4 py-3">Onboarding</th>
                <th class="px-4 py-3">Status</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-gray-100">
              <tr
                v-for="c in visible"
                :key="c.id"
                class="cursor-pointer hover:bg-gray-50"
                @click="router.push(`/practice/clients/${c.id}`)"
              >
                <td class="px-4 py-3">
                  <div class="font-medium text-gray-900">{{ c.client_name }}</div>
                  <div class="text-xs text-gray-500">
                    {{ CONSTITUTION_LABEL[c.constitution] }}<span v-if="c.gstin"> · {{ c.gstin }}</span>
                  </div>
                </td>
                <td class="px-4 py-3">
                  <span
                    v-for="s in c.services"
                    :key="s"
                    class="mr-1 inline-block rounded bg-gray-100 px-1.5 py-0.5 text-xs text-gray-700"
                  >{{ SERVICE_LABEL[s] }}</span>
                </td>
                <td class="px-4 py-3">
                  <div v-if="c.progress_total" class="flex items-center gap-2">
                    <div class="h-2 w-32 overflow-hidden rounded-full bg-gray-100">
                      <div class="h-full bg-green-500" :style="{ width: `${pct(c.progress_done, c.progress_total)}%` }" />
                    </div>
                    <span class="text-xs text-gray-600">{{ c.progress_done }}/{{ c.progress_total }}</span>
                  </div>
                  <span v-else class="text-xs text-gray-400">Open to start</span>
                </td>
                <td class="px-4 py-3 capitalize text-gray-700">{{ c.status }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </template>
    </section>

    <!-- Add client -->
    <div v-if="showAdd" class="fixed inset-0 z-40 flex items-center justify-center bg-black/30 p-4" @click.self="showAdd = false">
      <div class="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-xl bg-white p-6 shadow-xl">
        <h2 class="text-lg font-semibold text-gray-900">Add a client</h2>
        <p class="mt-1 text-sm text-gray-500">An existing client you are bringing across from another system.</p>

        <div class="mt-5 grid gap-4 sm:grid-cols-2">
          <label class="block text-sm sm:col-span-2">
            <span class="font-medium text-gray-700">Client name *</span>
            <input v-model="form.client_name" data-testid="client-name"
                   class="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 text-sm" />
          </label>
          <label class="block text-sm">
            <span class="font-medium text-gray-700">Constitution</span>
            <select :value="form.constitution" class="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 text-sm"
                    @change="onConstitution(($event.target as HTMLSelectElement).value as Constitution)">
              <option v-for="(label, key) in CONSTITUTION_LABEL" :key="key" :value="key">{{ label }}</option>
            </select>
          </label>
          <label class="block text-sm">
            <span class="font-medium text-gray-700">Data comes from</span>
            <select v-model="form.source_system" class="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 text-sm">
              <option v-for="s in SOURCES" :key="s.value" :value="s.value">{{ s.label }}</option>
            </select>
          </label>
          <label class="block text-sm">
            <span class="font-medium text-gray-700">PAN</span>
            <input v-model="form.pan" maxlength="10" class="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 text-sm uppercase" />
          </label>
          <label class="block text-sm">
            <span class="font-medium text-gray-700">GSTIN</span>
            <input v-model="form.gstin" maxlength="15" class="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 text-sm uppercase" />
          </label>
          <label v-if="canSecretarial" class="block text-sm">
            <span class="font-medium text-gray-700">{{ form.constitution === "llp" ? "LLPIN" : "CIN" }}</span>
            <input v-model="form.cin" maxlength="21" class="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 text-sm uppercase" />
          </label>
          <label class="block text-sm">
            <span class="font-medium text-gray-700">Migration cut-off date</span>
            <input v-model="form.cut_off_date" type="date" class="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 text-sm" />
          </label>
        </div>

        <div class="mt-5">
          <div class="text-sm font-medium text-gray-700">What you do for this client *</div>
          <div class="mt-2 grid gap-2 sm:grid-cols-2">
            <button
              v-for="(label, key) in SERVICE_LABEL"
              :key="key"
              type="button"
              class="rounded-md border px-3 py-2 text-left text-sm"
              :class="[
                form.services.includes(key) ? 'border-primary bg-primary/5 text-gray-900' : 'border-gray-200 text-gray-700',
                serviceAllowed(key) ? 'hover:border-gray-400' : 'cursor-not-allowed opacity-50',
              ]"
              :data-testid="`service-${key}`"
              @click="toggleService(key)"
            >
              <span class="font-medium">{{ form.services.includes(key) ? "✓ " : "" }}{{ label }}</span>
              <span v-if="serviceHint(key)" class="block text-xs text-gray-500">{{ serviceHint(key) }}</span>
            </button>
          </div>
          <p class="mt-2 text-xs text-gray-500">
            Bookkeeping, GST, TDS or income tax creates the client's own books (India chart of accounts,
            current financial year). Secretarial creates their statutory record in your practice.
          </p>
        </div>

        <p v-if="addError" class="mt-4 rounded-md bg-red-50 p-3 text-sm text-red-700">{{ addError }}</p>
        <div class="mt-6 flex justify-end gap-3">
          <button class="rounded-md px-4 py-2 text-sm text-gray-700 hover:bg-gray-100" @click="showAdd = false">Cancel</button>
          <button
            class="rounded-md bg-primary px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
            :disabled="creating || !form.client_name.trim() || form.services.length === 0"
            data-testid="create-client"
            @click="createClient"
          >
            {{ creating ? "Creating…" : "Add client" }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>
