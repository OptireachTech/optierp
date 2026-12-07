<script setup lang="ts">
// The practice client roster: own, managed and delegated clients in one list.
//
// Delegated clients live in another account entirely, so their identity comes off
// the engagement and their counts are filled by the nightly job. Until it has run
// they show zero, which is honest — a made-up number on a compliance dashboard is
// worse than a blank one.
//
// A *managed* client is one whose records this account holds because the client is not
// yet a customer. "Hand over" is how they leave: the firm makes an offer and gets a
// one-time code; nothing moves until the client's own account presents it.
import { computed, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api } from "@/api/client";
import CompanyForm from "@/components/secretarial/CompanyForm.vue";
import { useAuthStore } from "@/stores/auth";
import { useSecretarialStore } from "@/stores/secretarial";
import type { ErrorEnvelope, ListResponse } from "@/types/core";
import type {
  FinancialAccess,
  PracticeClient,
  TransferOffer,
  TransferOfferIssued,
} from "@/types/secretarial";

const store = useSecretarialStore();
const auth = useAuthStore();
const router = useRouter();
const route = useRoute();
const opening = ref("");
const clients = ref<PracticeClient[]>([]);
const loading = ref(false);
const error = ref<ErrorEnvelope | null>(null);
const search = ref("");
const stateFilter = ref("");
const showAdd = ref(false);

const RELATIONSHIP_TONE: Record<string, string> = {
  own: "bg-green-100 text-green-800",
  managed: "bg-gray-100 text-gray-700",
  delegated: "bg-blue-100 text-blue-800",
};

const RELATIONSHIP_HINT: Record<string, string> = {
  own: "Your own company — its books are in this account",
  managed: "You hold this client's records",
  delegated: "The client owns these records and has granted you access",
};

// --- Handing a managed client their own account -----------------------------------

const ACCESS_LABEL: Record<string, string> = {
  none: "None — statutory records only",
  derived_only: "Summary figures only",
  reports_read: "Financial statements (read)",
  ledger_read: "Full books (read-only)",
};

const offers = ref<TransferOffer[]>([]);
const handing = ref<PracticeClient | null>(null);
const handBusy = ref(false);
const handIssued = ref<TransferOfferIssued | null>(null);
const handForm = ref({
  confirm: "",
  keep_access: true,
  financial_access: "none" as FinancialAccess,
  message: "",
});

// Only this account's own open offers: the list also carries offers it has accepted.
const openOffers = computed(() =>
  offers.value.filter((o) => o.status === "pending" && o.from_company_id === auth.companyId),
);

function openOfferFor(entityId: string): TransferOffer | undefined {
  return openOffers.value.find((o) => o.entity_id === entityId);
}

function canHandOver(c: PracticeClient): boolean {
  return c.relationship_type === "managed" && c.onboarding_state !== "exited";
}

function envelope(e: unknown): ErrorEnvelope {
  return (e as { response?: { data: ErrorEnvelope } }).response?.data ?? (e as ErrorEnvelope);
}

async function loadOffers(): Promise<void> {
  try {
    offers.value = (
      await api.get<ListResponse<TransferOffer>>("/secretarial/transfer-offers", {
        params: { page_size: 100 },
      })
    ).data.items;
  } catch (e) {
    error.value = envelope(e);
  }
}

function startHandover(c: PracticeClient): void {
  handing.value = c;
  handIssued.value = null;
  handForm.value = { confirm: "", keep_access: true, financial_access: "none", message: "" };
  error.value = null;
}

async function submitHandover(): Promise<void> {
  if (!handing.value) return;
  handBusy.value = true;
  error.value = null;
  try {
    handIssued.value = (
      await api.post<TransferOfferIssued>(
        `/secretarial/entities/${handing.value.entity_id}/transfer-offers`,
        {
          confirm_entity_name: handForm.value.confirm,
          keep_access: handForm.value.keep_access,
          // Meaningless without an engagement to carry it, so never sent alone.
          financial_access: handForm.value.keep_access ? handForm.value.financial_access : "none",
          message: handForm.value.message || null,
        },
      )
    ).data;
    await loadOffers();
  } catch (e) {
    // A second signature being required arrives here too, as the error envelope (see
    // api/client.ts); the toast says the same thing, and nothing has been offered yet.
    error.value = envelope(e);
  } finally {
    handBusy.value = false;
  }
}

