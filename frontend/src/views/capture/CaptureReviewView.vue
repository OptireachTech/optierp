<script setup lang="ts">
// Review one capture: the stored image beside what was read, each field with how sure the reader
// was, corrections inline, and then the one decision that matters. A card is saved where the
// person chooses (a customer's or supplier's contact, a lead, a business contact); an invoice is
// checked against the books and becomes a draft. Nothing is saved before that button.
import { computed, onMounted, onUnmounted, reactive, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api } from "@/api/client";
import type { ErrorEnvelope } from "@/types/core";
import {
  KIND_LABEL, type ApproveResult, type Capture, type CaptureCheck, type ContactSaveResult,
  type DuplicateHint, type SaveAs,
} from "@/types/capture";

const route = useRoute();
const router = useRouter();
const id = computed(() => String(route.params.id));

const cap = ref<Capture | null>(null);
const loadError = ref<string | null>(null);
const imageUrl = ref<string | null>(null);

const CARD_FIELDS: [string, string][] = [
  ["name", "Name"], ["designation", "Designation"], ["company", "Company"], ["mobile", "Mobile"],
  ["phone", "Phone"], ["email", "Email"], ["website", "Website"], ["address", "Address"],
];
const INVOICE_FIELDS: [string, string][] = [
  ["party_name", "Party"], ["party_gstin", "GSTIN"], ["document_no", "Bill / invoice no."], ["document_date", "Date"],
  ["place_of_supply", "Place of supply"], ["subtotal", "Taxable value"], ["cgst", "CGST"], ["sgst", "SGST"],
  ["igst", "IGST"], ["grand_total", "Grand total"], ["irn", "IRN"],
];
const NUMERIC = new Set(["subtotal", "cgst", "sgst", "igst", "grand_total"]);
const LINE_COLS: [string, string, boolean][] = [
  ["description", "Description", false], ["hsn_sac_code", "HSN/SAC", false], ["qty", "Qty", true],
  ["uom", "UOM", false], ["rate", "Rate", true], ["amount", "Amount", true],
];

const isCard = computed(() => cap.value?.kind === "card");
const fieldList = computed(() => (isCard.value ? CARD_FIELDS : INVOICE_FIELDS));
const editable = computed(() => cap.value?.status === "ready" || cap.value?.status === "failed");
const reading = computed(() => cap.value?.status === "uploaded" || cap.value?.status === "processing");

// ---- editing -----------------------------------------------------------------
const draft = reactive<Record<string, string>>({});
const linesDraft = ref<Record<string, string | number | null>[]>([]);
const linesDirty = ref(false);
let seeded = false;

function seed(): void {
  if (!cap.value) return;
  for (const [k] of fieldList.value) draft[k] = cap.value.fields[k]?.value == null ? "" : String(cap.value.fields[k].value);
  linesDraft.value = cap.value.lines.map((l) => ({ ...l }));
  linesDirty.value = false;
  seeded = true;
}
const changed = computed(() => {
  if (!cap.value) return {};
  const out: Record<string, string | number | null> = {};
  for (const [k] of fieldList.value) {
    const before = cap.value.fields[k]?.value == null ? "" : String(cap.value.fields[k].value);
    if ((draft[k] ?? "") !== before) {
      const v = (draft[k] ?? "").trim();
      out[k] = v === "" ? null : NUMERIC.has(k) && !Number.isNaN(Number(v)) ? Number(v) : v;
    }
  }
  return out;
});
const dirty = computed(() => Object.keys(changed.value).length > 0 || linesDirty.value);

function errText(e: unknown): string {
  return (e as ErrorEnvelope).detail ?? "Something went wrong";
}

const busy = ref(false);
const actionError = ref<string | null>(null);

