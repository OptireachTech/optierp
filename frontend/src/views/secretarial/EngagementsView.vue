<script setup lang="ts">
// Delegation, from both sides.
//
// Two audiences, one screen, because the underlying record is the same and the
// difference is only which side of it you are on:
//
//   business owner — "who can see my records", and the controls to invite a firm,
//                    pause them, or take the access back
//   CS / CA practice — "which clients have let me in", plus the ability to *ask* a
//                    prospective client for access, which before had no expression
//                    in the product at all
//
// The access summary is shown in plain words before anything goes live. The default
// rung lets a firm read every transaction in the client's books, so a client must
// never be able to agree to that by clicking Accept on a screen full of enum names.
import { computed, ref } from "vue";
import { api } from "@/api/client";
import { useSecretarialStore } from "@/stores/secretarial";
import type { ErrorEnvelope, ListResponse } from "@/types/core";
import type {
  AccessActivityRow,
  AccessSummary,
  Engagement,
  EngagementInvitation,
  EngagementInvitationIssued,
  EngagementInvitationPreview,
  FinancialAccess,
  SecretarialEntity,
  TransferAcceptResult,
  TransferOfferPreview,
} from "@/types/secretarial";

const store = useSecretarialStore();
const granted = ref<Engagement[]>([]);
const held = ref<Engagement[]>([]);
const invitations = ref<EngagementInvitation[]>([]);
const entities = ref<SecretarialEntity[]>([]);
const loading = ref(false);
const error = ref<ErrorEnvelope | null>(null);
const summaries = ref<Record<string, AccessSummary>>({});

const STATUS_TONE: Record<string, string> = {
  pending: "bg-amber-100 text-amber-800",
  active: "bg-green-100 text-green-800",
  suspended: "bg-orange-100 text-orange-800",
  ended: "bg-gray-100 text-gray-500",
  redeemed: "bg-green-100 text-green-800",
  withdrawn: "bg-gray-100 text-gray-500",
  expired: "bg-gray-100 text-gray-500",
};

const ACCESS_LABEL: Record<string, string> = {
  none: "No access to accounts",
  derived_only: "Summary figures only",
  reports_read: "Financial statements (read)",
  ledger_read: "Full books (read-only)",
  ledger_write: "Full books, can post entries",
};

// --- Issue an invitation ----------------------------------------------------------

const showIssue = ref(false);
const issuing = ref(false);
const issued = ref<EngagementInvitationIssued | null>(null);
const issueForm = ref({
  entity_id: "",
  financial_access: "ledger_read" as FinancialAccess,
  include_banking: false,
  message: "",
});

// A practice asks for access and cannot name the client's entity — it cannot see
// one. A business owner names theirs up front.
const issuingSide = computed<"client" | "firm">(() => (store.isPractice ? "firm" : "client"));

// --- Redeem someone else's invitation ---------------------------------------------

const showRedeem = ref(false);
const redeemCode = ref("");
const redeemEntityId = ref("");
const redeemUserIds = ref("");
const preview = ref<EngagementInvitationPreview | null>(null);
const redeeming = ref(false);

// --- Accept records a firm has been holding for you --------------------------------
//
// The other half of a firm's "Hand over": the firm gave a code, and nothing has moved. The
// preview says what would arrive and what the firm keeps *before* anything is committed to,
// for the same reason the access summary is shown before an engagement goes live.

const showHandover = ref(false);
const handoverCode = ref("");
const handoverPreview = ref<TransferOfferPreview | null>(null);
const handoverBusy = ref(false);
const handoverDone = ref<TransferAcceptResult | null>(null);

// Zero counts are noise: "0 filings" tells the client nothing.
const handoverCounts = computed(() =>
  Object.entries(handoverPreview.value?.counts ?? {}).filter(([, n]) => n > 0),
);

async function previewHandover(): Promise<void> {
  handoverPreview.value = null;
  handoverDone.value = null;
  error.value = null;
  try {
    handoverPreview.value = (
      await api.post<TransferOfferPreview>("/secretarial/transfer-offers/preview", {
        code: handoverCode.value,
      })
    ).data;
  } catch (e) {
    error.value = envelope(e);
  }
}

