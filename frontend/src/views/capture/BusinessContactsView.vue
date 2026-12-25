<script setup lang="ts">
// People who are not (yet) a customer's or supplier's contact: leads and other business contacts,
// mostly arriving from captured visiting cards. Search, filter, add by hand, edit, delete.
import { onMounted, reactive, ref, watch } from "vue";
import { api } from "@/api/client";
import PaginationFooter from "@/components/shared/PaginationFooter.vue";
import { useList } from "@/composables/useList";
import type { ErrorEnvelope } from "@/types/core";
import type { BusinessContact, ContactRow } from "@/types/capture";

const { items, total, page, pageSize, loading, error, filters, fetchList, goToPage } = useList<ContactRow>("/business-contacts");
pageSize.value = 25;

const q = ref("");
const kind = ref<"" | "lead" | "other">("");
const withParties = ref(false);
let debounce: ReturnType<typeof setTimeout> | undefined;

function applyFilters(): void {
  filters.value = {
    q: q.value || undefined, kind: kind.value || undefined,
    include_party_contacts: withParties.value || undefined,
  };
  void goToPage(1);
}
watch(q, () => { clearTimeout(debounce); debounce = setTimeout(applyFilters, 300); });
watch([kind, withParties], applyFilters);

// ---- edit / add --------------------------------------------------------------
const emptyForm = () => ({
  name: "", kind: "other" as "lead" | "other", designation: "", company_name: "", mobile: "", phone: "",
  email: "", website: "", address: "", notes: "",
});
const form = reactive(emptyForm());
const editingId = ref<string | null>(null);
const open = ref(false);
const saving = ref(false);
const formError = ref<string | null>(null);
const dupes = ref<{ id: string; name: string; matched_on: string[] }[]>([]);

function startAdd(): void {
  Object.assign(form, emptyForm());
  editingId.value = null; formError.value = null; dupes.value = []; open.value = true;
}
async function startEdit(row: ContactRow): Promise<void> {
  if (row.source !== "business") return;
  const c = (await api.get<BusinessContact>(`/business-contacts/${row.id}`)).data;
  Object.assign(form, emptyForm(), Object.fromEntries(Object.entries(c).map(([k, v]) => [k, v ?? ""])));
  editingId.value = row.id; formError.value = null; dupes.value = []; open.value = true;
}
async function save(allowDuplicate = false): Promise<void> {
  saving.value = true; formError.value = null; dupes.value = [];
  try {
    const body = { ...form, allow_duplicate: allowDuplicate };
    if (editingId.value) await api.patch(`/business-contacts/${editingId.value}`, body);
    else await api.post("/business-contacts", body, { headers: { "Idempotency-Key": crypto.randomUUID() } });
    open.value = false;
    await fetchList();
  } catch (e) {
    const env = e as ErrorEnvelope & { duplicates?: typeof dupes.value };
    if (env.code === "ERR_DUPLICATE_CONTACT" && env.duplicates) dupes.value = env.duplicates;
    else formError.value = env.detail ?? "Could not save";
  } finally {
    saving.value = false;
  }
}
async function remove(row: ContactRow): Promise<void> {
  if (!window.confirm(`Delete ${row.name}?`)) return;
  try { await api.delete(`/business-contacts/${row.id}`); await fetchList(); } catch (e) { window.alert((e as ErrorEnvelope).detail); }
}

const SOURCE_LABEL = { business: "", customer: "Customer contact", supplier: "Supplier contact" } as const;
onMounted(() => void fetchList());
</script>

