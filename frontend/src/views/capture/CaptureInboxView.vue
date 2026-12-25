<script setup lang="ts">
// The capture inbox: drop or photograph a visiting card, a supplier bill or a sales invoice,
// watch it get read in the background, then open it to check and save. Nothing is saved to
// the books or the contacts until a person confirms on the review screen.
import { computed, onMounted, onUnmounted, reactive, ref } from "vue";
import { useRouter } from "vue-router";
import { api } from "@/api/client";
import PaginationFooter from "@/components/shared/PaginationFooter.vue";
import { useList } from "@/composables/useList";
import type { ErrorEnvelope } from "@/types/core";
import { KIND_LABEL, type CaptureKind, type CaptureListItem, type CaptureStatus } from "@/types/capture";

const router = useRouter();
const { items, total, page, pageSize, loading, error, filters, fetchList, goToPage } = useList<CaptureListItem>("/captures");
pageSize.value = 20;

const KINDS: { value: CaptureKind; label: string; hint: string; icon: string }[] = [
  { value: "card", label: "Visiting card", hint: "Name, company, phone, email", icon: "🪪" },
  { value: "purchase_invoice", label: "Supplier bill", hint: "Becomes a draft purchase invoice", icon: "🧾" },
  { value: "sales_invoice", label: "Sales invoice copy", hint: "Becomes a draft sales invoice", icon: "📄" },
];
const kind = ref<CaptureKind>("card");
const ACCEPT = "image/jpeg,image/png,image/webp,application/pdf";
const MAX_BYTES = 20 * 1024 * 1024;

// ---- upload ------------------------------------------------------------------
interface Pending { name: string; state: "sending" | "sent" | "error"; message?: string }
const pending = reactive<Pending[]>([]);
const dragging = ref(false);
const fileEl = ref<HTMLInputElement | null>(null);
const cameraEl = ref<HTMLInputElement | null>(null);