async function load(): Promise<void> {
  try {
    const r = await api.get<Capture>(`/captures/${id.value}`);
    const wasReading = cap.value ? reading.value : true;
    cap.value = r.data;
    if (!seeded || (wasReading && !reading.value)) seed();
    if (!imageUrl.value && r.data.attachment_id) void loadImage();
    initChoices();
  } catch (e) {
    loadError.value = errText(e);
  }
}
const pageNo = ref(0);
async function loadImage(): Promise<void> {
  try {
    imageUrl.value = (await api.get<{ url: string }>(`/captures/${id.value}/image`, { params: { page: pageNo.value } })).data.url;
  } catch { /* the image link is a convenience; the fields still work */ }
}
async function showPage(n: number): Promise<void> {
  pageNo.value = n;
  await loadImage();
}
function pageName(n: number): string {
  if (cap.value?.kind === "card") return n === 0 ? "Front" : n === 1 ? "Back" : `Side ${n + 1}`;
  return `Page ${n + 1}`;
}

async function saveEdits(): Promise<boolean> {
  if (!dirty.value) return true;
  busy.value = true; actionError.value = null;
  try {
    const body: Record<string, unknown> = {};
    if (Object.keys(changed.value).length) body.fields = changed.value;
    if (linesDirty.value) body.lines = linesDraft.value;
    const r = await api.patch<Capture>(`/captures/${id.value}`, body);
    cap.value = r.data;
    seed(); initChoices();
    return true;
  } catch (e) {
    actionError.value = errText(e);
    return false;
  } finally {
    busy.value = false;
  }
}

async function retry(): Promise<void> {
  busy.value = true; actionError.value = null;
  try {
    cap.value = (await api.post<Capture>(`/captures/${id.value}/retry`)).data;
    seeded = false;
  } catch (e) { actionError.value = errText(e); } finally { busy.value = false; }
}
async function reject(): Promise<void> {
  if (!window.confirm("Discard this capture? Nothing will be saved.")) return;
  busy.value = true; actionError.value = null;
  try {
    cap.value = (await api.post<Capture>(`/captures/${id.value}/reject`)).data;
  } catch (e) { actionError.value = errText(e); } finally { busy.value = false; }
}

// ---- card: where to save -----------------------------------------------------
interface PartyOpt { id: string; name: string }
const saveAs = ref<SaveAs>("lead");
const partyId = ref("");          // "" = none chosen; "__new" = create from the card
const existingContactId = ref("");
const parties = ref<PartyOpt[]>([]);
const saveResult = ref<ContactSaveResult | null>(null);
const dupes = ref<DuplicateHint[]>([]);

const review = computed(() => cap.value?.review ?? null);
const chosen = computed(() => review.value?.save_options?.find((o) => o.save_as === saveAs.value) ?? null);
const needsParty = computed(() => chosen.value?.needs_party ?? null);

function initChoices(): void {
  const r = review.value;
  if (!r) return;
  if (isCard.value && r.default_save_as && !saveResult.value && !initDone) {
    initDone = true;
    void pickSaveAs(r.default_save_as);
    const dup = r.duplicates?.find((d) => d.kind === "contact" || d.kind === "business_contact");
    existingContactId.value = dup && dup.suggested_save_as === r.default_save_as ? dup.id : "";
  }
  if (!isCard.value && !invoicePartyTouched.value) {
    invoicePartyId.value = r.party_id ?? "";
    void ensureInvoiceParties();
  }
}
let initDone = false;

async function loadParties(kind: "customer" | "supplier"): Promise<void> {
  const path = kind === "customer" ? "/customers" : "/suppliers";
  const r = await api.get<{ items: Record<string, string>[] }>(path, { params: { page_size: 200 } });
  parties.value = r.data.items.map((p) => ({ id: p.id, name: p[`${kind}_name`] }));
}
async function pickSaveAs(v: SaveAs): Promise<void> {
  saveAs.value = v; partyId.value = ""; existingContactId.value = ""; dupes.value = [];
  const need = review.value?.save_options?.find((o) => o.save_as === v)?.needs_party;
  if (need) {
    await loadParties(need);
    // A company on file that looks like the card's company is the likely home.
    const hit = review.value?.party_candidates?.find((c) => c.party_type === need || c.kind === need);
    if (hit) partyId.value = hit.kind === "customer" || hit.kind === "supplier" ? hit.id : hit.party_id ?? "";
    else if (review.value?.create_party_name) partyId.value = "__new";
  }
}
// Existing contacts that this card could be merged into, for the chosen destination.
const mergeTargets = computed(() =>
  (review.value?.duplicates ?? []).filter((d) => d.kind === "contact" || d.kind === "business_contact"));