async function acceptHandover(): Promise<void> {
  handoverBusy.value = true;
  error.value = null;
  try {
    handoverDone.value = (
      await api.post<TransferAcceptResult>("/secretarial/transfer-offers/accept", {
        code: handoverCode.value,
      })
    ).data;
    handoverPreview.value = null;
    handoverCode.value = "";
    // The records are in this account now: the entity picker and this page both need them.
    await store.refreshEntities();
    await load();
  } catch (e) {
    error.value = envelope(e);
  } finally {
    handoverBusy.value = false;
  }
}

function envelope(e: unknown): ErrorEnvelope {
  return (e as { response?: { data: ErrorEnvelope } }).response?.data ?? (e as ErrorEnvelope);
}

async function load(): Promise<void> {
  loading.value = true;
  error.value = null;
  try {
    granted.value = (
      await api.get<ListResponse<Engagement>>("/secretarial/engagements", {
        params: { direction: "granted", page_size: 100 },
      })
    ).data.items;
    held.value = (
      await api.get<ListResponse<Engagement>>("/secretarial/engagements", {
        params: { direction: "held", page_size: 100 },
      })
    ).data.items;
    invitations.value = (
      await api.get<ListResponse<EngagementInvitation>>("/secretarial/engagement-invitations", {
        params: { page_size: 100 },
      })
    ).data.items;
    entities.value = (
      await api.get<ListResponse<SecretarialEntity>>("/secretarial/entities", {
        params: { page_size: 100 },
      })
    ).data.items;
    for (const e of granted.value) {
      if (e.status !== "ended") await loadSummary(e.id);
    }
  } catch (e) {
    error.value = envelope(e);
  } finally {
    loading.value = false;
  }
}

async function loadSummary(id: string): Promise<void> {
  summaries.value[id] = (
    await api.get<AccessSummary>(`/secretarial/engagements/${id}/access-summary`)
  ).data;
}

async function activate(e: Engagement): Promise<void> {
  const s = summaries.value[e.id];
  const warn = s?.warnings.length ? `\n\n${s.warnings.join("\n")}` : "";
  if (!window.confirm(`Give ${e.firm_name} access to ${e.entity_name}?${warn}`)) return;
  await act(() => api.post(`/secretarial/engagements/${e.id}/activate`));
}

async function suspend(e: Engagement): Promise<void> {
  const reason = window.prompt(
    `Pause ${e.firm_name}'s access to ${e.entity_name}?\n\n` +
      "They lose access immediately, but the engagement and its history are kept and " +
      "you can restore it in one click.\n\nReason (optional):",
    "",
  );
  if (reason === null) return;
  await act(() => api.post(`/secretarial/engagements/${e.id}/suspend`, { reason: reason || null }));
}

async function resume(e: Engagement): Promise<void> {
  await act(() => api.post(`/secretarial/engagements/${e.id}/resume`));
}

async function end(e: Engagement): Promise<void> {
  const reason = window.prompt(
    `End the engagement with ${e.firm_name}? Reason (recorded permanently):`,
  );
  if (!reason) return;
  await act(() => api.post(`/secretarial/engagements/${e.id}/end`, { ended_reason: reason }));
}

async function withdraw(i: EngagementInvitation): Promise<void> {
  if (!window.confirm("Withdraw this invitation? The code stops working immediately.")) return;
  await act(() => api.post(`/secretarial/engagement-invitations/${i.id}/withdraw`));
}

async function act(fn: () => Promise<unknown>): Promise<void> {
  error.value = null;
  try {
    await fn();
    await load();
  } catch (e) {
    error.value = envelope(e);
  }
}

async function issue(): Promise<void> {
  issuing.value = true;
  error.value = null;
  issued.value = null;
  try {
    const body: Record<string, unknown> = {
      side: issuingSide.value,
      financial_access: issueForm.value.financial_access,
      include_banking: issueForm.value.include_banking,
      message: issueForm.value.message || null,
    };
    if (issuingSide.value === "client") body.entity_id = issueForm.value.entity_id;
    issued.value = (
      await api.post<EngagementInvitationIssued>("/secretarial/engagement-invitations", body)
    ).data;
    await load();
  } catch (e) {
    error.value = envelope(e);
  } finally {
    issuing.value = false;
  }
}

