<script setup lang="ts">
// Client request lists (workbench plan 2.5): ask a client for papers and figures, and land what comes back.
//
// The client answers through a link of its own, item by item. Nothing they send changes a record until it is
// accepted here: a document's file then moves to the client's records, and a figure is written into the
// client's financial figures for the year, which is where the applicability tests read it.
import { computed, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { api } from "@/api/client";
import { useSecretarialStore } from "@/stores/secretarial";
import type { ErrorEnvelope } from "@/types/core";

interface TemplateItem { kind: "document" | "figure"; label: string; fact_field?: string; category?: string; help_text?: string; required?: boolean }
interface Template { code: string; title: string; message: string | null; needs_fy: boolean; items: TemplateItem[] }
interface Progress { pending: number; received: number; accepted: number; returned: number; waived: number; total: number; outstanding: number }
interface Item {
  id: string; seq: number; kind: "document" | "figure"; label: string; help_text: string | null; required: boolean;
  category: string | null; fact_field: string | null; fy: string | null; status: string;
  response_value: string | null; response_note: string | null; file_name: string | null; responded_at: string | null;
  review_note: string | null; attachment_id: string | null; reviewed_at: string | null; landed_in: string | null;
}
interface RequestSummary {
  id: string; entity_id: string; entity_name: string | null; title: string; fy: string | null; template: string | null;
  message: string | null; due_on: string | null; status: string; recipient_email: string | null; recipient_name: string | null;
  sent_at: string | null; closed_at: string | null; notes: string | null; progress: Progress; is_overdue: boolean; awaiting_review: number;
}
interface RequestDetail extends RequestSummary {
  items: Item[];
  link: { expires_at: string | null; last_used_at: string | null; use_count: number };
}
interface ChaserRow { sent_on: string; at: string; stage: string; status: string; to: string; reason: string | null; manual: boolean }
interface LandedFile { id: string; file_name: string; category: string | null; description: string | null; file_size: number; creation: string }

const FIGURES: [string, string][] = [
  ["turnover", "Turnover"], ["net_profit", "Net profit"], ["net_worth", "Net worth"], ["paid_up_capital", "Paid-up capital"],
  ["free_reserves", "Free reserves"], ["securities_premium", "Securities premium"], ["borrowings", "Borrowings"], ["deposits", "Deposits"],
];

const store = useSecretarialStore();
const entityId = computed(() => store.entityId);
const templates = ref<Template[]>([]);
const lists = ref<RequestSummary[]>([]);
const current = ref<RequestDetail | null>(null);
const files = ref<LandedFile[]>([]);
const error = ref<ErrorEnvelope | null>(null);
const busy = ref(false);
const issuedLink = ref<string | null>(null);
const emailStatus = ref<string | null>(null);
const chasers = ref<ChaserRow[]>([]);
const remindNote = ref<string | null>(null);
const route = useRoute();

function defaultFy(): string {
  const now = new Date();
  const start = now.getMonth() >= 3 ? now.getFullYear() - 1 : now.getFullYear() - 2;
  return `${start}-${String(start + 1).slice(-2)}`;
}
const draft = ref({ template: "annual-filing", title: "", fy: defaultFy(), due_on: "" });
const send = ref({ recipient_email: "", recipient_name: "", send_email: true });
const extra = ref({ kind: "document" as "document" | "figure", label: "", fact_field: "turnover", category: "", help_text: "" });

const chosen = computed(() => templates.value.find((t) => t.code === draft.value.template) ?? null);
const isClosed = computed(() => current.value !== null && ["closed", "cancelled"].includes(current.value.status));

function envelope(e: unknown): ErrorEnvelope {
  return (e as { response?: { data: ErrorEnvelope } }).response?.data ?? (e as ErrorEnvelope);
}

function pretty(iso: string | null): string {
  if (!iso) return "—";
  const [y, m, d] = iso.slice(0, 10).split("-");
  const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  return `${Number(d)} ${months[Number(m) - 1]} ${y}`;
}

function rupees(v: string | null): string {
  if (v === null) return "—";
  return `₹${Number(v).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
}

const STATUS_CLASS: Record<string, string> = {
  pending: "bg-gray-100 text-gray-600",
  received: "bg-blue-100 text-blue-800",
  accepted: "bg-green-100 text-green-800",
  returned: "bg-amber-100 text-amber-900",
  waived: "bg-gray-100 text-gray-400",
  draft: "bg-gray-100 text-gray-600",
  sent: "bg-blue-100 text-blue-800",
  closed: "bg-green-100 text-green-800",
  cancelled: "bg-gray-100 text-gray-400",
};

async function run(fn: () => Promise<void>): Promise<void> {
  busy.value = true;
  error.value = null;
  try {
    await fn();
  } catch (e) {
    error.value = envelope(e);
  } finally {
    busy.value = false;
  }
}

async function load(): Promise<void> {
  if (!entityId.value) return;
  await run(async () => {
    if (!templates.value.length) templates.value = (await api.get<Template[]>("/secretarial/client-requests/templates")).data;
    lists.value = (await api.get<RequestSummary[]>("/secretarial/client-requests", { params: { entity_id: entityId.value } })).data;
    files.value = (await api.get<LandedFile[]>("/secretarial/client-requests/files", { params: { entity_id: entityId.value } })).data;
    if (current.value && current.value.entity_id !== entityId.value) current.value = null;
  });
}

async function open(id: string): Promise<void> {
  issuedLink.value = null;
  emailStatus.value = null;
  await run(async () => {
    current.value = (await api.get<RequestDetail>(`/secretarial/client-requests/${id}`)).data;
    remindNote.value = null;
    chasers.value = (await api.get<ChaserRow[]>(`/secretarial/client-requests/${id}/reminders`)).data;
    send.value.recipient_email = current.value.recipient_email ?? "";
    send.value.recipient_name = current.value.recipient_name ?? "";
  });
}

async function create(): Promise<void> {
  await run(async () => {
    const body: Record<string, unknown> = { entity_id: entityId.value, template: draft.value.template };
    if (draft.value.title) body.title = draft.value.title;
    if (chosen.value?.needs_fy) body.fy = draft.value.fy;
    if (draft.value.due_on) body.due_on = draft.value.due_on;
    current.value = (await api.post<RequestDetail>("/secretarial/client-requests", body)).data;
    draft.value.title = "";
  });
  await load();
}

async function act(path: string, body: Record<string, unknown> = {}): Promise<void> {
  if (!current.value) return;
  const id = current.value.id;
  await run(async () => {
    current.value = (await api.post<RequestDetail>(`/secretarial/client-requests/${id}${path}`, body)).data;
  });
  await load();
}

async function sendList(): Promise<void> {
  if (!current.value) return;
  const id = current.value.id;
  await run(async () => {
    const resp = await api.post<{ request: RequestDetail; link: string; email_status: string | null }>(
      `/secretarial/client-requests/${id}/send`,
      { ...send.value, recipient_name: send.value.recipient_name || null },
    );
    current.value = resp.data.request;
    issuedLink.value = resp.data.link;
    emailStatus.value = resp.data.email_status;
  });
  await load();
}

// Reminders: the 7:00 run chases the client on the company's schedule (Settings → Reminders). This sends
// one now, with a fresh link; at most once a day.
async function remindNow(): Promise<void> {
  if (!current.value) return;
  const id = current.value.id;
  remindNote.value = null;
  await run(async () => {
    const resp = await api.post<{ sent: boolean; reminder_no: number; history: ChaserRow[] }>(`/secretarial/client-requests/${id}/remind`);
    chasers.value = resp.data.history;
    remindNote.value = resp.data.sent
      ? `Reminder ${resp.data.reminder_no} sent with a fresh link.`
      : "The reminder could not be emailed. See the history below.";
  });
}

function chaserLabel(c: ChaserRow): string {
  if (c.manual) return "Sent by hand";
  if (c.stage.startsWith("before_")) return `${c.stage.slice(7)} days before the due date`;
  if (c.stage === "due") return "On the due date";
  if (c.stage.startsWith("after_")) return `${c.stage.slice(6)} days late`;
  return c.stage;
}

async function accept(item: Item): Promise<void> {
  await act(`/items/${item.id}/accept`);
}

async function withReason(item: Item, action: "return" | "waive"): Promise<void> {
  const reason = window.prompt(
    action === "return" ? "What should the client fix? They will see this." : "Why is this no longer needed?",
  );
  if (!reason) return;
  await act(`/items/${item.id}/${action}`, { reason });
}

async function removeItem(item: Item): Promise<void> {
  if (!current.value) return;
  const id = current.value.id;
  await run(async () => {
    current.value = (await api.delete<RequestDetail>(`/secretarial/client-requests/${id}/items/${item.id}`)).data;
  });
}

async function addItem(): Promise<void> {
  if (!current.value) return;
  const id = current.value.id;
  const body: Record<string, unknown> = { kind: extra.value.kind, label: extra.value.label };
  if (extra.value.kind === "figure") body.fact_field = extra.value.fact_field;
  else if (extra.value.category) body.category = extra.value.category;
  if (extra.value.help_text) body.help_text = extra.value.help_text;
  await run(async () => {
    current.value = (await api.post<RequestDetail>(`/secretarial/client-requests/${id}/items`, body)).data;
    extra.value.label = "";
    extra.value.help_text = "";
  });
}

async function closeList(cancel: boolean): Promise<void> {
  const what = cancel ? "Cancel this list?" : "Close this list?";
  if (!window.confirm(`${what} The client's link stops working at once.`)) return;
  await act(cancel ? "/cancel" : "/close");
}

async function openFile(attachmentId: string): Promise<void> {
  // A presigned link for object storage; a legacy row comes back as bytes.
  await run(async () => {
    const resp = await api.get(`/attachments/${attachmentId}/download`);
    const data = resp.data as { url?: string };
    if (data && typeof data === "object" && data.url) window.open(data.url, "_blank", "noopener");
  });
}

async function copy(text: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    // Refused in plenty of ordinary situations; the link is on screen regardless.
  }
}

