<script setup lang="ts">
// The approvals queue, and the switch that turns it on.
//
// Off by default and opted into, because a sole practitioner forced to find a
// second approver could never issue a CTC, and a control that has to be worked
// around is worse than no control.
//
// The one rule the screen has to make visible: you cannot approve your own
// request. The server enforces it on identity regardless of permissions, and the
// UI says so rather than letting someone press a button that will 403.
import { computed, ref } from "vue";
import { api } from "@/api/client";
import { useRowHighlight } from "@/composables/useRowHighlight";
import { useAuthStore } from "@/stores/auth";
import type { ErrorEnvelope, ListResponse } from "@/types/core";
import type { SecretarialApproval } from "@/types/secretarial";

useRowHighlight("approval");
const auth = useAuthStore();
const pending = ref<SecretarialApproval[]>([]);
const granted = ref<SecretarialApproval[]>([]);
const history = ref<SecretarialApproval[]>([]);
const gated = ref<string[]>([]);
const loading = ref(false);
const error = ref<ErrorEnvelope | null>(null);

// Mirrors models/secretarial/practice.py :: APPROVAL_ACTIONS. Worded for the
// person choosing, not for the code — "Certify a copy", not "ctc.issue".
const ACTIONS: { key: string; label: string; why: string }[] = [
  {
    key: "ctc.issue",
    label: "Certifying a copy",
    why: "A CTC goes into a bank's or a registrar's hands.",
  },
  {
    key: "filing.record",
    label: "Recording a filing",
    why: "Marks a statutory obligation as met, on the record.",
  },
  {
    key: "compliance.waive",
    label: "Waiving an obligation",
    why: "Says a requirement will not be met, deliberately.",
  },
  {
    key: "transfer.revert",
    label: "Reversing a share transfer",
    why: "Realigns the register of members after the fact.",
  },
  {
    key: "capital.approve",
    label: "Approving a capital event",
    why: "Allotments and dividends follow from it.",
  },
  {
    key: "entity.transfer_ownership",
    label: "Handing a client their records",
    why: "There is no undo on this one.",
  },
];

const ACTION_LABEL = computed(() =>
  Object.fromEntries(ACTIONS.map((a) => [a.key, a.label])) as Record<string, string>,
);

function envelope(e: unknown): ErrorEnvelope {
  return (e as { response?: { data: ErrorEnvelope } }).response?.data ?? (e as ErrorEnvelope);
}

async function load(): Promise<void> {
  loading.value = true;
  error.value = null;
  try {
    pending.value = (
      await api.get<ListResponse<SecretarialApproval>>("/secretarial/approvals", {
        params: { status: "pending", page_size: 100 },
      })
    ).data.items;
    // Approved but not yet relied on: the maker has been told yes and now has to go
    // and repeat the action. Approving does not replay it for them — see
    // services/secretarial/approvals.py for why.
    granted.value = (
      await api.get<ListResponse<SecretarialApproval>>("/secretarial/approvals", {
        params: { status: "approved", page_size: 100 },
      })
    ).data.items;
    history.value = [
      ...(
        await api.get<ListResponse<SecretarialApproval>>("/secretarial/approvals", {
          params: { status: "used", page_size: 25 },
        })
      ).data.items,
      ...(
        await api.get<ListResponse<SecretarialApproval>>("/secretarial/approvals", {
          params: { status: "rejected", page_size: 25 },
        })
      ).data.items,
    ].sort((a, b) => (a.creation < b.creation ? 1 : -1));
    gated.value = (
      await api.get<{ require_approval_for: string[] }>("/secretarial/approval-settings")
    ).data.require_approval_for;
  } catch (e) {
    error.value = envelope(e);
  } finally {
    loading.value = false;
  }
}

function isMine(a: SecretarialApproval): boolean {
  return !!auth.userId && a.requested_by === auth.userId;
}

async function decide(a: SecretarialApproval, approve: boolean): Promise<void> {
  let note: string | null = null;
  if (!approve) {
    note = window.prompt("Why is this being rejected? The maker needs to know what to change.");
    if (!note) return;
  }
  error.value = null;
  try {
    await api.post(`/secretarial/approvals/${a.id}/decide`, {
      approve,
      decision_note: note,
    });
    await load();
  } catch (e) {
    error.value = envelope(e);
  }
}

async function withdraw(a: SecretarialApproval): Promise<void> {
  error.value = null;
  try {
    await api.post(`/secretarial/approvals/${a.id}/withdraw`);
    await load();
  } catch (e) {
    error.value = envelope(e);
  }
}

async function toggleGate(action: string): Promise<void> {
  const next = gated.value.includes(action)
    ? gated.value.filter((a) => a !== action)
    : [...gated.value, action];
  error.value = null;
  try {
    gated.value = (
      await api.put<{ require_approval_for: string[] }>("/secretarial/approval-settings", {
        require_approval_for: next,
      })
    ).data.require_approval_for;
  } catch (e) {
    error.value = envelope(e);
  }
}

(async () => {
  await load();
})();
</script>

