<script setup lang="ts">
// Who at the client can see their own records, and the MCA imports that saved
// somebody typing them.
//
// Two features on one screen because they are the same job from a practice's point
// of view: getting a client set up. One ends the "where do we stand?" phone call,
// the other ends re-typing forty companies out of a spreadsheet.
import { computed, ref } from "vue";
import { api } from "@/api/client";
import { useSecretarialStore } from "@/stores/secretarial";
import type { ErrorEnvelope, ListResponse } from "@/types/core";
import type { ClientPortalUser, McaSnapshot } from "@/types/secretarial";

const store = useSecretarialStore();
const users = ref<ClientPortalUser[]>([]);
const snapshots = ref<McaSnapshot[]>([]);
const loading = ref(false);
const error = ref<ErrorEnvelope | null>(null);
const notice = ref<string | null>(null);

const invite = ref({ email: "", full_name: "", role_label: "" });
const issuedLink = ref<string | null>(null);

const importKind = ref<"director_data" | "company_master">("director_data");
const importResult = ref<Record<string, unknown> | null>(null);
const importing = ref(false);

const entityId = computed(() => store.entityId);

function envelope(e: unknown): ErrorEnvelope {
  return (e as { response?: { data: ErrorEnvelope } }).response?.data ?? (e as ErrorEnvelope);
}

async function load(): Promise<void> {
  if (!entityId.value) return;
  loading.value = true;
  error.value = null;
  try {
    users.value = (
      await api.get<ClientPortalUser[]>("/secretarial/client-portal/users", {
        params: { entity_id: entityId.value },
      })
    ).data;
    snapshots.value = (
      await api.get<ListResponse<McaSnapshot>>("/secretarial/mca/snapshots", {
        params: { page_size: 25 },
      })
    ).data.items;
  } catch (e) {
    error.value = envelope(e);
  } finally {
    loading.value = false;
  }
}

async function sendInvite(): Promise<void> {
  error.value = null;
  issuedLink.value = null;
  try {
    const resp = await api.post<{ link: string }>("/secretarial/client-portal/users", {
      entity_id: entityId.value,
      email: invite.value.email,
      full_name: invite.value.full_name || null,
      role_label: invite.value.role_label || null,
    });
    issuedLink.value = resp.data.link;
    invite.value = { email: "", full_name: "", role_label: "" };
    await load();
  } catch (e) {
    error.value = envelope(e);
  }
}

async function revoke(user: ClientPortalUser): Promise<void> {
  if (!window.confirm(`Withdraw ${user.email}'s access? Their link stops working immediately.`))
    return;
  error.value = null;
  try {
    await api.post(`/secretarial/client-portal/users/${user.id}/revoke`);
    await load();
  } catch (e) {
    error.value = envelope(e);
  }
}

async function onFile(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  if (!file) return;
  importing.value = true;
  error.value = null;
  importResult.value = null;
  notice.value = null;
  try {
    const buffer = await file.arrayBuffer();
    // btoa over a binary string: the API takes base64 in a JSON body, matching
    // every other import surface in this product rather than adding multipart
    // for one screen.
    let binary = "";
    const bytes = new Uint8Array(buffer);
    for (let i = 0; i < bytes.length; i += 1) binary += String.fromCharCode(bytes[i]);
    const snapshot = (
      await api.post<McaSnapshot>("/secretarial/mca/import", {
        kind: importKind.value,
        content_base64: btoa(binary),
        file_name: file.name,
        entity_id: importKind.value === "company_master" ? entityId.value : null,
      })
    ).data;
    notice.value = `Read ${snapshot.row_count} row${snapshot.row_count === 1 ? "" : "s"} from ${file.name}. Nothing has been changed yet.`;
    await load();
  } catch (e) {
    error.value = envelope(e);
  } finally {
    importing.value = false;
    input.value = "";
  }
}

