<script setup lang="ts">
// What the nightly reminder job will do, and what it already did, for the selected company.
// The lead times and who is told are account-wide module settings. The client hears about each
// filing ahead of its due date; staff (the row's assignee, the task holder, the person responsible
// on the practice roster, extra addresses) get one digest a day and are chased while a row is
// overdue. Nothing here sends anything.
import { computed, ref, watch } from "vue";
import { RouterLink } from "vue-router";
import { api } from "@/api/client";
import { useSecretarialStore } from "@/stores/secretarial";
import type { ErrorEnvelope } from "@/types/core";

interface Upcoming {
  item_id: string;
  title: string;
  form_code: string | null;
  fy: string;
  due_on: string;
  days_to_due: number;
  status: string;
  next_reminder_on: string | null;
  next_is_overdue_chase?: boolean;
  already_sent_days: number[];
  recipients?: { email: string; name: string | null; role: string; why: string }[];
}
interface Preferences {
  client: boolean;
  assignee: boolean;
  task_assignee: boolean;
  reviewer: boolean;
  extra_emails: string[];
  overdue_chase_days: number;
}
interface Sent {
  title: string;
  due_on: string;
  offset_days: number;
  sent_at: string | null;
  sent_to: string[];
  status: string;
  error_message: string | null;
}
interface Overview {
  offsets: number[];
  offsets_are_default: boolean;
  recipient: string | null;
  preferences?: Preferences;
  rows_with_no_one_to_tell?: number;
  upcoming: Upcoming[];
  history: Sent[];
}

const store = useSecretarialStore();
const data = ref<Overview | null>(null);
const loading = ref(false);
const saving = ref(false);
const saved = ref(false);
const error = ref<ErrorEnvelope | null>(null);
const offsetsText = ref("");
const prefs = ref<Preferences>({
  client: true,
  assignee: true,
  task_assignee: true,
  reviewer: true,
  extra_emails: [],
  overdue_chase_days: 7,
});
const extraText = ref("");
const PREF_LABELS: [keyof Preferences, string][] = [
  ["client", "The company's reminder address, one email per filing"],
  ["assignee", "Whoever the calendar row is assigned to"],
  ["task_assignee", "Whoever holds the open task for the row"],
  ["reviewer", "The person responsible for the client on the practice roster"],
];

const withReminder = computed(() => (data.value?.upcoming ?? []).filter((u) => u.next_reminder_on));

async function load(): Promise<void> {
  if (!store.entityId) return;
  loading.value = true;
  error.value = null;
  try {
    data.value = (
      await api.get<Overview>("/secretarial/compliance/reminders", { params: { entity_id: store.entityId } })
    ).data;
    offsetsText.value = data.value.offsets.join(", ");
    if (data.value.preferences) {
      prefs.value = { ...data.value.preferences };
      extraText.value = data.value.preferences.extra_emails.join(", ");
    }
  } catch (e) {
    error.value = (e as { response?: { data: ErrorEnvelope } }).response?.data ?? (e as ErrorEnvelope);
  } finally {
    loading.value = false;
  }
}

async function saveOffsets(): Promise<void> {
  const nums = offsetsText.value
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean)
    .map(Number);
  if (!nums.length || nums.some((n) => !Number.isInteger(n) || n < 0 || n > 365)) {
    error.value = { detail: "Enter whole days between 0 and 365, separated by commas, for example 30, 14, 7, 1." } as ErrorEnvelope;
    return;
  }
  saving.value = true;
  error.value = null;
  try {
    await api.patch("/secretarial/settings", { reminder_offsets: [...new Set(nums)].sort((a, b) => b - a) });
    saved.value = true;
    setTimeout(() => (saved.value = false), 2500);
    await load();
  } catch (e) {
    error.value = (e as { response?: { data: ErrorEnvelope } }).response?.data ?? (e as ErrorEnvelope);
  } finally {
    saving.value = false;
  }
}

