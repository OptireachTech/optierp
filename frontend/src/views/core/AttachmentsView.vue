<script setup lang="ts">
// Privacy Phase 2 demo surface: upload/view/download/export/delete against
// real object storage (MinIO locally, any S3-compatible store in prod), all
// through short-lived presigned URLs — never a durable bucket URL to the
// browser. This page exists to make that mechanism (and the rate limits
// guarding it) visible and testable, not just to CRUD a list.
import { onMounted, onUnmounted, reactive, ref } from "vue";
import { api } from "@/api/client";
import { useList } from "@/composables/useList";
import type { ErrorEnvelope } from "@/types/core";
import type { Attachment, AttachmentDownloadResponse, AttachmentExportItem, AttachmentExportResponse } from "@/types/attachments";

const { error: listError, items, total, page, pageSize, loading, filters, fetchList, goToPage } = useList<Attachment>("/attachments");
pageSize.value = 50;

const ACCEPTED_TYPES =
  ".pdf,.jpg,.jpeg,.png,.tiff,.doc,.docx,.xls,.xlsx,.csv,.txt,.zip,application/octet-stream";
const MAX_UPLOAD_BYTES = 20 * 1024 * 1024;

// ---- live clock, drives every countdown on the page off one ticking ref ----
const now = ref(Date.now());
let tick: number | undefined;
onMounted(() => {
  tick = window.setInterval(() => (now.value = Date.now()), 1000);
  void fetchList();
});
onUnmounted(() => {
  if (tick) clearInterval(tick);
});

function remainingSeconds(expiresAt: number): number {
  return Math.max(0, Math.round((expiresAt - now.value) / 1000));
}
function countdown(expiresAt: number): string {
  const s = remainingSeconds(expiresAt);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}
function humanSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  const units = ["KB", "MB", "GB"];
  let v = bytes / 1024;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i++;
  }
  return `${v.toFixed(1)} ${units[i]}`;
}
function errMsg(e: unknown): string {
  return (e as ErrorEnvelope).detail ?? "Something went wrong";
}

// ---------------------------------------------------------------- upload ----
const uploadForm = reactive({ category: "", description: "" });
const uploadFile = ref<File | null>(null);
const uploadBusy = ref(false);
const uploadError = ref<string | null>(null);
const fileInputEl = ref<HTMLInputElement | null>(null);

function onFileChange(e: Event): void {
  const input = e.target as HTMLInputElement;
  uploadFile.value = input.files?.[0] ?? null;
  uploadError.value = null;
}

