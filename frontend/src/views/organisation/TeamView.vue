<script setup lang="ts">
// The organisation's people and their access profiles. Owner (business) or partner
// (practice) only. Profiles are bundles of roles — see backend app/services/organisation.py.
import { computed, onMounted, reactive, ref } from "vue";
import { api } from "@/api/client";
import { useOrganisationStore } from "@/stores/organisation";
import type { ErrorEnvelope } from "@/types/core";
import type { TeamMember } from "@/types/organisation";

const orgStore = useOrganisationStore();
const members = ref<TeamMember[]>([]);
const error = ref("");
const showAdd = ref(false);
const saving = ref(false);
const notice = ref("");
// Invited by email (the default, Phase 4) or given a temporary password to pass on.
const added = ref<{ email: string; password: string | null; sent: boolean | null } | null>(null);
const form = reactive({ first_name: "", last_name: "", email: "", password: "", profile: "", how: "invite" as "invite" | "password" });

const profiles = computed(() => orgStore.org?.profiles ?? []);
const label = (key: string | null) => profiles.value.find((p) => p.key === key)?.label ?? "Custom";

function tempPassword(): string {
  // Readable (no 0/O, 1/l/I) and from the browser's CSPRNG, not Math.random.
  const chars = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz23456789";
  const bytes = new Uint32Array(11);
  crypto.getRandomValues(bytes);
  const pick = (n: number) => chars[n % chars.length];
  const body = Array.from(bytes.slice(0, 10), pick).join("");
  return `${body.slice(0, 5)}-${body.slice(5)}!${bytes[10] % 10}`;
}

function openAdd(): void {
  Object.assign(form, {
    first_name: "", last_name: "", email: "", password: tempPassword(), how: "invite",
    profile: profiles.value.find((p) => !["owner", "partner"].includes(p.key))?.key ?? profiles.value[0]?.key ?? "",
  });
  added.value = null;
  showAdd.value = true;
}

async function load(): Promise<void> {
  error.value = "";
  try {
    await orgStore.load();
    members.value = (await api.get<TeamMember[]>("/organisation/team")).data;
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not load the team";
  }
}

async function add(): Promise<void> {
  saving.value = true;
  error.value = "";
  try {
    const invite = form.how === "invite";
    const created = (await api.post<TeamMember>("/organisation/team", {
      first_name: form.first_name, last_name: form.last_name || null, email: form.email, profile: form.profile,
      password: invite ? null : form.password,
    })).data;
    added.value = { email: form.email, password: invite ? null : form.password, sent: created.invite_sent ?? null };
    await load();
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not add the member";
  } finally {
    saving.value = false;
  }
}

async function change(m: TeamMember, profile: string): Promise<void> {
  try {
    await api.patch(`/organisation/team/${m.user_id}`, { profile });
    await load();
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not change access";
    await load();
  }
}

async function resendInvite(m: TeamMember): Promise<void> {
  error.value = "";
  notice.value = "";
  try {
    const r = (await api.post<TeamMember>(`/organisation/team/${m.user_id}/resend-invite`)).data;
    notice.value = r.invite_sent
      ? `We emailed ${m.full_name} a new invitation. Earlier invitation links no longer work.`
      : "The email could not be sent just now. Please try again in a few minutes.";
    await load();
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not send the invitation";
  }
}

// A member forgot their password: email them a link to choose a new one (Phase 4). Nothing
// changes until they use it.
async function sendResetLink(m: TeamMember): Promise<void> {
  error.value = "";
  notice.value = "";
  try {
    const sent = (await api.post<{ sent: boolean }>(`/organisation/team/${m.user_id}/send-reset-link`)).data.sent;
    notice.value = sent
      ? `We emailed ${m.full_name} a link to choose a new password. It works once, for one hour.`
      : "A link was sent a moment ago, or the email could not be sent. Try again in a few minutes.";
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not send the link";
  }
}

// Or, without email: a new temporary password. They are signed out everywhere and must
// choose their own at next sign-in.
const reset = ref<{ name: string; email: string; password: string } | null>(null);
async function resetPassword(m: TeamMember): Promise<void> {
  if (!confirm(`Give ${m.full_name} a new temporary password? They are signed out everywhere until they use it.`)) return;
  try {
    const r = (await api.post<{ email: string; temporary_password: string }>(
      `/organisation/team/${m.user_id}/reset-password`,
    )).data;
    reset.value = { name: m.full_name, email: r.email, password: r.temporary_password };
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not reset the password";
  }
}

async function remove(m: TeamMember): Promise<void> {
  if (!confirm(`Remove ${m.full_name}? They lose access here and to every client they work on.`)) return;
  try {
    await api.delete(`/organisation/team/${m.user_id}`);
    await load();
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not remove";
  }
}