async function apply(snapshot: McaSnapshot): Promise<void> {
  error.value = null;
  try {
    const path =
      snapshot.kind === "director_data"
        ? `/secretarial/mca/snapshots/${snapshot.id}/apply-directors`
        : `/secretarial/mca/snapshots/${snapshot.id}/apply-company`;
    const body =
      snapshot.kind === "director_data" ? {} : { entity_id: entityId.value, overwrite: false };
    importResult.value = (await api.post<Record<string, unknown>>(path, body)).data;
    await load();
  } catch (e) {
    error.value = envelope(e);
  }
}

async function copy(text: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    // Clipboard access is refused in plenty of ordinary situations. The link is on
    // screen regardless.
  }
}

(async () => {
  await store.load();
  await load();
})();
</script>

<template>
  <div>
    <div class="mb-4">
      <h1 class="text-xl font-semibold text-gray-900">Client access & MCA data</h1>
      <p class="max-w-3xl text-sm text-gray-500">
        Give someone at the client read-only sight of their own position, and bring MCA
        data in from an export instead of re-typing it.
      </p>
    </div>

    <p v-if="error" class="mb-3 rounded border border-red-200 bg-red-50 p-3 text-sm text-red-700">
      {{ error.detail }}
    </p>
    <p v-if="notice" class="mb-3 rounded border border-blue-200 bg-blue-50 p-3 text-sm text-blue-800">
      {{ notice }}
    </p>
    <p v-if="!entityId" class="rounded border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
      Pick a client first — both of these are scoped to one entity.
    </p>

    <template v-else>
      <!-- Portal access -->
      <h2 class="mb-2 text-sm font-semibold text-gray-900">Who can see this client's records</h2>
      <div class="mb-3 rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
        <p class="mb-3 text-sm text-gray-600">
          No account is created — no password, no role, nothing they can change. A link
          scoped to this one entity that expires in 30 days.
        </p>
        <div class="grid gap-2 sm:grid-cols-4">
          <input
            v-model="invite.email"
            placeholder="Email"
            class="rounded border border-gray-300 px-2 py-1.5 text-sm sm:col-span-2"
          />
          <input
            v-model="invite.full_name"
            placeholder="Name"
            class="rounded border border-gray-300 px-2 py-1.5 text-sm"
          />
          <input
            v-model="invite.role_label"
            placeholder="Their role (optional)"
            class="rounded border border-gray-300 px-2 py-1.5 text-sm"
          />
        </div>
        <button
          class="mt-3 rounded bg-blue-600 px-3 py-1.5 text-sm text-white hover:bg-blue-500 disabled:opacity-50"
          :disabled="!invite.email"
          @click="sendInvite"
        >
          Create link
        </button>

        <div v-if="issuedLink" class="mt-3 rounded border border-green-300 bg-green-50 p-3">
          <p class="text-sm text-gray-700">Send them this. It is shown once.</p>
          <div class="mt-2 flex flex-wrap items-center gap-2">
            <code class="break-all rounded bg-white px-2 py-1 text-xs">{{ issuedLink }}</code>
            <button
              class="rounded border border-gray-300 px-2 py-1 text-xs hover:bg-white"
              @click="copy(issuedLink)"
            >
              Copy
            </button>
          </div>
        </div>
      </div>

      <div
        v-if="users.length"
        class="mb-6 overflow-hidden rounded-lg border border-gray-200 bg-white shadow-sm"
      >
        <table class="min-w-full divide-y divide-gray-200 text-sm">
          <thead class="bg-gray-50 text-left text-xs uppercase tracking-wide text-gray-500">
            <tr>
              <th class="px-3 py-2">Who</th>
              <th class="px-3 py-2">Last looked</th>
              <th class="px-3 py-2">Status</th>
              <th class="px-3 py-2"></th>
            </tr>
          </thead>
          <tbody class="divide-y divide-gray-100">
            <tr v-for="u in users" :key="u.id">
              <td class="px-3 py-2">
                <span class="text-gray-900">{{ u.full_name ?? u.email }}</span>
                <span class="block text-xs text-gray-500">
                  {{ u.email }}<span v-if="u.role_label"> · {{ u.role_label }}</span>
                </span>
              </td>
              <td class="px-3 py-2 text-gray-600">
                {{ u.last_seen_at ? u.last_seen_at.slice(0, 10) : "never" }}
              </td>
              <td class="px-3 py-2">
                <span
                  class="rounded px-1.5 py-0.5 text-xs"
                  :class="u.is_active ? 'bg-green-100 text-green-800' : 'bg-gray-100 text-gray-500'"
                >
                  {{ u.is_active ? "active" : "withdrawn" }}
                </span>
              </td>
              <td class="px-3 py-2 text-right">
                <button
                  v-if="u.is_active"
                  class="text-sm text-red-700 hover:underline"
                  @click="revoke(u)"
                >
                  Withdraw
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else class="mb-6 rounded border border-gray-200 bg-white p-4 text-sm text-gray-500">
        Nobody at this client can see their records yet.
      </p>

      <!-- MCA import -->
      <h2 class="mb-2 text-sm font-semibold text-gray-900">Bring in MCA data</h2>
      <div class="mb-3 rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
        <p class="mb-3 text-sm text-gray-600">
          Reading a file only records what it said. Applying it to your records is a
          second step, so nothing you maintain by hand is overwritten by a file whose
          vintage nobody is sure of.
        </p>
        <div class="flex flex-wrap items-center gap-2">
          <select v-model="importKind" class="rounded border border-gray-300 px-2 py-1.5 text-sm">
            <option value="director_data">MCA Director Data export</option>
            <option value="company_master">Company master sheet</option>
          </select>
          <input
            type="file"
            accept=".xlsx,.xls,.csv"
            class="text-sm"
            :disabled="importing"
            @change="onFile"
          />
          <span v-if="importing" class="text-sm text-gray-500">Reading…</span>
        </div>
      </div>

      <div
        v-if="importResult"
        class="mb-3 rounded border border-gray-200 bg-gray-50 p-3 text-sm text-gray-700"
      >
        <p v-for="(value, key) in importResult" :key="key">
          <span class="text-gray-500">{{ String(key).replace(/_/g, " ") }}:</span>
          {{ Array.isArray(value) ? (value.length ? value.join(", ") : "none") : value }}
        </p>
      </div>

      <div
        v-if="snapshots.length"
        class="overflow-hidden rounded-lg border border-gray-200 bg-white shadow-sm"
      >
        <table class="min-w-full divide-y divide-gray-200 text-sm">
          <thead class="bg-gray-50 text-left text-xs uppercase tracking-wide text-gray-500">
            <tr>
              <th class="px-3 py-2">Captured</th>
              <th class="px-3 py-2">What</th>
              <th class="px-3 py-2">Rows</th>
              <th class="px-3 py-2">Applied</th>
              <th class="px-3 py-2"></th>
            </tr>
          </thead>
          <tbody class="divide-y divide-gray-100">
            <tr v-for="s in snapshots" :key="s.id">
              <td class="px-3 py-2 text-gray-600">{{ s.captured_at.slice(0, 10) }}</td>
              <td class="px-3 py-2 text-gray-900">
                {{ s.kind === "director_data" ? "Director data" : "Company master" }}
                <span class="block text-xs text-gray-500">{{ s.file_name ?? s.source }}</span>
              </td>
              <td class="px-3 py-2 text-gray-600">{{ s.row_count }}</td>
              <td class="px-3 py-2 text-gray-600">
                {{ s.applied_at ? s.applied_at.slice(0, 10) : "not yet" }}
              </td>
              <td class="px-3 py-2 text-right">
                <button class="text-sm text-blue-700 hover:underline" @click="apply(s)">
                  {{ s.applied_at ? "Apply again" : "Apply" }}
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
  </div>
</template>