function bytesToBase64(bytes: Uint8Array): string {
  let binary = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

async function submitUpload(): Promise<void> {
  const file = uploadFile.value;
  if (!file) return;
  if (file.size > MAX_UPLOAD_BYTES) {
    uploadError.value = "File exceeds the 20 MB limit";
    return;
  }
  uploadBusy.value = true;
  uploadError.value = null;
  try {
    const bytes = new Uint8Array(await file.arrayBuffer());
    await api.post("/attachments", {
      file_name: file.name,
      content_base64: bytesToBase64(bytes),
      content_type: file.type || "application/octet-stream",
      category: uploadForm.category || null,
      description: uploadForm.description || null,
    });
    uploadFile.value = null;
    if (fileInputEl.value) fileInputEl.value.value = "";
    uploadForm.category = "";
    uploadForm.description = "";
    await fetchList();
  } catch (e) {
    uploadError.value = errMsg(e);
  } finally {
    uploadBusy.value = false;
  }
}

// ---------------------------------------------------------- filter/list -----
const categoryFilter = ref("");
async function applyFilter(): Promise<void> {
  filters.value = categoryFilter.value ? { category: categoryFilter.value } : {};
  await fetchList();
}

// --------------------------------------------------------------- delete -----
const rowError = reactive<Record<string, string>>({});

async function deleteAttachment(id: string): Promise<void> {
  delete rowError[id];
  try {
    await api.delete(`/attachments/${id}`);
    if (expandedId.value === id) expandedId.value = null;
    delete downloads[id];
    await fetchList();
  } catch (e) {
    rowError[id] = errMsg(e);
  }
}

// ------------------------------------------------- download / view / demo ---
interface DownloadState {
  url: string;
  expiresAt: number;
  loading: boolean;
  error: string | null;
  revoked: boolean;
  revokeCheck: string | null;
}
// A plain object, not a reactive Map: Map values read back through a reactive
// Map proxy are re-wrapped on every .get(), so mutating the raw object held in
// this function's closure after the initial .set() doesn't go through any
// proxy's set trap — the view silently stops updating (found live: the
// "Minting a presigned URL…" state never cleared even though the request had
// already resolved). Storing the state object itself via reactive() up front
// means the same proxy is mutated everywhere, so updates always propagate.
const downloads = reactive<Record<string, DownloadState>>({});
const expandedId = ref<string | null>(null);

function toggleRow(id: string): void {
  expandedId.value = expandedId.value === id ? null : id;
  if (expandedId.value === id && !downloads[id]) void fetchDownloadUrl(id);
}

async function fetchDownloadUrl(id: string): Promise<void> {
  let state = downloads[id];
  if (!state) {
    state = reactive({ url: "", expiresAt: 0, loading: false, error: null, revoked: false, revokeCheck: null }) as DownloadState;
    downloads[id] = state;
  }
  state.loading = true;
  state.error = null;
  try {
    const resp = await api.get<AttachmentDownloadResponse>(`/attachments/${id}/download`);
    state.url = resp.data.url;
    state.expiresAt = Date.now() + resp.data.expires_in * 1000;
    state.revoked = false;
    state.revokeCheck = null;
  } catch (e) {
    state.error = errMsg(e);
  } finally {
    state.loading = false;
  }
}

function openLink(url: string): void {
  window.open(url, "_blank", "noopener");
}

/** Deletes the attachment, then re-fetches the SAME already-issued presigned URL
 *  directly (bypassing the HTTP cache) — demonstrates that delete revokes access
 *  immediately, even though the signature itself stays cryptographically valid
 *  until its natural expiry. A plain window.open() re-check was tried first and
 *  discarded: reopening the identical URL a second time can silently serve the
 *  browser's cached 200 response from the first successful open, which looks
 *  like storage never revoked anything even though it genuinely did — verified
 *  live (curl on the same URL returned a real 404 while the reopened tab still
 *  showed the old body). A direct fetch with cache: "no-store" sees the real
 *  response every time. */
async function revokeDemo(id: string): Promise<void> {
  const state = downloads[id];
  if (!state?.url) return;
  try {
    await api.delete(`/attachments/${id}`);
    state.revoked = true;
    const resp = await fetch(state.url, { cache: "no-store" });
    state.revokeCheck = `Storage responded ${resp.status} ${resp.statusText} when the same link was fetched again just now.`;
    // Deliberately not calling fetchList() here: refreshing immediately would drop
    // this row from the table before the message above ever gets painted — the
    // whole point of this button is to show that response. It clears out next
    // time the list refreshes for any other reason (filter, upload, tab revisit).
  } catch (e) {
    state.error = errMsg(e);
  }
}

// --------------------------------------------------------------- export -----
const exportBusy = ref(false);
const exportError = ref<string | null>(null);
const exportItems = ref<AttachmentExportItem[]>([]);
const exportExpiresAt = ref(0);

async function runExport(): Promise<void> {
  exportBusy.value = true;
  exportError.value = null;
  try {
    const resp = await api.get<AttachmentExportResponse>("/attachments/export", {
      params: categoryFilter.value ? { category: categoryFilter.value } : {},
    });
    exportItems.value = resp.data.items;
    exportExpiresAt.value = Date.now() + resp.data.expires_in * 1000;
  } catch (e) {
    exportError.value = errMsg(e);
  } finally {
    exportBusy.value = false;
  }
}

// ---------------------------------------------------- rate limit live test --
const RATE_LIMITS = {
  download: { attempts: 60, windowSeconds: 60 },
  export: { attempts: 20, windowSeconds: 60 },
};
const rateTest = reactive({
  action: "export" as "download" | "export",
  count: RATE_LIMITS.export.attempts + 5,
  running: false,
  ok: 0,
  limited: 0,
  otherError: 0,
  message: "",
});

function setRateTestAction(action: "download" | "export"): void {
  rateTest.action = action;
  rateTest.count = RATE_LIMITS[action].attempts + 5;
}

async function runRateTest(): Promise<void> {
  if (items.value.length === 0) return;
  const targetId = items.value[0].id;
  rateTest.running = true;
  rateTest.ok = 0;
  rateTest.limited = 0;
  rateTest.otherError = 0;
  rateTest.message = "";
  const calls = Array.from({ length: rateTest.count }, () =>
    (rateTest.action === "download" ? api.get(`/attachments/${targetId}/download`) : api.get("/attachments/export")).then(
      () => {
        rateTest.ok++;
      },
      (e) => {
        const env = e as ErrorEnvelope;
        if (env.code === "ERR_RATE_LIMITED") {
          rateTest.limited++;
          rateTest.message = env.detail;
        } else {
          rateTest.otherError++;
        }
      },
    ),
  );
  await Promise.all(calls);
  rateTest.running = false;
  await fetchList();
}
</script>

<template>
  <div class="max-w-5xl space-y-6">
    <div>
      <h1 class="text-xl font-semibold text-gray-900">Attachments</h1>
      <p class="text-sm text-gray-500">
        Upload, view, download, export and delete — backed by real object storage (S3-compatible), accessed only
        through short-lived presigned URLs.
      </p>
    </div>

    <!-- ---------------------------------------------------------- how it works -->
    <details class="rounded-lg border border-indigo-100 bg-indigo-50 p-4 text-sm text-indigo-900" open>
      <summary class="cursor-pointer font-medium">How this page works</summary>
      <ul class="mt-2 list-disc space-y-1.5 pl-5">
        <li>
          A file's bytes never sit behind a public link. Opening or exporting a file mints a
          <strong>presigned URL</strong> — signed, time-boxed, and pointed at exactly one object. It expires
          <strong>5 minutes</strong> after it's issued regardless of what you do with it.
        </li>
        <li>
          Deleting an attachment removes the object from storage <strong>immediately</strong> — a presigned URL
          issued beforehand stops working right away, even though its 5-minute signature hasn't run out yet. The
          "Delete, then reopen the link" button below proves this live.
        </li>
        <li>
          <strong>Download</strong> and <strong>export</strong> are rate-limited per user (not per IP — these routes
          already require login, so the realistic risk is one compromised or malicious account, not an anonymous
          source). <strong>Export is capped much tighter than download</strong>
          ({{ RATE_LIMITS.export.attempts }}/{{ RATE_LIMITS.export.windowSeconds }}s vs.
          {{ RATE_LIMITS.download.attempts }}/{{ RATE_LIMITS.download.windowSeconds }}s): one download exposes one
          file, but export mints up to 100 presigned links in a single call — the realistic bulk-exfiltration path if
          an account is compromised. The live tester at the bottom of this page fires real requests and shows exactly
          where the limit bites.
        </li>
      </ul>
    </details>

    <!-- --------------------------------------------------------------- upload -->
    <section class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
      <h2 class="mb-3 text-sm font-semibold text-gray-900">Upload</h2>
      <div class="flex flex-wrap items-end gap-3">
        <div>
          <label class="form-label">File <span class="text-gray-400">(max 20 MB)</span></label>
          <input
            ref="fileInputEl"
            type="file"
            :accept="ACCEPTED_TYPES"
            class="block text-sm"
            :disabled="uploadBusy"
            @change="onFileChange"
          />
        </div>
        <div>
          <label class="form-label">Category <span class="text-gray-400">(optional)</span></label>
          <input v-model="uploadForm.category" class="form-input w-40" placeholder="e.g. invoice-scan" />
        </div>
        <div class="min-w-[14rem] flex-1">
          <label class="form-label">Description <span class="text-gray-400">(optional)</span></label>
          <input v-model="uploadForm.description" class="form-input" placeholder="What is this?" />
        </div>
        <button class="btn-primary" :disabled="!uploadFile || uploadBusy" @click="submitUpload">
          {{ uploadBusy ? "Uploading…" : "Upload" }}
        </button>
      </div>
      <p v-if="uploadError" class="mt-2 text-sm text-red-600">{{ uploadError }}</p>
    </section>

    <!-- ---------------------------------------------------------------- list -->
    <section>
      <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 class="text-sm font-semibold text-gray-900">Files</h2>
          <p class="text-xs text-gray-500">{{ total }} total</p>
        </div>
        <div class="flex items-center gap-2">
          <input
            v-model="categoryFilter"
            class="form-input w-44"
            placeholder="Filter by category"
            @keyup.enter="applyFilter"
          />
          <button class="btn-secondary" @click="applyFilter">Filter</button>
          <button
            class="btn-secondary"
            :disabled="exportBusy"
            :title="`Bulk-export current filter as presigned URLs — up to 100 files, rate limited ${RATE_LIMITS.export.attempts}/${RATE_LIMITS.export.windowSeconds}s`"
            @click="runExport"
          >
            {{ exportBusy ? "Exporting…" : "Export" }}
          </button>
        </div>
      </div>

      <div class="overflow-hidden rounded-lg border border-gray-200 bg-white shadow-sm">
        <table class="min-w-full divide-y divide-gray-200">
          <thead class="bg-gray-50">
            <tr>
              <th class="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wide text-gray-500">File</th>
              <th class="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wide text-gray-500">Size</th>
              <th class="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wide text-gray-500">Category</th>
              <th class="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wide text-gray-500">Uploaded</th>
              <th class="px-4 py-3 text-right text-xs font-semibold uppercase tracking-wide text-gray-500">Actions</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-gray-100">
            <tr v-if="loading">
              <td colspan="5" class="px-4 py-8 text-center text-sm text-gray-400">Loading…</td>
            </tr>
            <tr v-else-if="listError && items.length === 0">
              <td colspan="5" class="px-4 py-8 text-center text-sm text-red-600">Could not load attachments: {{ listError.detail }}</td>
            </tr>
            <tr v-else-if="items.length === 0">
              <td colspan="5" class="px-4 py-8 text-center text-sm text-gray-400">No attachments yet — upload one above.</td>
            </tr>
            <template v-else v-for="row in items" :key="row.id">
              <tr class="hover:bg-gray-50">
                <td class="px-4 py-3 text-sm font-medium text-gray-900">{{ row.file_name }}</td>
                <td class="px-4 py-3 text-sm text-gray-700">{{ humanSize(row.file_size) }}</td>
                <td class="px-4 py-3 text-sm text-gray-700">{{ row.category ?? "—" }}</td>
                <td class="px-4 py-3 text-sm text-gray-700">{{ new Date(row.creation).toLocaleString() }}</td>
                <td class="px-4 py-3 text-right text-sm">
                  <button class="font-medium text-primary hover:underline" @click="toggleRow(row.id)">
                    {{ expandedId === row.id ? "Hide" : "View / Download" }}
                  </button>
                  <button
                    v-if="!downloads[row.id]?.revoked"
                    class="ml-3 font-medium text-red-600 hover:underline"
                    @click="deleteAttachment(row.id)"
                  >
                    Delete
                  </button>
                  <span v-else class="ml-3 text-xs text-gray-400">already deleted</span>
                </td>
              </tr>
              <tr v-if="expandedId === row.id" class="bg-gray-50">
                <td colspan="5" class="px-4 py-4">
                  <div v-if="downloads[row.id]?.loading" class="text-sm text-gray-500">Minting a presigned URL…</div>
                  <div v-else-if="downloads[row.id]?.error" class="text-sm text-red-600">
                    {{ downloads[row.id]?.error }}
                  </div>
                  <div v-else-if="downloads[row.id]" class="space-y-2">
                    <div class="flex flex-wrap items-center gap-2">
                      <code class="max-w-full truncate rounded bg-white px-2 py-1 text-xs text-gray-600 ring-1 ring-gray-200">
                        {{ downloads[row.id]!.url }}
                      </code>
                    </div>
                    <div class="flex flex-wrap items-center gap-3 text-sm">
                      <span
                        v-if="!downloads[row.id]!.revoked"
                        class="inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium"
                        :class="
                          remainingSeconds(downloads[row.id]!.expiresAt) > 0
                            ? 'bg-emerald-100 text-emerald-700'
                            : 'bg-gray-200 text-gray-600'
                        "
                      >
                        {{
                          remainingSeconds(downloads[row.id]!.expiresAt) > 0
                            ? `expires in ${countdown(downloads[row.id]!.expiresAt)}`
                            : "expired — click Open to see storage reject it"
                        }}
                      </span>
                      <span v-else class="inline-flex items-center rounded-full bg-red-100 px-2 py-0.5 text-xs font-medium text-red-700">
                        object deleted — link is dead
                      </span>
                      <button class="btn-secondary" @click="openLink(downloads[row.id]!.url)">Open in new tab</button>
                      <button class="btn-secondary" @click="fetchDownloadUrl(row.id)">Get a fresh link</button>
                      <button
                        v-if="!downloads[row.id]!.revoked"
                        class="text-sm font-medium text-red-600 hover:underline"
                        title="Deletes this attachment, then fetches this exact link again (bypassing cache) so you can see storage reject it before its 5-minute signature would have expired on its own"
                        @click="revokeDemo(row.id)"
                      >
                        Delete now &amp; re-check this same link →
                      </button>
                    </div>
                    <p v-if="downloads[row.id]!.revokeCheck" class="text-sm font-medium text-red-700">
                      {{ downloads[row.id]!.revokeCheck }}
                    </p>
                  </div>
                  <p v-if="rowError[row.id]" class="mt-2 text-sm text-red-600">{{ rowError[row.id] }}</p>
                </td>
              </tr>
            </template>
          </tbody>
        </table>
      </div>
      <div v-if="total > pageSize" class="mt-2 flex items-center justify-end gap-2 text-sm text-gray-600">
        <button class="btn-secondary" :disabled="page <= 1" @click="goToPage(page - 1)">Prev</button>
        <span>Page {{ page }} of {{ Math.max(1, Math.ceil(total / pageSize)) }}</span>
        <button class="btn-secondary" :disabled="page * pageSize >= total" @click="goToPage(page + 1)">Next</button>
      </div>
    </section>

    <!-- --------------------------------------------------------------- export -->
    <section v-if="exportError || exportItems.length > 0" class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
      <h2 class="mb-2 text-sm font-semibold text-gray-900">Export result</h2>
      <p v-if="exportError" class="text-sm text-red-600">{{ exportError }}</p>
      <template v-else>
        <p class="mb-2 text-xs text-gray-500">
          {{ exportItems.length }} presigned link{{ exportItems.length === 1 ? "" : "s" }}, all expiring together in
          <span class="font-medium">{{ countdown(exportExpiresAt) }}</span>
          — legacy database-backed rows (if any) are skipped here since they have no bucket key to sign.
        </p>
        <ul class="max-h-64 space-y-1 overflow-y-auto text-sm">
          <li v-for="it in exportItems" :key="it.id" class="flex items-center justify-between gap-2 border-b border-gray-100 py-1">
            <span class="truncate text-gray-800">{{ it.file_name }}</span>
            <button class="shrink-0 font-medium text-primary hover:underline" @click="openLink(it.url)">Open</button>
          </li>
        </ul>
      </template>
    </section>

    <!-- ------------------------------------------------------- rate limit demo -->
    <section class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
      <h2 class="text-sm font-semibold text-gray-900">Rate limit — live test</h2>
      <p class="mt-1 text-xs text-gray-500">
        Fires real, concurrent requests against the first file in the list above and tallies what came back.
        Consumes your actual quota for {{ RATE_LIMITS[rateTest.action].windowSeconds }}s — other Download/Export
        clicks on this page may get blocked too until it resets.
      </p>
      <div class="mt-3 flex flex-wrap items-end gap-3">
        <div>
          <label class="form-label">Route</label>
          <div class="flex overflow-hidden rounded-md border border-gray-300">
            <button
              type="button"
              class="px-3 py-2 text-sm"
              :class="rateTest.action === 'download' ? 'bg-primary text-white' : 'bg-white text-gray-700'"
              @click="setRateTestAction('download')"
            >
              download ({{ RATE_LIMITS.download.attempts }}/{{ RATE_LIMITS.download.windowSeconds }}s)
            </button>
            <button
              type="button"
              class="border-l border-gray-300 px-3 py-2 text-sm"
              :class="rateTest.action === 'export' ? 'bg-primary text-white' : 'bg-white text-gray-700'"
              @click="setRateTestAction('export')"
            >
              export ({{ RATE_LIMITS.export.attempts }}/{{ RATE_LIMITS.export.windowSeconds }}s)
            </button>
          </div>
        </div>
        <div>
          <label class="form-label">Requests to fire</label>
          <input v-model.number="rateTest.count" type="number" min="1" max="200" class="form-input w-24" />
        </div>
        <button class="btn-primary" :disabled="rateTest.running || items.length === 0" @click="runRateTest">
          {{ rateTest.running ? "Firing…" : "Fire requests" }}
        </button>
        <span v-if="items.length === 0" class="text-xs text-gray-400">Upload a file first.</span>
      </div>
      <div v-if="!rateTest.running && rateTest.ok + rateTest.limited + rateTest.otherError > 0" class="mt-3 text-sm">
        <span class="font-medium text-emerald-700">{{ rateTest.ok }} succeeded</span>
        <span class="mx-2 text-gray-300">|</span>
        <span class="font-medium text-red-700">{{ rateTest.limited }} blocked (429)</span>
        <span v-if="rateTest.otherError > 0" class="mx-2 text-gray-300">|</span>
        <span v-if="rateTest.otherError > 0" class="text-gray-500">{{ rateTest.otherError }} other error</span>
        <p v-if="rateTest.message" class="mt-1 text-xs text-gray-500">Server said: "{{ rateTest.message }}"</p>
      </div>
    </section>
  </div>
</template>
