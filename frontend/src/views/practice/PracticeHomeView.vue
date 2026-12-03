<script setup lang="ts">
// Practice home: set the firm up once, then add clients and track each one's onboarding.
// POC — docs/CA_CS_CLIENT_ONBOARDING_PLAN.md §11.
import { computed, onMounted, reactive, ref } from "vue";
import { useRouter } from "vue-router";
import { useOrganisationStore } from "@/stores/organisation";
import {
  listAccessRequests,
  requestAccess,
  resendAccessRequest,
  usePracticeStore,
  withdrawAccessRequest,
} from "@/stores/practice";
import type { AccessRequest, IncomingRequest } from "@/types/organisation";
import { api } from "@/api/client";
import type { ErrorEnvelope } from "@/types/core";
import {
  CONSTITUTION_LABEL,
  SERVICE_LABEL,
  SOURCE_SYSTEMS,
  panFromGstin,
  taxIdProblem,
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

const SOURCES = SOURCE_SYSTEMS;
const taxProblem = computed(() => taxIdProblem(form.gstin, form.pan));
function onGstin(value: string): void {
  form.gstin = value.toUpperCase();
  const pan = panFromGstin(form.gstin);
  if (pan && !form.pan) form.pan = pan;
}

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

// --- ask a business already on OptiERP (or about to be) for access ----------------------
// The owner gets a formal email with a consent link (docs/CA_CS_ADVISOR_CONSENT_PLAN.md §6.5).
const org = useOrganisationStore();
const isPartner = computed(() => org.isAdmin);
const showConnect = ref(false);
const connectEmail = ref("");
const connectBusiness = ref("");
const connectServices = ref<Service[]>(["books", "gst", "tds"]);
const connectBanking = ref(true);
const connectMessage = ref("");
const connecting = ref(false);
const issued = ref<AccessRequest | null>(null);
const connectError = ref("");
const requests = ref<AccessRequest[]>([]);
const requestError = ref("");
const needsBanking = computed(() => connectServices.value.includes("books"));

const REQUEST_BADGE: Record<string, { label: string; cls: string }> = {
  pending: { label: "Waiting for the owner", cls: "bg-amber-100 text-amber-800" },
  redeemed: { label: "Authorised", cls: "bg-green-100 text-green-800" },
  refused: { label: "Declined", cls: "bg-red-100 text-red-700" },
  withdrawn: { label: "Withdrawn", cls: "bg-gray-100 text-gray-600" },
  expired: { label: "Expired", cls: "bg-gray-100 text-gray-600" },
};

function openConnect(): void {
  issued.value = null;
  connectError.value = "";
  connectEmail.value = "";
  connectBusiness.value = "";
  connectMessage.value = "";
  showConnect.value = true;
}
function toggleConnect(s: Service): void {
  connectServices.value = connectServices.value.includes(s)
    ? connectServices.value.filter((x) => x !== s)
    : [...connectServices.value, s];
}
async function loadRequests(): Promise<void> {
  try {
    requests.value = await listAccessRequests();
  } catch (e) {
    requestError.value = (e as ErrorEnvelope).detail ?? "Could not load your access requests";
  }
}
async function sendRequest(): Promise<void> {
  connecting.value = true;
  connectError.value = "";
  try {
    issued.value = await requestAccess({
      email: connectEmail.value.trim(),
      business_name: connectBusiness.value.trim() || null,
      services: connectServices.value,
      include_banking: needsBanking.value && connectBanking.value,
      message: connectMessage.value.trim() || null,
    });
    await loadRequests();
  } catch (e) {
    connectError.value = (e as ErrorEnvelope).detail ?? "Could not send the request";
  } finally {
    connecting.value = false;
  }
}
async function resendRequest(r: AccessRequest): Promise<void> {
  requestError.value = "";
  try {
    await resendAccessRequest(r.id);
    await loadRequests();
  } catch (e) {
    requestError.value = (e as ErrorEnvelope).detail ?? "Could not resend the request";
  }
}
async function withdrawRequest(r: AccessRequest): Promise<void> {
  if (!confirm(`Withdraw the request sent to ${r.recipient}? The link in their email will stop working.`)) return;
  requestError.value = "";
  try {
    await withdrawAccessRequest(r.id);
    await loadRequests();
  } catch (e) {
    requestError.value = (e as ErrorEnvelope).detail ?? "Could not withdraw the request";
  }
}
// --- businesses asking this practice (Phase 2, plan §6.4) -------------------------------
const incoming = ref<IncomingRequest[]>([]);
const incomingError = ref("");
const decliningId = ref<string | null>(null);
const declineReason = ref("");
const answering = ref(false);

async function loadIncoming(): Promise<void> {
  try {
    incoming.value = (await api.get<IncomingRequest[]>("/practice/requests")).data;
  } catch (e) {
    incomingError.value = (e as ErrorEnvelope).detail ?? "Could not load requests";
  }
}
async function acceptIncoming(r: IncomingRequest): Promise<void> {
  answering.value = true;
  incomingError.value = "";
  try {
    await api.post(`/practice/requests/${r.id}/accept`);
    await Promise.all([loadIncoming(), store.loadClients()]);
  } catch (e) {
    incomingError.value = (e as ErrorEnvelope).detail ?? "Could not accept";
  } finally {
    answering.value = false;
  }
}
async function declineIncoming(r: IncomingRequest): Promise<void> {
  answering.value = true;
  incomingError.value = "";
  try {
    await api.post(`/practice/requests/${r.id}/decline`, { reason: declineReason.value.trim() || null });
    decliningId.value = null;
    declineReason.value = "";
    await loadIncoming();
  } catch (e) {
    incomingError.value = (e as ErrorEnvelope).detail ?? "Could not decline";
  } finally {
    answering.value = false;
  }
}

function shortDate(iso: string): string {
  return new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
}

const RELATIONSHIP_BADGE: Record<string, { label: string; cls: string }> = {
  managed: { label: "Managed by you", cls: "bg-gray-100 text-gray-700" },
  connected: { label: "On OptiERP · connected", cls: "bg-blue-100 text-blue-800" },
};

function pct(done: number, total: number): number {
  return total ? Math.round((done / total) * 100) : 0;
}

onMounted(async () => {
  if (store.inClientBooks) return; // see PracticeClientView: the guard handles the switch back
  try {
    await org.load(true);
    const firm = await store.loadFirm();
    firmName.value = firm.firm_name ?? "";
    if (firm.configured) await store.loadClients();
    if (firm.configured && org.isAdmin) await Promise.all([loadRequests(), loadIncoming()]);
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
      <div v-if="store.firm?.configured && isPartner" class="flex flex-wrap gap-2">
        <button
          class="rounded-md border border-primary px-4 py-2 text-sm font-medium text-primary hover:bg-primary/5"
          data-testid="connect-business"
          @click="openConnect"
        >
          Request access from a business
        </button>
        <RouterLink to="/practice/profile"
                    class="rounded-md border border-gray-300 px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50"
                    data-testid="practice-profile-link">Practice profile</RouterLink>
        <button
          class="rounded-md bg-primary px-4 py-2 text-sm font-medium text-white hover:opacity-90"
          data-testid="add-client"
          @click="showAdd = true"
        >
          + Add client
        </button>
      </div>
    </div>

    <p v-if="error" class="mb-4 rounded-md bg-red-50 p-3 text-sm text-red-700">{{ error }}</p>
    <!-- Businesses asking this practice to be their advisor (owner already consented) -->
    <section v-if="!loading && isPartner && incoming.length" class="mb-6 rounded-xl border border-blue-200 bg-blue-50 p-5"
             data-testid="incoming-requests">
      <h2 class="text-sm font-semibold uppercase tracking-wide text-blue-900">Requests from businesses</h2>
      <p class="mt-1 text-xs text-blue-900">An owner of each business has already consented. Accept to start; the business
        then appears in your clients.</p>
      <p v-if="incomingError" class="mt-3 rounded-md bg-red-50 p-3 text-sm text-red-700">{{ incomingError }}</p>
      <div v-for="r in incoming" :key="r.id" class="mt-3 rounded-lg border border-blue-100 bg-white p-4 text-sm"
           :data-testid="`incoming-${r.business_name}`">
        <div class="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div class="font-semibold text-gray-900">{{ r.business_name }}
              <span v-if="r.amends" class="ml-1 rounded bg-amber-100 px-1.5 py-0.5 text-xs font-medium text-amber-800">Adds services</span>
            </div>
            <div class="text-xs text-gray-500">
              {{ r.services.map((s) => SERVICE_LABEL[s as Service] ?? s).join(", ") }} · {{ r.reference }}
              <template v-if="r.consented_by"> · consent by {{ r.consented_by }} ({{ r.consent_reference }})</template>
            </div>
          </div>
          <div v-if="decliningId !== r.id" class="flex gap-2">
            <button class="btn-primary" :disabled="answering" :data-testid="`accept-${r.business_name}`" @click="acceptIncoming(r)">Accept</button>
            <button class="rounded-md border border-gray-300 px-3 py-1.5 text-sm hover:bg-gray-50" @click="decliningId = r.id">Decline</button>
          </div>
        </div>
        <ul class="mt-2 list-disc pl-5 text-xs text-gray-700">
          <li v-for="(line, i) in r.access" :key="i">{{ line }}</li>
        </ul>
        <p v-if="r.message" class="mt-2 text-xs italic text-gray-600">"{{ r.message }}"</p>
        <p class="mt-1 text-xs text-gray-400">Open until {{ shortDate(r.expires_at) }}</p>
        <div v-if="decliningId === r.id" class="mt-3 rounded-md border border-gray-200 p-3">
          <label class="block text-xs"><span class="font-medium text-gray-700">Reason (optional, shared with the business)</span>
            <textarea v-model="declineReason" rows="2" class="form-input mt-1" /></label>
          <div class="mt-2 flex gap-2">
            <button class="rounded-md bg-red-600 px-3 py-1.5 text-sm text-white" :disabled="answering"
                    :data-testid="`decline-${r.business_name}`" @click="declineIncoming(r)">Decline the request</button>
            <button class="text-sm text-gray-600 hover:underline" @click="decliningId = null">Back</button>
          </div>
        </div>
      </div>
    </section>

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
      <div v-if="store.clients.length === 0 && !isPartner"
           class="rounded-xl border border-dashed border-gray-300 bg-white p-10 text-center text-sm text-gray-600"
           data-testid="no-assigned">
        No clients are assigned to you yet. A partner assigns clients on each client's page.
      </div>
      <div v-else-if="store.clients.length === 0" class="rounded-xl border border-dashed border-gray-300 bg-white p-10 text-center">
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
                  <div class="font-medium text-gray-900">
                    {{ c.client_name }}
                    <span v-if="RELATIONSHIP_BADGE[c.relationship]" class="ml-1 rounded px-1.5 py-0.5 text-[11px] font-normal"
                          :class="RELATIONSHIP_BADGE[c.relationship].cls">{{ RELATIONSHIP_BADGE[c.relationship].label }}</span>
                  </div>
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

    <!-- Access requests this practice has emailed to business owners -->
    <section v-if="!loading && store.firm?.configured && isPartner && requests.length" class="mt-8"
             data-testid="access-requests">
      <h2 class="mb-2 text-sm font-semibold uppercase tracking-wide text-gray-500">Access requests</h2>
      <p v-if="requestError" class="mb-3 rounded-md bg-red-50 p-3 text-sm text-red-700">{{ requestError }}</p>
      <div class="overflow-hidden rounded-xl border border-gray-200 bg-white">
        <table class="min-w-full divide-y divide-gray-200 text-sm">
          <thead class="bg-gray-50 text-left text-xs font-medium uppercase tracking-wide text-gray-500">
            <tr>
              <th class="px-4 py-2">Business</th>
              <th class="px-4 py-2">Services</th>
              <th class="px-4 py-2">Status</th>
              <th class="px-4 py-2">Sent</th>
              <th class="px-4 py-2"></th>
            </tr>
          </thead>
          <tbody class="divide-y divide-gray-100">
            <tr v-for="r in requests" :key="r.id" :data-testid="`request-${r.recipient}`">
              <td class="px-4 py-3">
                <div class="font-medium text-gray-900">{{ r.business_name || r.recipient }}</div>
                <div class="text-xs text-gray-500">{{ r.recipient }} · {{ r.reference }}</div>
              </td>
              <td class="px-4 py-3 text-gray-700">
                {{ r.services.map((s) => SERVICE_LABEL[s as Service] ?? s).join(", ") }}
              </td>
              <td class="px-4 py-3">
                <span class="rounded-full px-2 py-0.5 text-xs font-medium" :class="REQUEST_BADGE[r.status]?.cls">
                  {{ REQUEST_BADGE[r.status]?.label ?? r.status }}
                </span>
                <div v-if="r.decided_reason" class="mt-1 text-xs italic text-gray-500">"{{ r.decided_reason }}"</div>
              </td>
              <td class="px-4 py-3 text-gray-600">
                {{ shortDate(r.sent_at) }}
                <div v-if="r.status === 'pending'" class="text-xs text-gray-400">open until {{ shortDate(r.expires_at) }}</div>
              </td>
              <td class="whitespace-nowrap px-4 py-3 text-right">
                <template v-if="r.status === 'pending'">
                  <button class="text-sm text-primary hover:underline" @click="resendRequest(r)">Resend</button>
                  <button class="ml-3 text-sm text-red-600 hover:underline" @click="withdrawRequest(r)">Withdraw</button>
                </template>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- Add client -->
    <div v-if="showAdd" class="fixed inset-0 z-40 flex items-center justify-center bg-black/30 p-4" @click.self="showAdd = false">
      <div class="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-xl bg-white p-6 shadow-xl">
        <h2 class="text-lg font-semibold text-gray-900">Add a client</h2>
        <p class="mt-1 text-sm text-gray-500">
          A client who is not on OptiERP. You hold their records. If they already use OptiERP, or want to
          run their own books on it, use <b>Request access from a business</b> instead.
        </p>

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
            <input :value="form.gstin" maxlength="15" class="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 text-sm uppercase"
                   data-testid="client-gstin" @input="onGstin(($event.target as HTMLInputElement).value)" />
            <span class="mt-1 block text-xs text-gray-500">Fills in the PAN for you.</span>
          </label>
          <label v-if="canSecretarial" class="block text-sm">
            <span class="font-medium text-gray-700">{{ form.constitution === "llp" ? "LLPIN" : "CIN" }}</span>
            <input v-model="form.cin" maxlength="21" class="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 text-sm uppercase" />
          </label>
          <label v-if="form.source_system !== 'none'" class="block text-sm">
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

        <p v-if="taxProblem" class="mt-4 text-sm text-red-600" data-testid="tax-id-problem">{{ taxProblem }}</p>
        <p v-if="addError" class="mt-4 rounded-md bg-red-50 p-3 text-sm text-red-700">{{ addError }}</p>
        <div class="mt-6 flex justify-end gap-3">
          <button class="rounded-md px-4 py-2 text-sm text-gray-700 hover:bg-gray-100" @click="showAdd = false">Cancel</button>
          <button
            class="rounded-md bg-primary px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
            :disabled="creating || !form.client_name.trim() || form.services.length === 0 || !!taxProblem"
            data-testid="create-client"
            @click="createClient"
          >
            {{ creating ? "Creating…" : "Add client" }}
          </button>
        </div>
      </div>
    </div>

    <!-- Ask a business owner for access: a formal email with a consent link -->
    <div v-if="showConnect" class="fixed inset-0 z-40 flex items-center justify-center bg-black/30 p-4" @click.self="showConnect = false">
      <div class="max-h-[90vh] w-full max-w-lg overflow-y-auto rounded-xl bg-white p-6 shadow-xl">
        <template v-if="!issued">
          <h2 class="text-lg font-semibold text-gray-900">Request access from a business</h2>
          <p class="mt-1 text-sm text-gray-500">
            We email the business owner a formal request: who you are, what you will be able to do, and the terms.
            Nothing happens until they consent through the link. They may remove services before consenting, and
            can end your access at any time.
          </p>
          <label class="mt-4 block text-sm"><span class="font-medium text-gray-700">Owner's email *</span>
            <input v-model="connectEmail" type="email" class="form-input mt-1" placeholder="owner@business.in"
                   data-testid="request-email" /></label>
          <p class="mt-1 text-xs text-gray-500">
            The address they sign in to OptiERP with. If they are not on OptiERP yet, the link lets them create their
            business first.
          </p>
          <label class="mt-3 block text-sm"><span class="font-medium text-gray-700">Business name (for your list)</span>
            <input v-model="connectBusiness" class="form-input mt-1" data-testid="request-business" /></label>
          <div class="mt-4 text-sm font-medium text-gray-700">What you will do for them</div>
          <div class="mt-2 grid gap-2 sm:grid-cols-2">
            <button v-for="(label, key) in SERVICE_LABEL" :key="key" type="button"
                    class="rounded-md border px-3 py-2 text-left text-sm"
                    :class="connectServices.includes(key) ? 'border-primary bg-primary/5' : 'border-gray-200'"
                    :data-testid="`connect-service-${key}`"
                    @click="toggleConnect(key)">{{ connectServices.includes(key) ? "✓ " : "" }}{{ label }}</button>
          </div>
          <label v-if="needsBanking" class="mt-3 flex items-start gap-2 text-sm text-gray-700">
            <input v-model="connectBanking" type="checkbox" class="mt-0.5" data-testid="request-banking" />
            <span>Ask for bank statements and payment details too (needed for bank reconciliation). The owner can
              say no to this part.</span>
          </label>
          <label class="mt-4 block text-sm"><span class="font-medium text-gray-700">Message to the owner (optional)</span>
            <textarea v-model="connectMessage" rows="2" class="form-input mt-1" data-testid="request-message" /></label>
          <p v-if="connectError" class="mt-3 rounded-md bg-red-50 p-3 text-sm text-red-700">{{ connectError }}</p>
          <div class="mt-5 flex justify-end gap-3">
            <button class="rounded-md px-4 py-2 text-sm text-gray-700 hover:bg-gray-100" @click="showConnect = false">Cancel</button>
            <button class="btn-primary" :disabled="connecting || connectServices.length === 0 || !connectEmail.trim()"
                    data-testid="send-request" @click="sendRequest">{{ connecting ? "Sending…" : "Send request" }}</button>
          </div>
        </template>
        <template v-else>
          <h2 class="text-lg font-semibold text-gray-900">Request sent</h2>
          <p class="mt-3 text-sm text-gray-700" data-testid="request-sent">
            We have emailed the request to <b>{{ issued.recipient }}</b> (reference {{ issued.reference }}). The owner
            has 14 days to respond; we remind them after 3. When they consent, the business appears in your client
            list and we email you the certificate of consent.
          </p>
          <p v-if="issued.letter_sent === false" class="mt-3 rounded-md bg-amber-50 p-3 text-sm text-amber-800">
            The email could not be sent just now. Use <b>Resend</b> in your list of requests.
          </p>
          <div class="mt-5 flex justify-end"><button class="btn-primary" @click="showConnect = false">Done</button></div>
        </template>
      </div>
    </div>
  </div>
</template>