async function runPreview(): Promise<void> {
  preview.value = null;
  error.value = null;
  try {
    preview.value = (
      await api.post<EngagementInvitationPreview>("/secretarial/engagement-invitations/preview", {
        code: redeemCode.value,
      })
    ).data;
  } catch (e) {
    error.value = envelope(e);
  }
}

async function redeem(): Promise<void> {
  redeeming.value = true;
  error.value = null;
  try {
    const body: Record<string, unknown> = {
      code: redeemCode.value,
      grant_to_user_ids: redeemUserIds.value
        .split(/[\s,]+/)
        .map((s) => s.trim())
        .filter(Boolean),
    };
    if (preview.value?.needs_entity_choice) body.entity_id = redeemEntityId.value;
    await api.post("/secretarial/engagement-invitations/redeem", body);
    showRedeem.value = false;
    redeemCode.value = "";
    preview.value = null;
    await load();
  } catch (e) {
    error.value = envelope(e);
  } finally {
    redeeming.value = false;
  }
}

// --- "What have they actually been doing?" ----------------------------------------
//
// The other half of the bargain the access summary makes. A client told that a firm
// can read their books is entitled to see that it happened; hiding it behind a
// support request would make the promise on the card decorative.

const activity = ref<Record<string, AccessActivityRow[]>>({});
const showActivity = ref<string | null>(null);

async function toggleActivity(e: Engagement): Promise<void> {
  if (showActivity.value === e.id) {
    showActivity.value = null;
    return;
  }
  showActivity.value = e.id;
  if (activity.value[e.id]) return;
  try {
    activity.value[e.id] = (
      await api.get<AccessActivityRow[]>(`/secretarial/engagements/${e.id}/activity`)
    ).data;
  } catch (err) {
    error.value = envelope(err);
  }
}

const ACTION_WORD: Record<string, string> = {
  READ: "looked at",
  INSERT: "created",
  UPDATE: "changed",
  SUBMIT: "finalised",
  CANCEL: "cancelled",
  DELETE: "deleted",
};

async function copyCode(code: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(code);
  } catch {
    // Clipboard access is denied in plenty of ordinary situations (insecure origin,
    // permissions). The code is on screen regardless, so this is a convenience.
  }
}

const pendingInvitations = computed(() => invitations.value.filter((i) => i.status === "pending"));

(async () => {
  await store.load();
  await load();
})();
</script>

