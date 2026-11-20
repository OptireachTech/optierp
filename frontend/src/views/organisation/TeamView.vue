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
const added = ref<{ email: string; password: string } | null>(null);
const form = reactive({ first_name: "", last_name: "", email: "", password: "", profile: "" });

const profiles = computed(() => orgStore.org?.profiles ?? []);
const label = (key: string | null) => profiles.value.find((p) => p.key === key)?.label ?? "Custom";

function tempPassword(): string {
  const chars = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz23456789";
  let out = "";
  for (let i = 0; i < 10; i++) out += chars[Math.floor(Math.random() * chars.length)];
  return `${out}!7`;
}

function openAdd(): void {
  Object.assign(form, {
    first_name: "", last_name: "", email: "", password: tempPassword(),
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
    await api.post("/organisation/team", { ...form, last_name: form.last_name || null });
    added.value = { email: form.email, password: form.password };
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
              <button v-if="orgStore.isAdmin && !m.is_me" class="text-xs text-red-600 hover:underline" @click="remove(m)">Remove</button>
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
            <label class="text-sm sm:col-span-2"><span class="font-medium text-gray-700">Temporary password *</span>
              <input v-model="form.password" class="form-input mt-1 font-mono" /></label>
          </div>
          <p class="mt-2 text-xs text-gray-500">Pass the email and this password to them yourself. They sign in at the usual page.</p>
          <div class="mt-5 flex justify-end gap-3">
            <button class="rounded-md px-4 py-2 text-sm text-gray-700 hover:bg-gray-100" @click="showAdd = false">Cancel</button>
            <button class="btn-primary" :disabled="saving || !form.first_name || !form.email || form.password.length < 8"
                    data-testid="member-save" @click="add">{{ saving ? "Adding…" : "Add member" }}</button>
          </div>
        </template>
        <template v-else>
          <h2 class="text-lg font-semibold text-gray-900">Added</h2>
          <p class="mt-2 text-sm text-gray-700">Send them these sign-in details:</p>
          <div class="mt-3 rounded-md bg-gray-50 p-3 font-mono text-sm" data-testid="member-credentials">
            {{ added.email }}<br />{{ added.password }}
          </div>
          <div class="mt-5 flex justify-end"><button class="btn-primary" @click="showAdd = false">Done</button></div>
        </template>
      </div>
    </div>
  </div>
</template>