<template>
  <div>
    <div class="mb-4">
      <h1 class="text-xl font-semibold text-gray-900">Approvals</h1>
      <p class="max-w-3xl text-sm text-gray-500">
        A second pair of eyes on the handful of actions where a mistake leaves the
        building. Nothing here is on until you switch it on.
      </p>
    </div>

    <p v-if="error" class="mb-3 rounded border border-red-200 bg-red-50 p-3 text-sm text-red-700">
      {{ error.detail }}
    </p>
    <p v-if="loading" class="text-sm text-gray-500">Loading…</p>

    <h2 class="mb-2 text-sm font-semibold text-gray-900">Waiting for a decision</h2>
    <p
      v-if="!pending.length"
      class="mb-6 rounded border border-gray-200 bg-white p-4 text-sm text-gray-500"
    >
      Nothing is waiting.
    </p>
    <div v-else class="mb-6 space-y-2">
      <div
        v-for="a in pending"
        :key="a.id"
        :data-row-id="a.id"
        class="rounded-lg border border-amber-200 bg-white p-3 shadow-sm"
      >
        <p class="text-sm font-medium text-gray-900">
          {{ ACTION_LABEL[a.action] ?? a.action }}
        </p>
        <p v-if="a.summary" class="text-sm text-gray-600">{{ a.summary }}</p>
        <p class="mt-1 text-xs text-gray-500">
          Asked for {{ a.creation.slice(0, 16).replace("T", " ") }}
        </p>

        <div class="mt-2 flex flex-wrap gap-2">
          <template v-if="isMine(a)">
            <p class="text-sm text-gray-500">
              You asked for this, so someone else has to approve it. An approval you give
              yourself is not a second pair of eyes.
            </p>
            <button
              class="rounded border border-gray-300 px-2 py-1 text-sm text-gray-700 hover:bg-gray-50"
              @click="withdraw(a)"
            >
              Withdraw
            </button>
          </template>
          <template v-else>
            <button
              class="rounded bg-green-600 px-3 py-1.5 text-sm text-white hover:bg-green-500"
              @click="decide(a, true)"
            >
              Approve
            </button>
            <button
              class="rounded border border-red-300 px-3 py-1.5 text-sm text-red-700 hover:bg-red-50"
              @click="decide(a, false)"
            >
              Reject
            </button>
          </template>
        </div>
      </div>
    </div>

    <template v-if="granted.length">
      <h2 class="mb-2 text-sm font-semibold text-gray-900">Approved — ready to go ahead</h2>
      <div class="mb-6 space-y-2">
        <div
          v-for="a in granted"
          :key="a.id"
          :data-row-id="a.id"
          class="rounded-lg border border-green-200 bg-white p-3 shadow-sm"
        >
          <p class="text-sm font-medium text-gray-900">{{ ACTION_LABEL[a.action] ?? a.action }}</p>
          <p v-if="a.summary" class="text-sm text-gray-600">{{ a.summary }}</p>
          <p v-if="a.decision_note" class="mt-1 text-xs italic text-gray-500">
            “{{ a.decision_note }}”
          </p>
          <p class="mt-2 text-sm text-green-800">
            <template v-if="isMine(a)">
              You have the go-ahead. Repeat the action and it will go through — once.
            </template>
            <template v-else>Approved. The person who asked for it can now repeat the action.</template>
          </p>
        </div>
      </div>
    </template>

    <h2 class="mb-2 text-sm font-semibold text-gray-900">Which actions need approval</h2>
    <div class="mb-6 overflow-hidden rounded-lg border border-gray-200 bg-white shadow-sm">
      <label
        v-for="a in ACTIONS"
        :key="a.key"
        class="flex cursor-pointer items-start gap-3 border-b border-gray-100 p-3 last:border-0 hover:bg-gray-50"
      >
        <input
          type="checkbox"
          class="mt-0.5 rounded border-gray-300"
          :checked="gated.includes(a.key)"
          @change="toggleGate(a.key)"
        />
        <span class="text-sm">
          <span class="font-medium text-gray-900">{{ a.label }}</span>
          <span class="block text-gray-500">{{ a.why }}</span>
        </span>
      </label>
    </div>
    <p class="mb-6 text-xs text-gray-500">
      If you work alone, leave these off — a control you have to work around is worse than
      no control.
    </p>

    <template v-if="history.length">
      <h2 class="mb-2 text-sm font-semibold text-gray-900">Decided</h2>
      <div class="overflow-hidden rounded-lg border border-gray-200 bg-white shadow-sm">
        <table class="min-w-full divide-y divide-gray-200 text-sm">
          <tbody class="divide-y divide-gray-100">
            <tr v-for="a in history" :key="a.id">
              <td class="px-3 py-2 text-gray-900">{{ ACTION_LABEL[a.action] ?? a.action }}</td>
              <td class="px-3 py-2 text-gray-600">{{ a.summary }}</td>
              <td class="px-3 py-2">
                <span
                  class="rounded px-1.5 py-0.5 text-xs"
                  :class="
                    a.status === 'used' || a.status === 'approved'
                      ? 'bg-green-100 text-green-800'
                      : 'bg-red-100 text-red-800'
                  "
                >
                  {{ a.status === "used" ? "approved · done" : a.status }}
                </span>
              </td>
              <td class="px-3 py-2 text-xs text-gray-500">{{ a.decision_note }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
  </div>
</template>