async function savePrefs(): Promise<void> {
  const extra = extraText.value
    .split(/[,;\s]+/)
    .map((s) => s.trim())
    .filter(Boolean);
  saving.value = true;
  error.value = null;
  try {
    await api.patch("/secretarial/settings", { reminder_recipients: { ...prefs.value, extra_emails: extra } });
    saved.value = true;
    setTimeout(() => (saved.value = false), 2500);
    await load();
  } catch (e) {
    error.value = (e as { response?: { data: ErrorEnvelope } }).response?.data ?? (e as ErrorEnvelope);
  } finally {
    saving.value = false;
  }
}

watch(() => store.entityId, load);
(async () => {
  await store.load();
  await load();
})();
</script>

<template>
  <div class="max-w-5xl">
    <div class="mb-4">
      <h1 class="text-xl font-semibold text-gray-900">Reminders</h1>
      <p class="max-w-3xl text-sm text-gray-500">
        Every night the system tells the people working on each open filing a set number of days before
        it is due, and keeps chasing staff while it is overdue. Staff get one digest a day; the client's
        address gets one email per filing. This page shows who is told, when, and what has gone out.
      </p>
      <p class="mt-2 max-w-3xl rounded border border-blue-200 bg-blue-50 p-2 text-sm text-blue-900" data-testid="reminders-moved-note">
        Staff now hear about filings under Notifications (the bell), and by email right away or in their daily
        summary as each person chooses in
        <RouterLink to="/notifications/settings?type=cosec.filing_due" class="underline">My reminders</RouterLink>.
        Which reminders are compulsory for a role is set in
        <RouterLink to="/settings/reminders" class="underline">Settings → Reminders</RouterLink>.
        The client's emails below are unchanged.
      </p>
    </div>

    <p v-if="error" class="mb-3 rounded border border-red-200 bg-red-50 p-3 text-sm text-red-800">{{ error.detail }}</p>
    <p v-if="saved" class="mb-3 rounded border border-green-200 bg-green-50 p-2 text-sm text-green-800">Saved.</p>
    <p v-if="loading" class="text-sm text-gray-500">Loading…</p>

    <template v-if="data">
      <div class="mb-4 grid gap-3 md:grid-cols-2">
        <div class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
          <p class="text-xs font-semibold uppercase text-gray-400">Who is told</p>
          <label v-for="[key, label] in PREF_LABELS" :key="key" class="mt-1 flex items-start gap-2 text-sm text-gray-800">
            <input v-model="prefs[key]" type="checkbox" class="mt-0.5" />
            <span>
              {{ label }}
              <template v-if="key === 'client'">
                <span v-if="data.recipient" class="text-xs text-gray-500">({{ data.recipient }})</span>
                <RouterLink v-else to="/secretarial/company" class="text-xs text-blue-600 hover:underline">none on file: add one</RouterLink>
              </template>
            </span>
          </label>
          <label class="mt-2 block text-xs text-gray-500">Also tell (addresses, comma separated)</label>
          <input v-model="extraText" class="w-full rounded border border-gray-300 px-2 py-1 text-sm" placeholder="partner@firm.example" />
          <label class="mt-2 block text-xs text-gray-500">Chase staff every so many days while a row is overdue (0 = never)</label>
          <div class="flex items-center gap-2">
            <input v-model.number="prefs.overdue_chase_days" type="number" min="0" max="90" class="w-20 rounded border border-gray-300 px-2 py-1 text-sm" />
            <button class="rounded bg-gray-800 px-3 py-1.5 text-sm text-white hover:bg-gray-700" :disabled="saving" @click="savePrefs">
              {{ saving ? "Saving…" : "Save" }}
            </button>
          </div>
          <p v-if="data.rows_with_no_one_to_tell" class="mt-2 text-xs text-amber-800">
            {{ data.rows_with_no_one_to_tell }} filing(s) with a reminder coming have no one to tell. Assign them, or add an address.
          </p>
        </div>
        <div class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
          <p class="text-xs font-semibold uppercase text-gray-400">
            Days before the due date <span v-if="data.offsets_are_default" class="normal-case text-gray-400">(standard)</span>
          </p>
          <div class="mt-1 flex items-center gap-2">
            <input v-model="offsetsText" class="w-40 rounded border border-gray-300 px-2 py-1.5 text-sm" @keyup.enter="saveOffsets" />
            <button class="rounded bg-gray-800 px-3 py-1.5 text-sm text-white hover:bg-gray-700" :disabled="saving" @click="saveOffsets">
              {{ saving ? "Saving…" : "Save" }}
            </button>
          </div>
          <p class="mt-1 text-xs text-gray-500">Applies to every company in this account.</p>
        </div>
      </div>

      <h2 class="mb-2 text-sm font-semibold text-gray-900">Coming up</h2>
      <div class="mb-6 overflow-x-auto rounded-lg border border-gray-200 bg-white shadow-sm">
        <table class="w-full text-sm">
          <thead class="bg-gray-50 text-left text-xs text-gray-500">
            <tr><th class="px-3 py-2">Filing</th><th>Year</th><th>Due</th><th>Next reminder</th><th>Who</th><th>Already sent</th></tr>
          </thead>
          <tbody class="divide-y divide-gray-100">
            <tr v-for="u in withReminder" :key="u.item_id">
              <td class="px-3 py-2">{{ u.title }}<span v-if="u.form_code" class="ml-1 text-xs text-gray-400">{{ u.form_code }}</span></td>
              <td class="text-xs text-gray-500">{{ u.fy }}</td>
              <td class="text-xs">{{ u.due_on }} <span class="text-gray-400">({{ u.days_to_due }}d)</span></td>
              <td class="text-xs font-medium text-gray-900">
                {{ u.next_reminder_on }}<span v-if="u.next_is_overdue_chase" class="ml-1 font-normal text-red-700">overdue chase</span>
              </td>
              <td class="text-xs text-gray-600">
                <span v-for="p in u.recipients ?? []" :key="p.email" class="block" :title="p.why">{{ p.name || p.email }}</span>
                <span v-if="!(u.recipients ?? []).length" class="text-amber-700">no one</span>
              </td>
              <td class="text-xs text-gray-500">{{ u.already_sent_days.length ? u.already_sent_days.map((d) => (d < 0 ? `${-d}d late` : `${d}d`)).join(", ") : "—" }}</td>
            </tr>
          </tbody>
        </table>
        <p v-if="!withReminder.length" class="p-4 text-center text-sm text-gray-400">No open filings have a reminder still to come.</p>
      </div>

      <h2 class="mb-2 text-sm font-semibold text-gray-900">Already sent</h2>
      <div class="overflow-x-auto rounded-lg border border-gray-200 bg-white shadow-sm">
        <table class="w-full text-sm">
          <thead class="bg-gray-50 text-left text-xs text-gray-500">
            <tr><th class="px-3 py-2">Filing</th><th>Due</th><th>Lead</th><th>Sent</th><th>To</th><th>Result</th></tr>
          </thead>
          <tbody class="divide-y divide-gray-100">
            <tr v-for="(h, i) in data.history" :key="i">
              <td class="px-3 py-2">{{ h.title }}</td>
              <td class="text-xs text-gray-500">{{ h.due_on }}</td>
              <td class="text-xs">{{ h.offset_days < 0 ? `${-h.offset_days}d late` : `${h.offset_days}d` }}</td>
              <td class="text-xs text-gray-500">{{ h.sent_at ? new Date(h.sent_at).toLocaleString() : "—" }}</td>
              <td class="text-xs text-gray-600">{{ h.sent_to.join(", ") || "—" }}</td>
              <td class="text-xs">
                <span :class="h.status === 'sent' ? 'text-green-700' : h.status === 'partial' ? 'text-amber-700' : 'text-red-700'">{{ h.status }}</span>
                <span v-if="h.error_message" class="ml-1 text-gray-500">{{ h.error_message }}</span>
              </td>
            </tr>
          </tbody>
        </table>
        <p v-if="!data.history.length" class="p-4 text-center text-sm text-gray-400">
          Nothing has been sent yet. The job runs nightly.
        </p>
      </div>
    </template>
  </div>
</template>