const canSave = computed(() => !needsParty.value || partyId.value !== "");

async function saveContact(allowDuplicate = false): Promise<void> {
  if (!(await saveEdits())) return;
  busy.value = true; actionError.value = null; dupes.value = [];
  try {
    const body: Record<string, unknown> = { save_as: saveAs.value, allow_duplicate: allowDuplicate };
    if (needsParty.value) {
      const key = needsParty.value === "customer" ? "customer_id" : "supplier_id";
      if (partyId.value === "__new") {
        body.create_party = true; body.party_name = review.value?.create_party_name ?? cap.value?.fields.company?.value;
      } else body[key] = partyId.value;
    }
    if (existingContactId.value) body.existing_contact_id = existingContactId.value;
    const r = await api.post<ContactSaveResult>(`/captures/${id.value}/save-contact`, body, {
      headers: { "Idempotency-Key": crypto.randomUUID() },
    });
    saveResult.value = r.data; cap.value = r.data.capture;
  } catch (e) {
    const env = e as ErrorEnvelope & { duplicates?: DuplicateHint[] };
    if (env.code === "ERR_DUPLICATE_CONTACT" && env.duplicates) dupes.value = env.duplicates;
    else actionError.value = errText(e);
  } finally {
    busy.value = false;
  }
}

// ---- invoice: check and approve ----------------------------------------------
const invoicePartyId = ref("");
const invoicePartyTouched = ref(false);
const validation = computed(() => cap.value?.validation ?? null);
const approveResult = ref<ApproveResult | null>(null);
const createParty = computed(() => invoicePartyId.value === "__new");

async function ensureInvoiceParties(): Promise<void> {
  const t = review.value?.party_type;
  if (t && !parties.value.length) await loadParties(t);
}
async function onInvoicePartyChange(): Promise<void> {
  invoicePartyTouched.value = true;
  if (!cap.value) return;
  // A chosen party is kept on the capture so the checks can see it; "create new" has nothing to keep.
  if (invoicePartyId.value && invoicePartyId.value !== "__new") {
    try {
      cap.value = (await api.patch<Capture>(`/captures/${id.value}`, { party_id: invoicePartyId.value })).data;
      await validate();
    } catch (e) { actionError.value = errText(e); }
  } else {
    cap.value = { ...cap.value, validation: null };
  }
}
async function validate(): Promise<void> {
  if (!(await saveEdits())) return;
  busy.value = true; actionError.value = null;
  try {
    const v = (await api.post<Capture["validation"]>(`/captures/${id.value}/validate`)).data;
    if (cap.value) cap.value = { ...cap.value, validation: v };
  } catch (e) { actionError.value = errText(e); } finally { busy.value = false; }
}
async function approve(): Promise<void> {
  if (!(await saveEdits())) return;
  busy.value = true; actionError.value = null;
  try {
    const body = createParty.value
      ? { create_party: true }
      : invoicePartyId.value ? { party_id: invoicePartyId.value } : {};
    const r = await api.post<ApproveResult>(`/captures/${id.value}/approve`, body, {
      headers: { "Idempotency-Key": crypto.randomUUID() },
    });
    approveResult.value = r.data; cap.value = r.data.capture;
  } catch (e) { actionError.value = errText(e); await load(); } finally { busy.value = false; }
}