async function withdrawOffer(o: TransferOffer): Promise<void> {
  if (!window.confirm("Withdraw this offer? The code stops working immediately.")) return;
  error.value = null;
  try {
    await api.post(`/secretarial/transfer-offers/${o.id}/withdraw`);
    await loadOffers();
  } catch (e) {
    error.value = envelope(e);
  }
}

async function copyCode(code: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(code);
  } catch {
    // Denied on insecure origins and in plenty of ordinary setups; the code is on
    // screen regardless, so this is only a convenience.
  }
}

const shown = computed(() =>
  clients.value.filter(
    (c) =>
      (!search.value || c.entity_name.toLowerCase().includes(search.value.toLowerCase())) &&
      (!stateFilter.value || c.onboarding_state === stateFilter.value),
  ),
);

const billableCount = computed(() => clients.value.filter((c) => c.billable && c.onboarding_state === "active").length);

async function load(): Promise<void> {
  loading.value = true;
  error.value = null;
  try {
    clients.value = (
      await api.get<ListResponse<PracticeClient>>("/secretarial/practice/clients", {
        params: { page_size: 200 },
      })
    ).data.items;
  } catch (e) {
    error.value = (e as { response?: { data: ErrorEnvelope } }).response?.data ?? (e as ErrorEnvelope);
  } finally {
    loading.value = false;
  }
}

async function setState(client: PracticeClient, onboarding_state: string): Promise<void> {
  await api.patch(`/secretarial/practice/clients/${client.id}`, { onboarding_state });
  await load();
}

async function onClientAdded(entityId: string): Promise<void> {
  showAdd.value = false;
  await store.refreshEntities();
  store.setEntity(entityId);
  await load();
}

async function openClient(client: PracticeClient): Promise<void> {
  // An owned or managed client is just a change of selection — the records are in this
  // account already. A delegated one lives in the client's own tenant, so opening it
  // means acquiring a token for that tenant first; the grant is what makes that
  // possible, and the banner in the sidebar is what makes it visible afterwards.
  if (client.relationship_type !== "delegated") {
    store.setEntity(client.entity_id);
    return;
  }

  opening.value = client.id;
  error.value = null;
  try {
    // The store keeps the routed view unmounted across both the navigation and the
    // switch, so no firm-side view is ever alive while the token points elsewhere.
    await store.enterDelegated(
      {
        owner_company_id: client.owner_company_id,
        entity_id: client.entity_id,
        entity_name: client.entity_name,
      },
      // Captured before the switch, while this token still belongs to the firm.
      {
        companyId: auth.companyId ?? "",
        name: store.settings?.practice_name || "your practice",
      },
      () => router.push("/secretarial"),
    );
  } catch (e) {
    // A revoked or expired grant surfaces here as a 403 from switch-company. Say that,
    // rather than a bare failure: it is the expected outcome of the client ending the
    // engagement, not a bug.
    //
    // We have already navigated away, so the message has to travel back with us —
    // setting it on this instance would write to a component nobody is looking at.
    const detail = (e as { response?: { data?: ErrorEnvelope } }).response?.data?.detail;
    await router.push({
      path: "/secretarial/clients",
      query: {
        error:
          detail ??
          `Could not open ${client.entity_name}. The engagement may have been revoked — ask the client to re-grant access.`,
      },
    });
  } finally {
    opening.value = "";
  }
}

(async () => {
  // A failed delegated open bounces back here with the reason in the query string.
  const carried = route.query.error;
  if (typeof carried === "string" && carried) {
    error.value = { detail: carried } as ErrorEnvelope;
    router.replace({ path: "/secretarial/clients" });
  }
  await store.load();
  await load();
  await loadOffers();
})();
</script>