<template>
  <div class="mx-auto max-w-5xl">
    <div class="mb-4 flex flex-wrap items-end justify-between gap-3">
      <div>
        <router-link to="/captures" class="text-sm text-gray-500 hover:text-gray-800">← Capture inbox</router-link>
        <h1 class="text-xl font-semibold text-gray-900">Business contacts</h1>
        <p class="text-sm text-gray-500">{{ total }} on file</p>
      </div>
      <button class="btn-primary" data-testid="add-contact" @click="startAdd">Add contact</button>
    </div>

    <div class="mb-3 flex flex-wrap items-center gap-3">
      <input v-model="q" type="search" placeholder="Search name, company, phone, email…" class="form-input w-72" data-testid="contact-search" />
      <select v-model="kind" class="form-input w-40">
        <option value="">All</option><option value="lead">Leads</option><option value="other">Other contacts</option>
      </select>
      <label class="flex items-center gap-2 text-sm text-gray-600"><input v-model="withParties" type="checkbox" /> Include customer and supplier contacts</label>
    </div>

    <div v-if="error" class="rounded-md bg-red-50 p-3 text-sm text-red-700">{{ error.detail }}</div>
    <div class="overflow-hidden rounded-xl border border-gray-200 bg-white shadow-sm">
      <table class="min-w-full divide-y divide-gray-200 text-sm">
        <thead class="bg-gray-50 text-left text-xs uppercase tracking-wide text-gray-500">
          <tr><th class="px-4 py-2">Name</th><th class="px-4 py-2">Company</th><th class="px-4 py-2">Phone</th><th class="px-4 py-2">Email</th><th class="px-4 py-2" /></tr>
        </thead>
        <tbody class="divide-y divide-gray-100">
          <tr v-for="c in items" :key="c.source + c.id" :class="c.source === 'business' ? 'cursor-pointer hover:bg-gray-50' : ''" data-testid="contact-row" @click="startEdit(c)">
            <td class="px-4 py-3">
              <div class="font-medium text-gray-900">{{ c.name }}</div>
              <div class="text-xs text-gray-500">{{ c.designation }}</div>
            </td>
            <td class="px-4 py-3 text-gray-800">{{ c.company_name }}</td>
            <td class="px-4 py-3 text-gray-800">{{ c.mobile || c.phone }}</td>
            <td class="px-4 py-3 text-gray-800">{{ c.email }}</td>
            <td class="px-4 py-3 text-right">
              <span v-if="c.kind === 'lead'" class="rounded-full bg-indigo-50 px-2 py-0.5 text-xs text-indigo-700">Lead</span>
              <span v-else-if="c.source !== 'business'" class="rounded-full bg-gray-100 px-2 py-0.5 text-xs text-gray-600">{{ SOURCE_LABEL[c.source] }}</span>
              <button v-if="c.source === 'business'" class="ml-3 text-gray-400 hover:text-red-600" title="Delete" @click.stop="remove(c)">✕</button>
            </td>
          </tr>
          <tr v-if="!items.length && !loading"><td colspan="5" class="px-4 py-10 text-center text-gray-500">No contacts yet. Save a captured visiting card as a lead or business contact.</td></tr>
        </tbody>
      </table>
    </div>
    <PaginationFooter :page="page" :page-size="pageSize" :total="total" @go-to="goToPage" />

    <!-- edit / add -->
    <div v-if="open" class="fixed inset-0 z-40 flex items-center justify-center bg-black/40 p-4" @click.self="open = false">
      <div class="max-h-[90vh] w-full max-w-lg overflow-y-auto rounded-xl bg-white p-6 shadow-xl">
        <h2 class="mb-4 text-lg font-semibold text-gray-900">{{ editingId ? "Edit contact" : "Add contact" }}</h2>
        <div class="grid gap-3 sm:grid-cols-2">
          <div class="sm:col-span-2"><label class="form-label">Name</label><input v-model="form.name" class="form-input" data-testid="bc-name" /></div>
          <div><label class="form-label">Designation</label><input v-model="form.designation" class="form-input" /></div>
          <div><label class="form-label">Company</label><input v-model="form.company_name" class="form-input" /></div>
          <div><label class="form-label">Mobile</label><input v-model="form.mobile" class="form-input" data-testid="bc-mobile" /></div>
          <div><label class="form-label">Phone</label><input v-model="form.phone" class="form-input" /></div>
          <div class="sm:col-span-2"><label class="form-label">Email</label><input v-model="form.email" class="form-input" /></div>
          <div class="sm:col-span-2"><label class="form-label">Website</label><input v-model="form.website" class="form-input" /></div>
          <div class="sm:col-span-2"><label class="form-label">Address</label><input v-model="form.address" class="form-input" /></div>
          <div><label class="form-label">Type</label>
            <select v-model="form.kind" class="form-input"><option value="other">Business contact</option><option value="lead">Lead</option></select>
          </div>
          <div class="sm:col-span-2"><label class="form-label">Notes</label><textarea v-model="form.notes" rows="2" class="form-input" /></div>
        </div>
        <div v-if="formError" class="mt-3 text-sm text-red-600">{{ formError }}</div>
        <div v-if="dupes.length" class="mt-3 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">
          <div class="font-medium">This phone or email is already saved</div>
          <ul><li v-for="d in dupes" :key="d.id">{{ d.name }} · same {{ d.matched_on.join(" and ") }}</li></ul>
          <button class="mt-1 font-medium underline" @click="save(true)">Save it anyway</button>
        </div>
        <div class="mt-5 flex justify-end gap-2">
          <button class="btn-secondary" @click="open = false">Cancel</button>
          <button class="btn-primary" :disabled="saving || !form.name.trim()" data-testid="bc-save" @click="save(false)">Save</button>
        </div>
      </div>
    </div>
  </div>
</template>