const CHECK_STYLE: Record<CaptureCheck["status"], string> = {
  pass: "text-green-700", warn: "text-amber-700", fail: "text-red-700", info: "text-gray-600",
};
const CHECK_ICON: Record<CaptureCheck["status"], string> = { pass: "✓", warn: "!", fail: "✕", info: "i" };

function addLine(): void { linesDraft.value.push({}); linesDirty.value = true; }
function dropLine(i: number): void { linesDraft.value.splice(i, 1); linesDirty.value = true; }

function pct(c: number | null | undefined): string {
  return c == null ? "" : `${Math.round(c * 100)}%`;
}
function barClass(f: { confidence: number | null; uncertain: boolean } | undefined): string {
  if (!f || f.confidence == null) return "bg-gray-300";
  return f.uncertain ? "bg-amber-500" : "bg-green-500";
}
const targetLink = computed(() => {
  const c = cap.value;
  if (!c?.target_id) return null;
  return c.target_doctype === "Purchase Invoice" ? `/purchase-invoices/${c.target_id}` : `/sales-invoices/${c.target_id}`;
});
const providerLabel = computed(() => {
  const p = cap.value?.provider;
  return p === "clairic" ? "Clairic" : p === "openai" ? "OpenAI (fallback)" : p;
});

let timer: number | undefined;
onMounted(async () => {
  await load();
  timer = window.setInterval(() => { if (reading.value) void load(); }, 2000);
});
onUnmounted(() => window.clearInterval(timer));

const pdf = computed(() => cap.value?.content_type === "application/pdf");
</script>