<template>
  <div>
    <div class="mb-4 flex items-start justify-between">
      <div>
        <h1 class="text-xl font-semibold text-gray-900">Clients</h1>
        <p class="max-w-3xl text-sm text-gray-500">
          {{ clients.length }} on the roster · {{ billableCount }} active and billable
        </p>
      </div>
      <button
        class="rounded bg-gray-800 px-3 py-1.5 text-sm text-white hover:bg-gray-700"
        @click="showAdd = !showAdd"
      >
        {{ showAdd ? "Cancel" : "Add client" }}
      </button>
    </div>

    <div v-if="showAdd" class="mb-4 rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
      <h2 class="mb-3 text-sm font-semibold text-gray-900">Add a client</h2>
      <CompanyForm mode="client" @saved="onClientAdded" @cancel="showAdd = false" />
    </div>

    <!-- Hand a managed client their own account -->
    <div v-if="handing" class="mb-4 rounded-lg border border-blue-200 bg-blue-50 p-4">
      <h2 class="mb-1 text-sm font-semibold text-gray-900">
        Hand {{ handing.entity_name }} over to their own account
      </h2>
      <p class="mb-3 max-w-2xl text-sm text-gray-600">
        You get a code to give the client. <strong>Nothing moves until they use it</strong>, and you can withdraw
        the offer until then. Once they accept, their account owns every record for this client and you can no
        longer change it — unless you keep access below, which they can pause or end at any time.
      </p>

      <template v-if="!handIssued">
        <div class="grid gap-3 sm:grid-cols-2">
          <label class="text-sm sm:col-span-2">
            <span class="mb-1 block text-gray-700">
              Type the client's name to confirm: <strong>{{ handing.entity_name }}</strong>
            </span>
            <input v-model="handForm.confirm" class="w-full rounded border border-gray-300 px-2 py-1.5" />
          </label>
          <label class="flex items-center gap-2 text-sm text-gray-700 sm:col-span-2">
            <input v-model="handForm.keep_access" type="checkbox" class="rounded border-gray-300" />
            Keep working on this client afterwards, through an engagement they control
          </label>
          <label v-if="handForm.keep_access" class="text-sm">
            <span class="mb-1 block text-gray-700">Access to their accounts</span>
            <select v-model="handForm.financial_access" class="w-full rounded border border-gray-300 px-2 py-1.5">
              <option v-for="(label, key) in ACCESS_LABEL" :key="key" :value="key">{{ label }}</option>
            </select>
          </label>
          <label class="text-sm sm:col-span-2">
            <span class="mb-1 block text-gray-700">Message (optional)</span>
            <input
              v-model="handForm.message"
              class="w-full rounded border border-gray-300 px-2 py-1.5"
              placeholder="Shown to the client when they check the code"
            />
          </label>
        </div>
        <p v-if="!handForm.keep_access" class="mt-3 rounded border border-amber-300 bg-amber-50 px-2 py-1 text-sm text-amber-900">
          A clean hand-off: after they accept, you will have no access to this client's records at all.
        </p>
        <div class="mt-3 flex gap-2">
          <button
            class="rounded bg-blue-600 px-3 py-1.5 text-sm text-white hover:bg-blue-500 disabled:opacity-50"
            :disabled="handBusy || !handForm.confirm"
            @click="submitHandover"
          >
            {{ handBusy ? "Creating…" : "Create hand-over code" }}
          </button>
          <button class="rounded border border-gray-300 px-3 py-1.5 text-sm hover:bg-white" @click="handing = null">
            Cancel
          </button>
        </div>
      </template>

      <div v-else class="rounded border border-green-300 bg-white p-3">
        <p class="text-sm text-gray-700">
          Give this code to {{ handing.entity_name }}. They enter it under <strong>My CS → Accept records</strong>
          in their own account. It works once.
        </p>
        <div class="mt-2 flex items-center gap-3">
          <code class="rounded bg-gray-900 px-3 py-2 font-mono text-lg tracking-widest text-white">
            {{ handIssued.code }}
          </code>
          <button
            class="rounded border border-gray-300 px-2 py-1 text-sm text-gray-700 hover:bg-gray-50"
            @click="copyCode(handIssued.code)"
          >
            Copy
          </button>
        </div>
        <p class="mt-2 text-xs text-gray-500">
          Expires {{ handIssued.expires_at.slice(0, 10) }}. We only store a one-way hash of this code, so it cannot be
          shown again. If it is lost, withdraw the offer and make a new one.
        </p>
        <button class="mt-3 rounded border border-gray-300 px-3 py-1.5 text-sm hover:bg-gray-50" @click="handing = null">
          Done
        </button>
      </div>
    </div>

    <div v-if="openOffers.length" class="mb-4 rounded-lg border border-gray-200 bg-white p-3 shadow-sm">
      <h2 class="mb-2 text-sm font-semibold text-gray-900">Hand-over offers waiting to be accepted</h2>
      <ul class="divide-y divide-gray-100 text-sm">
        <li v-for="o in openOffers" :key="o.id" class="flex items-center justify-between gap-3 py-1.5">
          <span class="text-gray-900">
            {{ o.entity_name }}
            <span class="text-xs text-gray-500">
              · expires {{ o.expires_at.slice(0, 10) }} ·
              {{ o.keep_access ? "you keep access" : "clean hand-off" }}
            </span>
          </span>
          <button class="text-sm text-red-700 hover:underline" @click="withdrawOffer(o)">Withdraw</button>
        </li>
      </ul>
    </div>

    <div class="mb-3 flex flex-wrap items-end gap-2">
      <input
        v-model="search"
        class="w-56 rounded border border-gray-300 px-2 py-1.5 text-sm"
        placeholder="Search clients…"
      />
      <select v-model="stateFilter" class="rounded border border-gray-300 px-2 py-1.5 text-sm">
        <option value="">All states</option>
        <option value="prospect">Prospect</option>
        <option value="onboarding">Onboarding</option>
        <option value="active">Active</option>
        <option value="dormant">Dormant</option>
        <option value="exited">Exited</option>
      </select>
      <button class="rounded border border-gray-300 px-3 py-1.5 text-sm hover:bg-gray-50" @click="load">
        Refresh
      </button>
    </div>

    <p v-if="error" class="mb-3 rounded border border-red-200 bg-red-50 p-3 text-sm text-red-700">
      {{ error.detail }}
    </p>

    <div class="overflow-x-auto rounded-lg border border-gray-200 bg-white shadow-sm">
      <table class="min-w-full divide-y divide-gray-200 text-sm">
        <thead class="bg-gray-50 text-left text-xs uppercase tracking-wide text-gray-500">
          <tr>
            <th class="px-3 py-2">Client</th>
            <th class="px-3 py-2">Relationship</th>
            <th class="px-3 py-2">State</th>
            <th class="px-3 py-2">Next due</th>
            <th class="px-3 py-2 text-right">Open</th>
            <th class="px-3 py-2 text-right">Overdue</th>
            <th class="px-3 py-2"></th>
          </tr>
        </thead>
        <tbody class="divide-y divide-gray-100">
          <tr v-if="loading"><td colspan="7" class="px-3 py-6 text-center text-gray-400">Loading…</td></tr>
          <tr v-else-if="!shown.length">
            <td colspan="7" class="px-3 py-6 text-center text-gray-400">
              No clients yet. Press “Add client” above.
            </td>
          </tr>
          <tr v-for="c in shown" :key="c.id" class="hover:bg-gray-50">
            <td class="px-3 py-2">
              <p class="font-medium text-gray-900">{{ c.entity_name }}</p>
              <p class="text-xs text-gray-400">{{ c.registration_no || c.entity_kind }}</p>
            </td>
            <td class="px-3 py-2">
              <span
                class="rounded px-1.5 py-0.5 text-xs"
                :class="RELATIONSHIP_TONE[c.relationship_type]"
                :title="RELATIONSHIP_HINT[c.relationship_type]"
              >
                {{ c.relationship_type }}
              </span>
            </td>
            <td class="px-3 py-2">
              <select
                class="rounded border border-gray-300 px-1.5 py-1 text-xs"
                :value="c.onboarding_state"
                @change="setState(c, ($event.target as HTMLSelectElement).value)"
              >
                <option value="prospect">Prospect</option>
                <option value="onboarding">Onboarding</option>
                <option value="active">Active</option>
                <option value="dormant">Dormant</option>
                <option value="exited">Exited</option>
              </select>
            </td>
            <td class="px-3 py-2 text-gray-600">{{ c.next_due_on ?? "—" }}</td>
            <td class="px-3 py-2 text-right text-gray-600">{{ c.open_item_count }}</td>
            <td class="px-3 py-2 text-right" :class="c.overdue_count ? 'font-medium text-red-600' : 'text-gray-400'">
              {{ c.overdue_count }}
            </td>
            <td class="px-3 py-2 text-right">
              <span v-if="openOfferFor(c.entity_id)" class="mr-3 text-xs text-amber-700">Hand-over offered</span>
              <button
                v-else-if="canHandOver(c)"
                class="mr-3 text-xs text-gray-600 hover:underline"
                title="Give this client their own account, and their records with it"
                @click="startHandover(c)"
              >
                Hand over
              </button>
              <button
                class="text-xs text-blue-600 hover:underline disabled:opacity-50"
                :disabled="opening !== ''"
                :title="
                  c.relationship_type === 'delegated'
                    ? 'Opens the client\'s own account under your engagement'
                    : undefined
                "
                @click="openClient(c)"
              >
                {{
                  opening === c.id
                    ? "Opening…"
                    : c.relationship_type === "delegated"
                      ? "Open their account →"
                      : "Work on this"
                }}
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