watch(entityId, () => {
  current.value = null;
  void load();
});

(async () => {
  await store.load();
  await load();
  // A reminder opens /secretarial/client-requests?id=… (the list's own id).
  const wanted = typeof route.query.id === "string" ? route.query.id : null;
  if (wanted) await open(wanted);
})();
</script>

<template>
  <div>
    <div class="mb-4">
      <h1 class="text-xl font-semibold text-gray-900">Client requests</h1>
      <p class="max-w-3xl text-sm text-gray-500">
        Ask a client for papers and figures. They answer item by item through a link of their own, with no login.
        Nothing they send changes a record until you accept it.
      </p>
    </div>

    <p v-if="error" class="mb-3 rounded border border-red-200 bg-red-50 p-3 text-sm text-red-700">{{ error.detail }}</p>
    <p v-if="!entityId" class="rounded border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
      Pick a client first: a request list is for one entity.
    </p>

    <template v-else>
      <div class="grid gap-4 lg:grid-cols-3">
        <!-- Lists -->
        <div class="space-y-3">
          <div class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
            <h2 class="mb-2 text-sm font-semibold text-gray-900">New request list</h2>
            <label class="block text-xs text-gray-500">Standard list</label>
            <select v-model="draft.template" class="mb-2 w-full rounded border border-gray-300 px-2 py-1.5 text-sm">
              <option v-for="t in templates" :key="t.code" :value="t.code">{{ t.title }}</option>
            </select>
            <p v-if="chosen" class="mb-2 text-xs text-gray-500">
              {{ chosen.items.length }} items: {{ chosen.items.filter((i) => i.kind === "document").length }} documents,
              {{ chosen.items.filter((i) => i.kind === "figure").length }} figures. You can add and remove items afterwards.
            </p>
            <input v-model="draft.title" placeholder="Title (optional)" class="mb-2 w-full rounded border border-gray-300 px-2 py-1.5 text-sm" />
            <div class="flex gap-2">
              <input
                v-if="chosen?.needs_fy"
                v-model="draft.fy"
                placeholder="2025-26"
                class="w-28 rounded border border-gray-300 px-2 py-1.5 text-sm"
                title="The year the figures are for"
              />
              <input v-model="draft.due_on" type="date" class="flex-1 rounded border border-gray-300 px-2 py-1.5 text-sm" title="Due" />
            </div>
            <button
              class="mt-3 rounded bg-blue-600 px-3 py-1.5 text-sm text-white hover:bg-blue-500 disabled:opacity-50"
              :disabled="busy"
              @click="create"
            >
              Create draft
            </button>
          </div>

          <div class="overflow-hidden rounded-lg border border-gray-200 bg-white shadow-sm">
            <p v-if="!lists.length" class="p-4 text-sm text-gray-500">No request lists for this client yet.</p>
            <button
              v-for="l in lists"
              :key="l.id"
              class="block w-full border-b border-gray-100 px-4 py-3 text-left hover:bg-gray-50"
              :class="current?.id === l.id ? 'bg-blue-50' : ''"
              @click="open(l.id)"
            >
              <span class="block text-sm font-medium text-gray-900">{{ l.title }}</span>
              <span class="mt-1 flex flex-wrap items-center gap-2 text-xs text-gray-500">
                <span class="rounded px-1.5 py-0.5" :class="STATUS_CLASS[l.status]">{{ l.status }}</span>
                <span>{{ l.progress.accepted + l.progress.waived }}/{{ l.progress.total }} settled</span>
                <span v-if="l.awaiting_review" class="text-blue-700">{{ l.awaiting_review }} to review</span>
                <span v-if="l.due_on">due {{ pretty(l.due_on) }}</span>
                <span v-if="l.is_overdue" class="rounded bg-red-100 px-1.5 py-0.5 text-red-700">overdue</span>
              </span>
            </button>
          </div>

          <div class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
            <h2 class="mb-2 text-sm font-semibold text-gray-900">In this client's records</h2>
            <p v-if="!files.length" class="text-sm text-gray-500">No accepted files yet.</p>
            <ul v-else class="space-y-1 text-sm">
              <li v-for="f in files" :key="f.id">
                <button class="text-blue-700 hover:underline" @click="openFile(f.id)">{{ f.file_name }}</button>
                <span class="text-xs text-gray-500"> · {{ (f.category ?? "").replace(/_/g, " ") }} · {{ pretty(f.creation) }}</span>
              </li>
            </ul>
          </div>
        </div>

        <!-- One list -->
        <div class="lg:col-span-2">
          <p v-if="!current" class="rounded-lg border border-gray-200 bg-white p-6 text-sm text-gray-500 shadow-sm">
            Open a list, or create one from a standard list.
          </p>
          <div v-else class="space-y-3">
            <div class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
              <div class="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <h2 class="text-base font-semibold text-gray-900">{{ current.title }}</h2>
                  <p class="text-xs text-gray-500">
                    <span class="rounded px-1.5 py-0.5" :class="STATUS_CLASS[current.status]">{{ current.status }}</span>
                    <span v-if="current.fy"> · figures for {{ current.fy }}</span>
                    <span v-if="current.due_on"> · due {{ pretty(current.due_on) }}</span>
                    <span v-if="current.sent_at"> · sent {{ pretty(current.sent_at) }} to {{ current.recipient_email }}</span>
                  </p>
                </div>
                <div v-if="!isClosed" class="flex gap-2">
                  <button class="rounded border border-gray-300 px-2 py-1 text-xs hover:bg-gray-50" @click="closeList(false)">Close</button>
                  <button class="rounded border border-gray-300 px-2 py-1 text-xs text-red-700 hover:bg-gray-50" @click="closeList(true)">Cancel</button>
                </div>
              </div>
              <p v-if="current.message" class="mt-2 whitespace-pre-line text-sm text-gray-700">{{ current.message }}</p>
              <p v-if="current.status === 'sent'" class="mt-2 text-xs text-gray-500">
                Link opened {{ current.link.use_count }} time{{ current.link.use_count === 1 ? "" : "s" }}
                <span v-if="current.link.last_used_at">, last {{ pretty(current.link.last_used_at) }}</span>;
                works until {{ pretty(current.link.expires_at) }}.
              </p>

              <div v-if="!isClosed" class="mt-3 grid gap-2 sm:grid-cols-4">
                <input v-model="send.recipient_email" placeholder="Client's email" class="rounded border border-gray-300 px-2 py-1.5 text-sm sm:col-span-2" />
                <input v-model="send.recipient_name" placeholder="Name" class="rounded border border-gray-300 px-2 py-1.5 text-sm" />
                <label class="flex items-center gap-1 text-xs text-gray-600">
                  <input v-model="send.send_email" type="checkbox" /> email it
                </label>
              </div>
              <button
                v-if="!isClosed"
                class="mt-2 rounded bg-blue-600 px-3 py-1.5 text-sm text-white hover:bg-blue-500 disabled:opacity-50"
                :disabled="busy || !send.recipient_email"
                @click="sendList"
              >
                {{ current.status === "sent" ? "Send a fresh link" : "Send to the client" }}
              </button>
              <p v-if="current.status === 'sent' && !isClosed" class="mt-1 text-xs text-gray-500">A fresh link stops the earlier one.</p>
              <div v-if="current.status === 'sent'" class="mt-3 border-t border-gray-100 pt-3">
                <div class="flex flex-wrap items-center gap-2">
                  <h3 class="text-sm font-semibold text-gray-900">Reminders to the client</h3>
                  <button
                    class="rounded border border-gray-300 px-2 py-1 text-xs hover:bg-gray-50 disabled:opacity-50"
                    :disabled="busy || !current.progress.outstanding"
                    data-testid="remind-now"
                    @click="remindNow"
                  >
                    Remind now
                  </button>
                  <RouterLink to="/settings/reminders" class="text-xs text-gray-500 hover:underline">Schedule</RouterLink>
                </div>
                <p v-if="remindNote" class="mt-1 text-xs text-green-700">{{ remindNote }}</p>
                <p v-if="!chasers.length" class="mt-1 text-xs text-gray-500">None yet. The client is reminded automatically before and after the due date.</p>
                <ul v-else class="mt-1 space-y-0.5 text-xs text-gray-600">
                  <li v-for="c in chasers" :key="c.at">
                    {{ pretty(c.sent_on) }} · {{ chaserLabel(c) }} · {{ c.to }}
                    <span :class="c.status === 'sent' ? 'text-green-700' : 'text-red-700'">· {{ c.status }}</span>
                    <span v-if="c.reason" class="text-gray-400"> · {{ c.reason }}</span>
                  </li>
                </ul>
              </div>
              <div v-if="issuedLink" class="mt-3 rounded border border-green-300 bg-green-50 p-3">
                <p class="text-sm text-gray-700">
                  The client's link. It is shown once.
                  <span v-if="emailStatus">Email: {{ emailStatus }}.</span>
                </p>
                <div class="mt-2 flex flex-wrap items-center gap-2">
                  <code class="break-all rounded bg-white px-2 py-1 text-xs">{{ issuedLink }}</code>
                  <button class="rounded border border-gray-300 px-2 py-1 text-xs hover:bg-white" @click="copy(issuedLink)">Copy</button>
                </div>
              </div>
            </div>

            <div class="overflow-hidden rounded-lg border border-gray-200 bg-white shadow-sm">
              <table class="min-w-full divide-y divide-gray-200 text-sm">
                <thead class="bg-gray-50 text-left text-xs uppercase tracking-wide text-gray-500">
                  <tr>
                    <th class="px-3 py-2">Asked for</th>
                    <th class="px-3 py-2">Client's answer</th>
                    <th class="px-3 py-2">Status</th>
                    <th class="px-3 py-2"></th>
                  </tr>
                </thead>
                <tbody class="divide-y divide-gray-100">
                  <tr v-for="i in current.items" :key="i.id" class="align-top">
                    <td class="px-3 py-2">
                      <span class="text-gray-900">{{ i.label }}</span>
                      <span v-if="!i.required" class="text-xs text-gray-400"> (if any)</span>
                      <span class="block text-xs text-gray-500">
                        {{ i.kind === "figure" ? `figure for ${i.fy}` : (i.category ?? "document").replace(/_/g, " ") }}
                      </span>
                      <span v-if="i.help_text" class="block text-xs text-gray-400">{{ i.help_text }}</span>
                    </td>
                    <td class="px-3 py-2">
                      <button v-if="i.attachment_id" class="text-blue-700 hover:underline" @click="openFile(i.attachment_id)">{{ i.file_name }}</button>
                      <span v-else-if="i.kind === 'figure' && i.response_value !== null">{{ rupees(i.response_value) }}</span>
                      <span v-else class="text-gray-400">—</span>
                      <span v-if="i.response_note" class="block text-xs italic text-gray-600">“{{ i.response_note }}”</span>
                      <span v-if="i.landed_in" class="block text-xs text-green-700">→ {{ i.landed_in }}</span>
                      <span v-if="i.review_note && i.status !== 'accepted'" class="block text-xs text-amber-800">{{ i.review_note }}</span>
                    </td>
                    <td class="px-3 py-2">
                      <span class="rounded px-1.5 py-0.5 text-xs" :class="STATUS_CLASS[i.status]">{{ i.status }}</span>
                    </td>
                    <td class="whitespace-nowrap px-3 py-2 text-right text-xs">
                      <template v-if="i.status === 'received'">
                        <button class="mr-2 text-green-700 hover:underline" :disabled="busy" @click="accept(i)">Accept</button>
                        <button class="mr-2 text-amber-800 hover:underline" :disabled="busy" @click="withReason(i, 'return')">Send back</button>
                      </template>
                      <button
                        v-if="['pending', 'received', 'returned'].includes(i.status) && !isClosed"
                        class="mr-2 text-gray-600 hover:underline"
                        :disabled="busy"
                        @click="withReason(i, 'waive')"
                      >
                        Waive
                      </button>
                      <button
                        v-if="i.status === 'pending' && !i.responded_at && !isClosed"
                        class="text-red-700 hover:underline"
                        :disabled="busy"
                        @click="removeItem(i)"
                      >
                        Remove
                      </button>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>

            <div v-if="!isClosed" class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
              <h3 class="mb-2 text-sm font-semibold text-gray-900">Ask for one more thing</h3>
              <div class="grid gap-2 sm:grid-cols-4">
                <select v-model="extra.kind" class="rounded border border-gray-300 px-2 py-1.5 text-sm">
                  <option value="document">A document</option>
                  <option value="figure">A figure</option>
                </select>
                <input v-model="extra.label" placeholder="What you are asking for" class="rounded border border-gray-300 px-2 py-1.5 text-sm sm:col-span-2" />
                <select v-if="extra.kind === 'figure'" v-model="extra.fact_field" class="rounded border border-gray-300 px-2 py-1.5 text-sm">
                  <option v-for="[code, label] in FIGURES" :key="code" :value="code">{{ label }}</option>
                </select>
                <input v-else v-model="extra.category" placeholder="Filed under (optional)" class="rounded border border-gray-300 px-2 py-1.5 text-sm" />
                <input v-model="extra.help_text" placeholder="A line of help for the client (optional)" class="rounded border border-gray-300 px-2 py-1.5 text-sm sm:col-span-4" />
              </div>
              <p v-if="extra.kind === 'figure' && !current.fy" class="mt-1 text-xs text-amber-800">
                This list has no financial year, so it cannot ask for figures.
              </p>
              <button
                class="mt-2 rounded border border-gray-300 px-3 py-1.5 text-sm hover:bg-gray-50 disabled:opacity-50"
                :disabled="busy || !extra.label"
                @click="addItem"
              >
                Add
              </button>
            </div>
          </div>
        </div>
      </div>
    </template>
  </div>
</template>