onMounted(load);
</script>

<template>
  <div class="mx-auto max-w-5xl">
    <div class="mb-6 flex items-start justify-between gap-4">
      <div>
        <h1 class="text-2xl font-semibold text-gray-900">Team</h1>
        <p class="mt-1 text-sm text-gray-500">
          Who can sign in to {{ orgStore.org?.name }}, and what they can do.
          <template v-if="orgStore.isPractice"> Staff see only the clients you assign them on each client's page.</template>
        </p>
      </div>
      <button v-if="orgStore.isAdmin" class="btn-primary" data-testid="add-member" @click="openAdd">+ Add member</button>
    </div>
    <p v-if="error" class="mb-4 rounded-md bg-red-50 p-3 text-sm text-red-700">{{ error }}</p>
    <p v-if="notice" class="mb-4 rounded-md bg-green-50 p-3 text-sm text-green-800" data-testid="team-notice">{{ notice }}</p>

    <div class="mb-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
      <div v-for="p in profiles" :key="p.key" class="rounded-lg border border-gray-200 bg-white p-3">
        <div class="text-sm font-semibold text-gray-900">{{ p.label }}</div>
        <div class="mt-1 text-xs text-gray-500">{{ p.description }}</div>
      </div>
    </div>

    <div class="overflow-hidden rounded-xl border border-gray-200 bg-white">
      <table class="min-w-full divide-y divide-gray-200 text-sm">
        <thead class="bg-gray-50 text-left text-xs font-semibold uppercase text-gray-500">
          <tr><th class="px-4 py-3">Name</th><th class="px-4 py-3">Access</th>
            <th v-if="orgStore.isPractice" class="px-4 py-3">Clients</th><th class="px-4 py-3"></th></tr>
        </thead>
        <tbody class="divide-y divide-gray-100">
          <tr v-for="m in members" :key="m.user_id" :data-testid="`member-${m.email}`">
            <td class="px-4 py-3">
              <div class="font-medium text-gray-900">{{ m.full_name }} <span v-if="m.is_me" class="text-xs text-gray-400">(you)</span></div>
              <div class="text-xs text-gray-500">{{ m.email }}<span v-if="!m.is_active"> · disabled</span></div>
              <span v-if="m.invite_status" class="mt-1 inline-block rounded-full px-2 py-0.5 text-[11px] font-medium"
                    :class="m.invite_status === 'pending' ? 'bg-blue-100 text-blue-800' : 'bg-amber-100 text-amber-800'"
                    :data-testid="`invite-${m.email}`">
                {{ m.invite_status === "pending" ? "Invited, not joined yet" : "Invitation expired" }}
              </span>
            </td>
            <td class="px-4 py-3">
              <select v-if="orgStore.isAdmin && !m.is_me" :value="m.profile ?? ''" class="rounded border border-gray-300 px-2 py-1 text-sm"
                      @change="change(m, ($event.target as HTMLSelectElement).value)">
                <option v-if="!m.profile" value="">Custom roles</option>
                <option v-for="p in profiles" :key="p.key" :value="p.key">{{ p.label }}</option>
              </select>
              <span v-else>{{ label(m.profile) }}</span>
            </td>
            <td v-if="orgStore.isPractice" class="px-4 py-3 text-gray-700">{{ m.assigned_clients }}</td>
            <td class="px-4 py-3 text-right">
              <template v-if="orgStore.isAdmin && !m.is_me">
                <button v-if="m.invite_status" class="mr-4 text-xs text-primary hover:underline"
                        :data-testid="`resend-invite-${m.email}`" @click="resendInvite(m)">Resend invitation</button>
                <template v-else>
                  <button class="mr-4 text-xs text-primary hover:underline" :data-testid="`reset-link-${m.email}`"
                          @click="sendResetLink(m)">Email reset link</button>
                  <button class="mr-4 text-xs text-gray-600 hover:underline" :data-testid="`reset-${m.email}`"
                          @click="resetPassword(m)">Temporary password</button>
                </template>
                <button class="text-xs text-red-600 hover:underline" @click="remove(m)">Remove</button>
              </template>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <div v-if="showAdd" class="fixed inset-0 z-40 flex items-center justify-center bg-black/30 p-4" @click.self="showAdd = false">
      <div class="w-full max-w-lg rounded-xl bg-white p-6 shadow-xl">
        <template v-if="!added">
          <h2 class="text-lg font-semibold text-gray-900">Add a team member</h2>
          <div class="mt-4 grid gap-3 sm:grid-cols-2">
            <label class="text-sm"><span class="font-medium text-gray-700">First name *</span>
              <input v-model="form.first_name" class="form-input mt-1" data-testid="member-first" /></label>
            <label class="text-sm"><span class="font-medium text-gray-700">Last name</span>
              <input v-model="form.last_name" class="form-input mt-1" /></label>
            <label class="text-sm sm:col-span-2"><span class="font-medium text-gray-700">Email *</span>
              <input v-model="form.email" type="email" class="form-input mt-1" data-testid="member-email" /></label>
            <label class="text-sm sm:col-span-2"><span class="font-medium text-gray-700">Access *</span>
              <select v-model="form.profile" class="form-input mt-1" data-testid="member-profile">
                <option v-for="p in profiles" :key="p.key" :value="p.key">{{ p.label }} — {{ p.description }}</option>
              </select></label>
            <fieldset class="text-sm sm:col-span-2">
              <legend class="font-medium text-gray-700">How they get in</legend>
              <label class="mt-1 flex items-start gap-2">
                <input v-model="form.how" type="radio" value="invite" class="mt-1" data-testid="member-how-invite" />
                <span>Email them an invitation <span class="text-gray-500">(recommended): they choose their own
                  password from the link, valid 7 days</span></span>
              </label>
              <label class="mt-1 flex items-start gap-2">
                <input v-model="form.how" type="radio" value="password" class="mt-1" data-testid="member-how-password" />
                <span>Set a temporary password that you pass on yourself</span>
              </label>
            </fieldset>
            <label v-if="form.how === 'password'" class="text-sm sm:col-span-2">
              <span class="font-medium text-gray-700">Temporary password *</span>
              <input v-model="form.password" class="form-input mt-1 font-mono" data-testid="member-password" /></label>
          </div>
          <p v-if="form.how === 'password'" class="mt-2 text-xs text-gray-500">
            Pass the email and this password to them yourself. They sign in at the usual page and are
            asked to choose their own password straight away.
          </p>
          <div class="mt-5 flex justify-end gap-3">
            <button class="rounded-md px-4 py-2 text-sm text-gray-700 hover:bg-gray-100" @click="showAdd = false">Cancel</button>
            <button class="btn-primary"
                    :disabled="saving || !form.first_name || !form.email || (form.how === 'password' && form.password.length < 8)"
                    data-testid="member-save" @click="add">
              {{ saving ? "Adding…" : form.how === "invite" ? "Add and send invitation" : "Add member" }}</button>
          </div>
        </template>
        <template v-else-if="added.password">
          <h2 class="text-lg font-semibold text-gray-900">Added</h2>
          <p class="mt-2 text-sm text-gray-700">Send them these sign-in details:</p>
          <div class="mt-3 rounded-md bg-gray-50 p-3 font-mono text-sm" data-testid="member-credentials">
            {{ added.email }}<br />{{ added.password }}
          </div>
          <p class="mt-2 text-xs text-gray-500">They will be asked to choose their own password when they first sign in.</p>
          <div class="mt-5 flex justify-end"><button class="btn-primary" @click="showAdd = false">Done</button></div>
        </template>
        <template v-else>
          <h2 class="text-lg font-semibold text-gray-900">Invitation sent</h2>
          <p class="mt-2 text-sm text-gray-700" data-testid="member-invited">
            <template v-if="added.sent">We emailed <b>{{ added.email }}</b> an invitation. They choose their own password
              from the link and are signed in; nobody else ever sees it.</template>
            <template v-else>They were added, but the invitation email could not be sent just now. Use
              <b>Resend invitation</b> on their row in a few minutes.</template>
          </p>
          <div class="mt-5 flex justify-end"><button class="btn-primary" @click="showAdd = false">Done</button></div>
        </template>
      </div>
    </div>

    <div v-if="reset" class="fixed inset-0 z-40 flex items-center justify-center bg-black/30 p-4" @click.self="reset = null">
      <div class="w-full max-w-lg rounded-xl bg-white p-6 shadow-xl">
        <h2 class="text-lg font-semibold text-gray-900">New temporary password for {{ reset.name }}</h2>
        <p class="mt-2 text-sm text-gray-700">Send them these sign-in details. It is shown only once.</p>
        <div class="mt-3 rounded-md bg-gray-50 p-3 font-mono text-sm" data-testid="reset-credentials">
          {{ reset.email }}<br />{{ reset.password }}
        </div>
        <p class="mt-2 text-xs text-gray-500">They are signed out everywhere and choose their own password at next sign-in.</p>
        <div class="mt-5 flex justify-end"><button class="btn-primary" @click="reset = null">Done</button></div>
      </div>
    </div>
  </div>
</template>