<template>
  <div>
    <div class="mb-4 flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 class="text-xl font-semibold text-gray-900">
          {{ store.isPractice ? "Client access" : "My CS" }}
        </h1>
        <p class="max-w-3xl text-sm text-gray-500">
          {{
            store.isPractice
              ? "Clients who have given you access to their records, and invitations you have sent asking for it."
              : "The Company Secretary or firm you have asked to look after your statutory records. You can pause or take that access back at any time, and no level of access lets them change your accounts."
          }}
        </p>
      </div>
      <div class="flex gap-2">
        <button
          class="rounded border border-gray-300 px-3 py-1.5 text-sm text-gray-700 hover:bg-gray-50"
          title="A firm that has been holding your records has given you a code to take them over"
          @click="showHandover = !showHandover"
        >
          Accept records
        </button>
        <button
          class="rounded border border-gray-300 px-3 py-1.5 text-sm text-gray-700 hover:bg-gray-50"
          @click="showRedeem = !showRedeem"
        >
          I have a code
        </button>
        <button
          class="rounded bg-blue-600 px-3 py-1.5 text-sm text-white hover:bg-blue-500"
          @click="showIssue = !showIssue"
        >
          {{ store.isPractice ? "Ask a client for access" : "Invite a firm" }}
        </button>
      </div>
    </div>

    <p v-if="error" class="mb-3 rounded border border-red-200 bg-red-50 p-3 text-sm text-red-700">
      {{ error.detail }}
    </p>
    <p v-if="loading" class="text-sm text-gray-500">Loading…</p>

    <!-- Issue -->
    <div v-if="showIssue" class="mb-6 rounded-lg border border-blue-200 bg-blue-50 p-4">
      <h2 class="mb-1 text-sm font-semibold text-gray-900">
        {{ store.isPractice ? "Ask a client for access" : "Invite a firm" }}
      </h2>
      <p class="mb-3 max-w-2xl text-sm text-gray-600">
        {{
          store.isPractice
            ? "You cannot see a prospective client's entities until they let you in, so you propose the terms and they choose which entity this covers when they accept."
            : "Choose what the firm may see. You get a code to send them; access starts when they use it."
        }}
      </p>

      <div class="grid gap-3 sm:grid-cols-2">
        <label v-if="issuingSide === 'client'" class="text-sm">
          <span class="mb-1 block text-gray-700">Entity</span>
          <select v-model="issueForm.entity_id" class="w-full rounded border border-gray-300 px-2 py-1.5">
            <option value="">Select…</option>
            <option v-for="e in entities" :key="e.id" :value="e.id">{{ e.entity_name }}</option>
          </select>
        </label>
        <label class="text-sm">
          <span class="mb-1 block text-gray-700">Access to accounts</span>
          <select
            v-model="issueForm.financial_access"
            class="w-full rounded border border-gray-300 px-2 py-1.5"
          >
            <option value="none">{{ ACCESS_LABEL.none }}</option>
            <option value="derived_only">{{ ACCESS_LABEL.derived_only }}</option>
            <option value="reports_read">{{ ACCESS_LABEL.reports_read }}</option>
            <option value="ledger_read">{{ ACCESS_LABEL.ledger_read }}</option>
          </select>
        </label>
        <label class="flex items-center gap-2 text-sm text-gray-700">
          <input v-model="issueForm.include_banking" type="checkbox" class="rounded border-gray-300" />
          Also include bank statements and payment details
        </label>
        <label class="text-sm sm:col-span-2">
          <span class="mb-1 block text-gray-700">Message (optional)</span>
          <input
            v-model="issueForm.message"
            class="w-full rounded border border-gray-300 px-2 py-1.5"
            placeholder="Shown to whoever receives the code"
          />
        </label>
      </div>

      <p
        v-if="issueForm.include_banking"
        class="mt-3 rounded border border-amber-300 bg-amber-50 px-2 py-1 text-sm text-amber-900"
      >
        Bank statements and payment details are excluded by default. Ticking this shares them.
      </p>

      <button
        class="mt-3 rounded bg-blue-600 px-3 py-1.5 text-sm text-white hover:bg-blue-500 disabled:opacity-50"
        :disabled="issuing || (issuingSide === 'client' && !issueForm.entity_id)"
        @click="issue"
      >
        {{ issuing ? "Creating…" : "Create invitation" }}
      </button>

      <div v-if="issued" class="mt-4 rounded border border-green-300 bg-white p-3">
        <p class="text-sm text-gray-700">Send this code to the other side. It works once.</p>
        <div class="mt-2 flex items-center gap-3">
          <code class="rounded bg-gray-900 px-3 py-2 font-mono text-lg tracking-widest text-white">
            {{ issued.code }}
          </code>
          <button
            class="rounded border border-gray-300 px-2 py-1 text-sm text-gray-700 hover:bg-gray-50"
            @click="copyCode(issued.code)"
          >
            Copy
          </button>
        </div>
        <p class="mt-2 text-xs text-gray-500">
          We only store a one-way hash of this code, so it cannot be shown again. If it is lost,
          withdraw this invitation and issue a new one.
        </p>
      </div>
    </div>

    <!-- Redeem -->
    <div v-if="showRedeem" class="mb-6 rounded-lg border border-gray-300 bg-white p-4">
      <h2 class="mb-1 text-sm font-semibold text-gray-900">Use an invitation code</h2>
      <div class="flex flex-wrap items-end gap-2">
        <label class="text-sm">
          <span class="mb-1 block text-gray-700">Code</span>
          <input
            v-model="redeemCode"
            class="rounded border border-gray-300 px-2 py-1.5 font-mono tracking-widest"
            placeholder="ABCD-EFGH-JKLM"
          />
        </label>
        <button
          class="rounded border border-gray-300 px-3 py-1.5 text-sm text-gray-700 hover:bg-gray-50"
          :disabled="!redeemCode"
          @click="runPreview"
        >
          Check it
        </button>
      </div>

      <div v-if="preview" class="mt-3 rounded bg-gray-50 p-3 text-sm">
        <p class="font-medium text-gray-900">
          {{ preview.issued_by_name }}
          <span v-if="preview.side === 'firm'">is asking for access to your records</span>
          <span v-else>is offering you access to {{ preview.entity_name }}</span>
        </p>
        <p v-if="preview.message" class="mt-1 italic text-gray-600">“{{ preview.message }}”</p>
        <p class="mt-2 text-gray-700"><strong>Statutory records:</strong> {{ preview.access_summary.secretarial }}</p>
        <p class="mt-1 text-gray-700"><strong>Accounts:</strong> {{ preview.access_summary.financial }}</p>
        <p class="mt-1 text-gray-700"><strong>Banking:</strong> {{ preview.access_summary.banking }}</p>
        <p
          v-for="w in preview.access_summary.warnings"
          :key="w"
          class="mt-2 rounded border border-amber-200 bg-amber-50 px-2 py-1 text-amber-900"
        >
          ⚠ {{ w }}
        </p>

        <label v-if="preview.needs_entity_choice" class="mt-3 block text-sm">
          <span class="mb-1 block text-gray-700">Which entity should they have access to?</span>
          <select v-model="redeemEntityId" class="rounded border border-gray-300 px-2 py-1.5">
            <option value="">Select…</option>
            <option v-for="e in entities" :key="e.id" :value="e.id">{{ e.entity_name }}</option>
          </select>
        </label>

        <label class="mt-3 block text-sm">
          <span class="mb-1 block text-gray-700">
            {{
              preview.side === "firm"
                ? "Firm users to give access to (optional — leave blank for the person at the firm who asked)"
                : "Colleagues to give access to as well (optional — leave blank for just you)"
            }}
          </span>
          <input
            v-model="redeemUserIds"
            class="w-full rounded border border-gray-300 px-2 py-1.5 font-mono text-xs"
          />
        </label>

        <button
          class="mt-3 rounded bg-blue-600 px-3 py-1.5 text-sm text-white hover:bg-blue-500 disabled:opacity-50"
          :disabled="redeeming || (preview.needs_entity_choice && !redeemEntityId)"
          @click="redeem"
        >
          {{ redeeming ? "Accepting…" : "Accept and start" }}
        </button>
      </div>
    </div>

    <!-- Accept records handed over by a firm -->
    <div v-if="showHandover" class="mb-6 rounded-lg border border-gray-300 bg-white p-4">
      <h2 class="mb-1 text-sm font-semibold text-gray-900">Accept records from a firm</h2>
      <p class="mb-3 max-w-2xl text-sm text-gray-600">
        If a firm has been keeping your statutory records for you, they can hand them to this account. Enter the
        code they gave you to see exactly what would arrive. Nothing changes until you accept.
      </p>
      <div class="flex flex-wrap items-end gap-2">
        <label class="text-sm">
          <span class="mb-1 block text-gray-700">Hand-over code</span>
          <input
            v-model="handoverCode"
            class="rounded border border-gray-300 px-2 py-1.5 font-mono tracking-widest"
            placeholder="ABCD-EFGH-JKLM"
          />
        </label>
        <button
          class="rounded border border-gray-300 px-3 py-1.5 text-sm text-gray-700 hover:bg-gray-50"
          :disabled="!handoverCode"
          @click="previewHandover"
        >
          Check it
        </button>
      </div>

      <div v-if="handoverPreview" class="mt-3 rounded bg-gray-50 p-3 text-sm">
        <p class="font-medium text-gray-900">
          {{ handoverPreview.from_name ?? "A firm" }} is handing over the records of
          {{ handoverPreview.entity_name }}
        </p>
        <p v-if="handoverPreview.message" class="mt-1 italic text-gray-600">“{{ handoverPreview.message }}”</p>
        <p v-if="handoverCounts.length" class="mt-2 text-gray-700">
          <strong>What arrives:</strong>
          {{ handoverCounts.map(([label, n]) => `${n} ${label}`).join(" · ") }}
        </p>
        <p class="mt-2 text-gray-700">
          <strong>Afterwards:</strong> {{ handoverPreview.access_summary }}
        </p>
        <p
          v-if="handoverPreview.warning"
          class="mt-2 rounded border border-amber-200 bg-amber-50 px-2 py-1 text-amber-900"
        >
          ⚠ {{ handoverPreview.warning }}
        </p>
        <p class="mt-2 text-xs text-gray-500">
          Offer expires {{ handoverPreview.expires_at.slice(0, 10) }}. This cannot be undone from the firm's side
          once you accept, and everything moves together or not at all.
        </p>
        <button
          class="mt-3 rounded bg-blue-600 px-3 py-1.5 text-sm text-white hover:bg-blue-500 disabled:opacity-50"
          :disabled="handoverBusy || !!handoverPreview.warning"
          @click="acceptHandover"
        >
          {{ handoverBusy ? "Moving records…" : "Accept these records" }}
        </button>
      </div>

      <div v-if="handoverDone" class="mt-3 rounded border border-green-300 bg-green-50 p-3 text-sm text-green-900">
        <p class="font-medium">{{ handoverDone.message }}</p>
        <p class="mt-1 text-green-800">
          {{ handoverDone.persons_copied + handoverDone.persons_reused }} people and
          {{ handoverDone.attachments }} attachments came with it. You can find it under your entities.
        </p>
      </div>
    </div>

    <!-- Outstanding invitations -->
    <template v-if="pendingInvitations.length">
      <h2 class="mb-2 text-sm font-semibold text-gray-900">Invitations waiting to be used</h2>
      <div class="mb-6 overflow-hidden rounded-lg border border-gray-200 bg-white shadow-sm">
        <table class="min-w-full divide-y divide-gray-200 text-sm">
          <thead class="bg-gray-50 text-left text-xs uppercase tracking-wide text-gray-500">
            <tr>
              <th class="px-3 py-2">Direction</th>
              <th class="px-3 py-2">Entity</th>
              <th class="px-3 py-2">Accounts access</th>
              <th class="px-3 py-2">Expires</th>
              <th class="px-3 py-2"></th>
            </tr>
          </thead>
          <tbody class="divide-y divide-gray-100">
            <tr v-for="i in pendingInvitations" :key="i.id" class="hover:bg-gray-50">
              <td class="px-3 py-2 text-gray-600">
                {{ i.side === "client" ? "Offered to a firm" : "Requested from a client" }}
              </td>
              <td class="px-3 py-2 text-gray-900">{{ i.entity_name ?? "— their choice" }}</td>
              <td class="px-3 py-2 text-gray-600">{{ ACCESS_LABEL[i.financial_access] }}</td>
              <td class="px-3 py-2 text-gray-600">{{ i.expires_at.slice(0, 10) }}</td>
              <td class="px-3 py-2 text-right">
                <button class="text-sm text-red-700 hover:underline" @click="withdraw(i)">
                  Withdraw
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>

    <h2 class="mb-2 text-sm font-semibold text-gray-900">Firms you have given access to</h2>
    <p
      v-if="!granted.length"
      class="mb-6 rounded border border-gray-200 bg-white p-4 text-sm text-gray-500"
    >
      Nobody outside your account can see your statutory records.
    </p>
    <div v-else class="mb-6 space-y-3">
      <div
        v-for="e in granted"
        :key="e.id"
        class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm"
      >
        <div class="flex flex-wrap items-start justify-between gap-2">
          <div>
            <p class="font-medium text-gray-900">
              {{ e.firm_name }}
              <span class="ml-1 rounded px-1.5 py-0.5 text-xs" :class="STATUS_TONE[e.status]">
                {{ e.status }}
              </span>
              <span v-if="e.initiated_by === 'firm'" class="ml-1 text-xs font-normal text-gray-500">
                · they asked
              </span>
            </p>
            <p class="text-sm text-gray-500">
              for {{ e.entity_name }} · {{ ACCESS_LABEL[e.financial_access] }}
              <span v-if="e.include_banking"> · includes banking</span>
            </p>
          </div>
          <div class="flex gap-2">
            <button
              v-if="e.status === 'pending'"
              class="rounded bg-blue-600 px-3 py-1.5 text-sm text-white hover:bg-blue-500"
              @click="activate(e)"
            >
              Activate
            </button>
            <button
              v-if="e.status === 'active'"
              class="rounded border border-orange-300 px-3 py-1.5 text-sm text-orange-800 hover:bg-orange-50"
              @click="suspend(e)"
            >
              Pause
            </button>
            <button
              v-if="e.status === 'suspended'"
              class="rounded border border-green-400 px-3 py-1.5 text-sm text-green-800 hover:bg-green-50"
              @click="resume(e)"
            >
              Resume
            </button>
            <button
              v-if="e.status !== 'ended'"
              class="rounded border border-red-300 px-3 py-1.5 text-sm text-red-700 hover:bg-red-50"
              @click="end(e)"
            >
              Revoke
            </button>
          </div>
        </div>

        <div v-if="summaries[e.id]" class="mt-3 rounded bg-gray-50 p-3 text-sm">
          <p class="text-gray-700">
            <strong>Statutory records:</strong> {{ summaries[e.id].secretarial }}
          </p>
          <p class="mt-1 text-gray-700"><strong>Accounts:</strong> {{ summaries[e.id].financial }}</p>
          <p class="mt-1 text-gray-700"><strong>Banking:</strong> {{ summaries[e.id].banking }}</p>
          <p
            v-for="w in summaries[e.id].warnings"
            :key="w"
            class="mt-2 rounded border border-amber-200 bg-amber-50 px-2 py-1 text-amber-900"
          >
            ⚠ {{ w }}
          </p>
        </div>

        <p v-if="e.status === 'suspended'" class="mt-2 text-xs text-orange-800">
          Paused{{ e.suspended_reason ? `: ${e.suspended_reason}` : "" }}. They have no access until
          you resume.
        </p>
        <p v-if="e.ended_reason" class="mt-2 text-xs text-gray-500">Ended: {{ e.ended_reason }}</p>

        <button class="mt-3 text-sm text-blue-700 hover:underline" @click="toggleActivity(e)">
          {{ showActivity === e.id ? "Hide" : "What have they been doing?" }}
        </button>
        <div v-if="showActivity === e.id" class="mt-2 rounded border border-gray-200 bg-white">
          <p
            v-if="!activity[e.id]?.length"
            class="p-3 text-sm text-gray-500"
          >
            Nothing recorded yet.
          </p>
          <table v-else class="min-w-full divide-y divide-gray-100 text-sm">
            <tbody class="divide-y divide-gray-100">
              <tr v-for="(row, i) in activity[e.id]" :key="i">
                <td class="whitespace-nowrap px-3 py-1.5 text-gray-500">
                  {{ row.at.slice(0, 16).replace("T", " ") }}
                </td>
                <td class="px-3 py-1.5 text-gray-700">
                  {{ ACTION_WORD[row.action] ?? row.action.toLowerCase() }}
                  <span class="font-medium text-gray-900">{{ row.what }}</span>
                </td>
              </tr>
            </tbody>
          </table>
          <p class="border-t border-gray-100 px-3 py-2 text-xs text-gray-500">
            Reading your books is recorded as one entry per area per 15 minutes, not one
            per row — enough to answer “did they go in”, without a log nobody can read.
          </p>
        </div>
      </div>
    </div>

    <h2 class="mb-2 text-sm font-semibold text-gray-900">Clients who have given you access</h2>
    <p v-if="!held.length" class="rounded border border-gray-200 bg-white p-4 text-sm text-gray-500">
      No client has granted you access yet. Use <strong>Ask a client for access</strong> to send one
      an invitation code.
    </p>
    <div v-else class="overflow-hidden rounded-lg border border-gray-200 bg-white shadow-sm">
      <table class="min-w-full divide-y divide-gray-200 text-sm">
        <thead class="bg-gray-50 text-left text-xs uppercase tracking-wide text-gray-500">
          <tr>
            <th class="px-3 py-2">Client</th>
            <th class="px-3 py-2">Granted by</th>
            <th class="px-3 py-2">Accounts access</th>
            <th class="px-3 py-2">Status</th>
          </tr>
        </thead>
        <tbody class="divide-y divide-gray-100">
          <tr v-for="e in held" :key="e.id" class="hover:bg-gray-50">
            <td class="px-3 py-2 font-medium text-gray-900">{{ e.entity_name }}</td>
            <td class="px-3 py-2 text-gray-600">{{ e.client_name }}</td>
            <td class="px-3 py-2 text-gray-600">{{ ACCESS_LABEL[e.financial_access] }}</td>
            <td class="px-3 py-2">
              <span class="rounded px-1.5 py-0.5 text-xs" :class="STATUS_TONE[e.status]">
                {{ e.status }}
              </span>
              <span v-if="e.status === 'suspended'" class="ml-2 text-xs text-orange-800">
                paused by the client
              </span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