function toBase64(bytes: Uint8Array): string {
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

async function send(files: File[]): Promise<void> {
  for (const file of files) {
    const row = reactive<Pending>({ name: file.name, state: "sending" });
    pending.unshift(row);
    if (!ACCEPT.split(",").includes(file.type)) {
      row.state = "error"; row.message = "Use a JPEG, PNG, WebP or PDF"; continue;
    }
    if (file.size > MAX_BYTES) {
      row.state = "error"; row.message = "Larger than 20 MB"; continue;
    }
    try {
      await api.post("/captures", {
        kind: kind.value,
        file_name: file.name,
        content_type: file.type,
        content_base64: toBase64(new Uint8Array(await file.arrayBuffer())),
      });
      row.state = "sent";
      await fetchList();
    } catch (e) {
      row.state = "error"; row.message = (e as ErrorEnvelope).detail ?? "Upload failed";
    }
  }
  window.setTimeout(() => pending.splice(0, pending.length, ...pending.filter((p) => p.state === "error")), 4000);
}

// "One document": the files picked belong together (both sides of a card, the pages of a bill) and
// are read as a single capture. They are collected here until the person presses Read.
const oneDocument = ref(false);
const staged = ref<File[]>([]);
const MAX_PAGES = 6;
const pageNoun = computed(() => (kind.value === "card" ? "side" : "page"));

function pageLabel(i: number): string {
  if (kind.value === "card") return i === 0 ? "Front" : i === 1 ? "Back" : `Side ${i + 1}`;
  return `Page ${i + 1}`;
}
function accept(files: File[]): void {
  if (!oneDocument.value) { void send(files); return; }
  for (const f of files) {
    if (staged.value.length >= MAX_PAGES) break;
    staged.value.push(f);
  }
}
async function sendStaged(): Promise<void> {
  const files = staged.value;
  if (!files.length) return;
  staged.value = [];
  const [first, ...rest] = files;
  const row = reactive<Pending>({ name: `${first.name}${rest.length ? ` + ${rest.length} more` : ""}`, state: "sending" });
  pending.unshift(row);
  const bad = files.find((f) => !ACCEPT.split(",").includes(f.type) || f.size > MAX_BYTES);
  if (bad) { row.state = "error"; row.message = `${bad.name}: use a JPEG, PNG, WebP or PDF under 20 MB`; return; }
  try {
    const enc = async (f: File) => ({ file_name: f.name, content_type: f.type, content_base64: toBase64(new Uint8Array(await f.arrayBuffer())) });
    const main = await enc(first);
    await api.post("/captures", { kind: kind.value, ...main, extra_pages: await Promise.all(rest.map(enc)) });
    row.state = "sent";
    await fetchList();
  } catch (e) {
    row.state = "error"; row.message = (e as ErrorEnvelope).detail ?? "Upload failed";
  }
  window.setTimeout(() => pending.splice(0, pending.length, ...pending.filter((p) => p.state === "error")), 4000);
}
const previews = computed(() => staged.value.map((f) => (f.type.startsWith("image/") ? URL.createObjectURL(f) : null)));

function onPick(e: Event): void {
  const input = e.target as HTMLInputElement;
  accept(Array.from(input.files ?? []));
  input.value = "";
}
function onDrop(e: DragEvent): void {
  dragging.value = false;
  accept(Array.from(e.dataTransfer?.files ?? []));
}

// ---- inbox -------------------------------------------------------------------
const statusFilter = ref<CaptureStatus | "">("");
const STATUS_TABS: { value: CaptureStatus | ""; label: string }[] = [
  { value: "", label: "All" }, { value: "ready", label: "Ready to review" }, { value: "processing", label: "Reading" },
  { value: "failed", label: "Needs attention" }, { value: "approved", label: "Saved" }, { value: "rejected", label: "Rejected" },
];
async function setStatus(s: CaptureStatus | ""): Promise<void> {
  statusFilter.value = s;
  filters.value = s ? { status: s } : {};
  await goToPage(1);
}

const STATUS_STYLE: Record<CaptureStatus, { label: string; cls: string }> = {
  uploaded: { label: "Queued", cls: "bg-gray-100 text-gray-700" },
  processing: { label: "Reading…", cls: "bg-blue-100 text-blue-700" },
  ready: { label: "Ready to review", cls: "bg-amber-100 text-amber-800" },
  failed: { label: "Needs attention", cls: "bg-red-100 text-red-700" },
  approved: { label: "Saved", cls: "bg-green-100 text-green-700" },
  rejected: { label: "Rejected", cls: "bg-gray-200 text-gray-600" },
};
const busy = computed(() => items.value.some((i) => i.status === "uploaded" || i.status === "processing"));

function when(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

// Re-read the list while anything is still being read, so a row flips to "Ready" by itself.
let timer: number | undefined;
onMounted(() => {
  void fetchList();
  timer = window.setInterval(() => { if (busy.value && !loading.value) void fetchList(); }, 2500);
});
onUnmounted(() => window.clearInterval(timer));
</script>

<template>
  <div class="mx-auto max-w-5xl">
    <div class="mb-5 flex items-end justify-between">
      <div>
        <h1 class="text-xl font-semibold text-gray-900">Capture</h1>
        <p class="text-sm text-gray-500">Photograph or drop a document. It is read for you; you check it and save it.</p>
      </div>
      <router-link to="/business-contacts" class="btn-secondary">Business contacts</router-link>
    </div>

    <!-- upload -->
    <div class="mb-6 rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
      <div class="mb-4 grid gap-3 sm:grid-cols-3">
        <button
          v-for="k in KINDS" :key="k.value" type="button"
          class="rounded-lg border p-3 text-left transition"
          :class="kind === k.value ? 'border-primary bg-primary/5 ring-1 ring-primary' : 'border-gray-200 hover:border-gray-300'"
          :data-testid="`kind-${k.value}`" @click="kind = k.value"
        >
          <div class="text-lg">{{ k.icon }}</div>
          <div class="text-sm font-medium text-gray-900">{{ k.label }}</div>
          <div class="text-xs text-gray-500">{{ k.hint }}</div>
        </button>
      </div>

      <div
        class="flex flex-col items-center justify-center rounded-lg border-2 border-dashed px-6 py-8 text-center transition"
        :class="dragging ? 'border-primary bg-primary/5' : 'border-gray-300 bg-gray-50'"
        @dragover.prevent="dragging = true" @dragleave.prevent="dragging = false" @drop.prevent="onDrop"
      >
        <p class="text-sm text-gray-700">
          Drop {{ kind === "card" ? "card photos" : "bills" }} here, or
        </p>
        <div class="mt-3 flex flex-wrap justify-center gap-3">
          <button class="btn-primary" type="button" data-testid="choose-file" @click="fileEl?.click()">Choose files</button>
          <button class="btn-secondary sm:hidden" type="button" @click="cameraEl?.click()">Take a photo</button>
        </div>
        <p class="mt-3 text-xs text-gray-500">JPEG, PNG, WebP or PDF, up to 20 MB each. {{ oneDocument ? "Pick them in order." : "You can pick several; each becomes its own capture." }}</p>
        <input ref="fileEl" type="file" class="hidden" multiple :accept="ACCEPT" data-testid="file-input" @change="onPick" />
        <input ref="cameraEl" type="file" class="hidden" accept="image/*" capture="environment" @change="onPick" />
      </div>

      <label class="mt-3 flex items-center gap-2 text-sm text-gray-700">
        <input v-model="oneDocument" type="checkbox" data-testid="one-document" />
        <span v-if="kind === 'card'">Both sides of <b>one</b> card (front and back are read together)</span>
        <span v-else>These files are the pages of <b>one</b> document</span>
      </label>

      <div v-if="oneDocument && staged.length" class="mt-3 rounded-lg border border-gray-200 bg-gray-50 p-3" data-testid="staged">
        <div class="flex flex-wrap gap-3">
          <div v-for="(f, i) in staged" :key="i" class="w-28 text-center">
            <div class="flex h-20 items-center justify-center overflow-hidden rounded border border-gray-200 bg-white">
              <img v-if="previews[i]" :src="previews[i]!" :alt="f.name" class="h-full w-full object-cover" />
              <span v-else class="text-xs text-gray-500">PDF</span>
            </div>
            <div class="mt-1 text-xs font-medium text-gray-700">{{ pageLabel(i) }}</div>
            <button class="text-xs text-gray-400 hover:text-red-600" @click="staged.splice(i, 1)">remove</button>
          </div>
        </div>
        <div class="mt-3 flex items-center justify-between text-xs text-gray-500">
          <span>Add another {{ pageNoun }} with <b>Choose files</b> or by dropping it here ({{ staged.length }}/{{ MAX_PAGES }}).</span>
          <button class="btn-primary" data-testid="read-staged" @click="sendStaged">Read {{ staged.length }} {{ pageNoun }}{{ staged.length > 1 ? "s" : "" }} as one</button>
        </div>
      </div>

      <ul v-if="pending.length" class="mt-4 space-y-1 text-sm">
        <li v-for="(p, i) in pending" :key="i" class="flex items-center gap-2">
          <span v-if="p.state === 'sending'" class="h-3 w-3 animate-spin rounded-full border-2 border-primary border-t-transparent" />
          <span v-else-if="p.state === 'sent'" class="text-green-600">✓</span>
          <span v-else class="text-red-600">✕</span>
          <span class="text-gray-800">{{ p.name }}</span>
          <span v-if="p.state === 'sent'" class="text-gray-500">uploaded, now being read</span>
          <span v-if="p.message" class="text-red-600">{{ p.message }}</span>
        </li>
      </ul>
    </div>

    <!-- inbox -->
    <div class="mb-3 flex flex-wrap gap-2">
      <button
        v-for="t in STATUS_TABS" :key="t.value" type="button"
        class="rounded-full border px-3 py-1 text-sm"
        :class="statusFilter === t.value ? 'border-primary bg-primary text-white' : 'border-gray-300 bg-white text-gray-700 hover:bg-gray-50'"
        @click="setStatus(t.value)"
      >{{ t.label }}</button>
    </div>

    <div v-if="error" class="rounded-md bg-red-50 p-3 text-sm text-red-700">{{ error.detail }}</div>
    <div class="overflow-hidden rounded-xl border border-gray-200 bg-white shadow-sm">
      <table class="min-w-full divide-y divide-gray-200 text-sm">
        <thead class="bg-gray-50 text-left text-xs uppercase tracking-wide text-gray-500">
          <tr><th class="px-4 py-2">What</th><th class="px-4 py-2">Read as</th><th class="px-4 py-2">Status</th><th class="px-4 py-2">Uploaded</th></tr>
        </thead>
        <tbody class="divide-y divide-gray-100">
          <tr
            v-for="c in items" :key="c.id" class="cursor-pointer hover:bg-gray-50"
            :data-testid="`capture-row`" @click="router.push({ name: 'capture-review', params: { id: c.id } })"
          >
            <td class="px-4 py-3">
              <div class="font-medium text-gray-900">{{ KIND_LABEL[c.kind] }}</div>
              <div class="max-w-[16rem] truncate text-xs text-gray-500">{{ c.file_name }}</div>
            </td>
            <td class="px-4 py-3 text-gray-800">
              <span v-if="c.summary">{{ c.summary }}</span>
              <span v-else-if="c.error" class="text-red-600">{{ c.error }}</span>
              <span v-else class="text-gray-400">—</span>
            </td>
            <td class="px-4 py-3">
              <span class="inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium" :class="STATUS_STYLE[c.status].cls">
                <span v-if="c.status === 'processing' || c.status === 'uploaded'" class="h-2 w-2 animate-pulse rounded-full bg-current" />
                {{ STATUS_STYLE[c.status].label }}
              </span>
            </td>
            <td class="px-4 py-3 text-gray-500">{{ when(c.creation) }}</td>
          </tr>
          <tr v-if="!items.length && !loading">
            <td colspan="4" class="px-4 py-10 text-center text-gray-500">Nothing here yet. Upload a visiting card to try it.</td>
          </tr>
        </tbody>
      </table>
    </div>
    <PaginationFooter :page="page" :page-size="pageSize" :total="total" @go-to="goToPage" />
  </div>
</template>