<template>
  <div class="mx-auto max-w-6xl">
    <button class="mb-3 text-sm text-gray-500 hover:text-gray-800" @click="router.push({ name: 'captures' })">← Capture inbox</button>
    <div v-if="loadError" class="rounded-md bg-red-50 p-3 text-sm text-red-700">{{ loadError }}</div>

    <template v-if="cap">
      <div class="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 class="text-xl font-semibold text-gray-900">{{ KIND_LABEL[cap.kind] }}</h1>
          <p class="text-sm text-gray-500">
            {{ cap.file_name }}
            <span v-if="providerLabel" class="ml-2 rounded bg-indigo-50 px-1.5 py-0.5 text-xs text-indigo-700">read by {{ providerLabel }}</span>
          </p>
        </div>
        <div class="flex gap-2">
          <button v-if="cap.status === 'failed'" class="btn-secondary" :disabled="busy" @click="retry">Read again</button>
          <button v-if="editable" class="btn-secondary" :disabled="busy" @click="reject">Discard</button>
        </div>
      </div>

      <div v-if="actionError" class="mb-4 rounded-md bg-red-50 p-3 text-sm text-red-700" data-testid="action-error">{{ actionError }}</div>

      <div class="grid gap-6 lg:grid-cols-5">
        <!-- the image -->
        <div class="lg:col-span-2">
          <div v-if="cap.page_count > 1" class="sticky top-4 z-10 mb-2 flex gap-1" data-testid="page-tabs">
            <button
              v-for="n in cap.page_count" :key="n" type="button" class="rounded-full border px-3 py-1 text-xs"
              :class="pageNo === n - 1 ? 'border-primary bg-primary text-white' : 'border-gray-300 bg-white text-gray-700 hover:bg-gray-50'"
              @click="showPage(n - 1)"
            >{{ pageName(n - 1) }}</button>
          </div>
          <div class="sticky overflow-hidden rounded-xl border border-gray-200 bg-gray-100 shadow-sm" :class="cap.page_count > 1 ? 'top-12' : 'top-4'">
            <iframe v-if="imageUrl && pdf" :src="imageUrl" class="h-[34rem] w-full" title="Scan" />
            <img v-else-if="imageUrl" :src="imageUrl" alt="The uploaded scan" class="w-full object-contain" />
            <div v-else class="flex h-48 items-center justify-center text-sm text-gray-500">Image not available</div>
          </div>
        </div>

        <!-- what was read -->
        <div class="space-y-5 lg:col-span-3">
          <div v-if="reading" class="flex items-center gap-3 rounded-xl border border-blue-200 bg-blue-50 p-5 text-blue-800" data-testid="reading">
            <span class="h-5 w-5 animate-spin rounded-full border-2 border-blue-600 border-t-transparent" />
            <div><div class="font-medium">Reading the document…</div><div class="text-sm">This usually takes a few seconds.</div></div>
          </div>

          <div v-if="cap.status === 'failed'" class="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-800">
            <div class="font-medium">It could not be read automatically.</div>
            <div>{{ cap.error }}</div>
            <div class="mt-1">You can read it again, or type the details in below.</div>
          </div>

          <div v-if="cap.status === 'approved' && !saveResult && !approveResult" class="rounded-xl border border-green-200 bg-green-50 p-4 text-sm text-green-800">
            Saved.
            <router-link v-if="targetLink" :to="targetLink" class="font-medium underline">Open the draft {{ cap.target_doctype }}</router-link>
          </div>
          <div v-if="cap.status === 'rejected'" class="rounded-xl border border-gray-200 bg-gray-50 p-4 text-sm text-gray-700">This capture was discarded.</div>

          <div v-if="saveResult" class="rounded-xl border border-green-200 bg-green-50 p-4 text-sm text-green-900" data-testid="save-result">
            <div class="font-medium">
              {{ saveResult.updated_existing ? "Added to the existing contact" : "Contact saved" }}
              <template v-if="saveResult.updated_existing">.</template>
              <template v-else-if="saveResult.contact_doctype === 'Business Contact'"> as a {{ saveResult.saved_as === "lead" ? "lead" : "business contact" }}.</template>
              <template v-else> under the {{ saveResult.saved_as === "customer_contact" ? "customer" : "supplier" }}.</template>
            </div>
            <div v-if="saveResult.party_created">The company was created too.</div>
            <div v-if="saveResult.not_saved.length" class="text-green-800">Not stored for this kind of contact: {{ saveResult.not_saved.join(", ") }}.</div>
            <router-link v-if="saveResult.contact_doctype === 'Business Contact'" to="/business-contacts" class="mt-1 inline-block font-medium underline">See business contacts</router-link>
          </div>

          <div v-if="approveResult" class="rounded-xl border border-green-200 bg-green-50 p-4 text-sm text-green-900" data-testid="approve-result">
            <div class="font-medium">Draft {{ approveResult.document_doctype }} created{{ approveResult.document_name ? `: ${approveResult.document_name}` : "" }}.</div>
            <div v-if="approveResult.party_created">The {{ cap.kind === 'purchase_invoice' ? 'supplier' : 'customer' }} was created too.</div>
            <div v-for="w in approveResult.warnings" :key="w" class="text-amber-800">{{ w }}</div>
            <router-link v-if="targetLink" :to="targetLink" class="mt-1 inline-block font-medium underline">Open the draft</router-link>
          </div>

          <!-- fields -->
          <div v-if="!reading && cap.status !== 'rejected'" class="rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
            <div class="mb-3 flex items-center justify-between">
              <h2 class="font-medium text-gray-900">What was read</h2>
              <span v-if="cap.uncertain_fields.length && editable" class="text-xs text-amber-700">
                {{ cap.uncertain_fields.length }} to double-check
              </span>
            </div>
            <div class="grid gap-x-4 gap-y-3 sm:grid-cols-2">
              <div v-for="[key, label] in fieldList" :key="key" :class="key === 'address' || key === 'party_name' ? 'sm:col-span-2' : ''">
                <label :for="`f-${key}`" class="mb-1 flex items-center justify-between text-xs font-medium text-gray-600">
                  <span>{{ label }}</span>
                  <span class="flex items-center gap-1.5 font-normal">
                    <span v-if="cap.fields[key]?.edited" class="rounded bg-blue-50 px-1 text-blue-700">edited</span>
                    <span v-else-if="cap.fields[key]?.uncertain" class="rounded bg-amber-50 px-1 text-amber-700">check</span>
                    <span v-if="cap.fields[key]?.confidence != null && !cap.fields[key]?.edited" class="text-gray-400">{{ pct(cap.fields[key]?.confidence) }}</span>
                  </span>
                </label>
                <input
                  :id="`f-${key}`" v-model="draft[key]" class="form-input" :disabled="!editable" :data-testid="`field-${key}`"
                  :class="cap.fields[key]?.uncertain && !cap.fields[key]?.edited ? 'border-amber-400 bg-amber-50/40' : ''"
                />
                <div v-if="cap.fields[key]?.confidence != null && !cap.fields[key]?.edited" class="mt-1 h-1 overflow-hidden rounded bg-gray-100">
                  <div class="h-full rounded" :class="barClass(cap.fields[key])" :style="{ width: pct(cap.fields[key]?.confidence) }" />
                </div>
              </div>
            </div>

            <!-- invoice lines -->
            <div v-if="!isCard" class="mt-5">
              <div class="mb-2 flex items-center justify-between">
                <h3 class="text-sm font-medium text-gray-900">Items</h3>
                <button v-if="editable" class="text-sm text-primary hover:underline" @click="addLine">+ Add row</button>
              </div>
              <div class="overflow-x-auto rounded-lg border border-gray-200">
                <table class="min-w-full text-sm">
                  <thead class="bg-gray-50 text-left text-xs text-gray-500">
                    <tr><th v-for="c in LINE_COLS" :key="c[0]" class="px-2 py-1.5" :class="c[2] ? 'text-right' : ''">{{ c[1] }}</th><th /></tr>
                  </thead>
                  <tbody class="divide-y divide-gray-100">
                    <tr v-for="(ln, i) in linesDraft" :key="i">
                      <td v-for="c in LINE_COLS" :key="c[0]" class="p-1" :class="c[0] === 'description' ? 'min-w-[14rem]' : ''">
                        <input
                          v-model="ln[c[0]]" class="w-full rounded border-gray-200 px-2 py-1 text-sm" :class="c[2] ? 'text-right' : ''"
                          :disabled="!editable" @input="linesDirty = true"
                        />
                      </td>
                      <td class="px-1"><button v-if="editable" class="text-gray-400 hover:text-red-600" @click="dropLine(i)">✕</button></td>
                    </tr>
                    <tr v-if="!linesDraft.length"><td :colspan="LINE_COLS.length + 1" class="px-3 py-4 text-center text-gray-400">No rows read.</td></tr>
                  </tbody>
                </table>
              </div>
            </div>

            <div v-if="cap.warnings.length" class="mt-4 space-y-1 text-xs text-amber-700">
              <div v-for="w in cap.warnings" :key="w">{{ w }}</div>
            </div>
            <div v-if="editable" class="mt-4 flex justify-end">
              <button class="btn-secondary" :disabled="!dirty || busy" data-testid="save-edits" @click="saveEdits">Save corrections</button>
            </div>
          </div>

          <!-- CARD: where to save -->
          <div v-if="isCard && editable && review && !saveResult" class="rounded-xl border border-gray-200 bg-white p-5 shadow-sm" data-testid="save-panel">
            <h2 class="mb-1 font-medium text-gray-900">Where should this contact go?</h2>
            <p class="mb-3 text-sm text-gray-500">Nothing is saved until you press Save.</p>

            <div v-if="review.duplicates?.length" class="mb-4 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900" data-testid="duplicates">
              <div class="font-medium">Already on file</div>
              <ul class="mt-1 space-y-0.5">
                <li v-for="d in review.duplicates" :key="d.id">
                  {{ d.name }}
                  <span v-if="d.party_name" class="text-amber-800">at {{ d.party_name }}</span>
                  <span class="text-amber-700">· same {{ d.matched_on.join(" and ") }}</span>
                </li>
              </ul>
            </div>

            <div class="grid gap-2 sm:grid-cols-2">
              <button
                v-for="o in review.save_options" :key="o.save_as" type="button"
                class="rounded-lg border px-3 py-2 text-left text-sm transition"
                :class="saveAs === o.save_as ? 'border-primary bg-primary/5 ring-1 ring-primary' : 'border-gray-200 hover:border-gray-300'"
                :data-testid="`save-as-${o.save_as}`" @click="pickSaveAs(o.save_as)"
              >{{ o.label }}</button>
            </div>

            <div v-if="needsParty" class="mt-4">
              <label class="form-label">Which {{ needsParty }}?</label>
              <select v-model="partyId" class="form-input" data-testid="party-select">
                <option value="" disabled>Choose a {{ needsParty }}…</option>
                <option v-if="review.create_party_name" value="__new">＋ Create “{{ review.create_party_name }}”</option>
                <option v-for="p in parties" :key="p.id" :value="p.id">{{ p.name }}</option>
              </select>
            </div>

            <div v-if="mergeTargets.length" class="mt-4">
              <label class="form-label">Add to an existing contact instead?</label>
              <select v-model="existingContactId" class="form-input">
                <option value="">No, save as a new contact</option>
                <option v-for="d in mergeTargets" :key="d.id" :value="d.id">{{ d.name }}{{ d.party_name ? ` (${d.party_name})` : "" }} — fill in the blanks only</option>
              </select>
            </div>

            <div v-if="dupes.length" class="mt-4 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800" data-testid="dup-blocked">
              <div class="font-medium">This phone or email is already saved</div>
              <ul class="mt-1"><li v-for="d in dupes" :key="d.id">{{ d.name }} · same {{ d.matched_on.join(" and ") }}</li></ul>
              <button class="mt-2 text-sm font-medium underline" @click="saveContact(true)">Save it anyway</button>
            </div>

            <div class="mt-5 flex justify-end">
              <button class="btn-primary" :disabled="!canSave || busy" data-testid="save-contact" @click="saveContact(false)">Save contact</button>
            </div>
          </div>

          <!-- INVOICE: checks and approve -->
          <div v-if="!isCard && editable && review && !approveResult" class="rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
            <h2 class="mb-3 font-medium text-gray-900">Check and create the draft</h2>

            <label class="form-label">{{ review.party_type === "supplier" ? "Supplier" : "Customer" }}</label>
            <select
              v-model="invoicePartyId" class="form-input" @focus="ensureInvoiceParties"
              @change="onInvoicePartyChange"
            >
              <option value="">Choose…</option>
              <option v-if="review.create_party_name" value="__new">＋ Create “{{ review.create_party_name }}”</option>
              <option v-for="c in review.party_candidates" :key="c.id" :value="c.id">{{ c.name }} (suggested)</option>
              <option v-for="p in parties" :key="p.id" :value="p.id">{{ p.name }}</option>
            </select>

            <div v-if="validation" class="mt-4 space-y-1.5 text-sm" data-testid="checks">
              <div v-for="c in validation.checks" :key="c.key" class="flex gap-2" :class="CHECK_STYLE[c.status]">
                <span class="w-4 text-center font-bold">{{ CHECK_ICON[c.status] }}</span><span>{{ c.message }}</span>
              </div>
            </div>

            <div v-if="validation && !validation.ok" class="mt-3 text-sm text-red-700">Fix the items marked ✕ before creating the draft.</div>
            <div class="mt-5 flex justify-end gap-2">
              <button class="btn-secondary" :disabled="busy" data-testid="validate" @click="validate">Run checks</button>
              <button class="btn-primary" :disabled="busy" data-testid="approve" @click="approve">Create draft</button>
            </div>
          </div>
        </div>
      </div>
    </template>
  </div>
</template>
