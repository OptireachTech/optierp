<script setup lang="ts">
// What a practice's client sees when they open a request list (workbench plan 2.5).
//
// One list, item by item: a file for a document, a number for a figure, or a note when they cannot answer.
// The reader is probably on a phone and has never seen this product, so each item stands on its own and says
// plainly where it is: waiting for you, sent and with the firm, sent back with the reason, or done.
import { ref } from "vue";
import { useRoute } from "vue-router";
import { api } from "@/api/client";
import PortalShell from "./PortalShell.vue";

interface Item {
  id: string; seq: number; kind: "document" | "figure"; label: string; help_text: string | null; required: boolean;
  fy: string | null; status: "pending" | "received" | "accepted" | "returned" | "waived";
  response_value: string | null; response_note: string | null; file_name: string | null; review_note: string | null;
}
interface View {
  entity_name: string; firm_name: string; title: string; message: string | null; due_on: string | null; fy: string | null;
  items: Item[]; progress: { total: number; outstanding: number; accepted: number; waived: number };
}

const route = useRoute();
const token = route.params.token as string;

const view = ref<View | null>(null);
const loading = ref(true);
const error = ref<string | null>(null);
const busy = ref<string | null>(null);
const itemError = ref<Record<string, string>>({});
const figure = ref<Record<string, string>>({});
const note = ref<Record<string, string>>({});
const noting = ref<Record<string, boolean>>({});

const TYPES: Record<string, string> = {
  pdf: "application/pdf", jpg: "image/jpeg", jpeg: "image/jpeg", png: "image/png", webp: "image/webp",
  tif: "image/tiff", tiff: "image/tiff", csv: "text/csv", doc: "application/msword", xls: "application/vnd.ms-excel",
  docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  xlsx: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
};

function detail(e: unknown, fallback: string): string {
  return (e as { response?: { data?: { detail?: string } } }).response?.data?.detail ?? fallback;
}

function pretty(iso: string | null): string {
  if (!iso) return "";
  const [y, m, d] = iso.slice(0, 10).split("-");
  const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  return `${Number(d)} ${months[Number(m) - 1]} ${y}`;
}

function rupees(v: string | null): string {
  return v === null ? "" : `₹${Number(v).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
}

const STATE: Record<Item["status"], [string, string]> = {
  pending: ["Waiting for you", "bg-gray-100 text-gray-700"],
  received: ["Sent; with the firm", "bg-blue-100 text-blue-800"],
  returned: ["Sent back: please look again", "bg-amber-100 text-amber-900"],
  accepted: ["Done", "bg-green-100 text-green-800"],
  waived: ["No longer needed", "bg-gray-100 text-gray-500"],
};

async function load(): Promise<void> {
  try {
    view.value = (await api.get<View>(`/portal/u/${token}`)).data;
  } catch (e) {
    error.value = detail(e, "This link is not valid.");
  } finally {
    loading.value = false;
  }
}

function replace(updated: Item): void {
  if (!view.value) return;
  view.value.items = view.value.items.map((i) => (i.id === updated.id ? { ...i, ...updated } : i));
}

async function sendFile(item: Item, event: Event): Promise<void> {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  if (!file) return;
  itemError.value[item.id] = "";
  const ending = file.name.split(".").pop()?.toLowerCase() ?? "";
  const contentType = TYPES[ending] ?? file.type;
  busy.value = item.id;
  try {
    const bytes = new Uint8Array(await file.arrayBuffer());
    let binary = "";
    for (let i = 0; i < bytes.length; i += 1) binary += String.fromCharCode(bytes[i]);
    const resp = await api.post<Item>(`/portal/u/${token}/items/${item.id}/file`, {
      file_name: file.name,
      content_type: contentType,
      content_base64: btoa(binary),
      note: note.value[item.id] || null,
    });
    replace(resp.data);
    note.value[item.id] = "";
  } catch (e) {
    itemError.value[item.id] = detail(e, "The file could not be sent. Please try again.");
  } finally {
    busy.value = null;
    input.value = "";
  }
}

async function sendFigure(item: Item): Promise<void> {
  itemError.value[item.id] = "";
  busy.value = item.id;
  try {
    const resp = await api.post<Item>(`/portal/u/${token}/items/${item.id}/figure`, {
      value: figure.value[item.id] ?? "",
      note: note.value[item.id] || null,
    });
    replace(resp.data);
    figure.value[item.id] = "";
    note.value[item.id] = "";
  } catch (e) {
    itemError.value[item.id] = detail(e, "The figure could not be sent. Please try again.");
  } finally {
    busy.value = null;
  }
}

async function sendNote(item: Item): Promise<void> {
  itemError.value[item.id] = "";
  busy.value = item.id;
  try {
    const resp = await api.post<Item>(`/portal/u/${token}/items/${item.id}/note`, { note: note.value[item.id] ?? "" });
    replace(resp.data);
    noting.value[item.id] = false;
    note.value[item.id] = "";
  } catch (e) {
    itemError.value[item.id] = detail(e, "The note could not be sent. Please try again.");
  } finally {
    busy.value = null;
  }
}

void load();
</script>

<template>
  <PortalShell :entity-name="view?.entity_name" :heading="view?.title ?? 'Request'" :loading="loading" :error="error">
    <template v-if="view">
      <div class="mb-4 rounded-lg bg-white p-4 shadow-sm">
        <p class="text-sm text-gray-600">From {{ view.firm_name }}<span v-if="view.due_on">, please answer by {{ pretty(view.due_on) }}</span>.</p>
        <p v-if="view.message" class="mt-2 whitespace-pre-line text-sm text-gray-800">{{ view.message }}</p>
        <p class="mt-3 text-sm font-medium text-gray-900">
          <template v-if="view.progress.outstanding === 0">Nothing more is needed from you. Thank you.</template>
          <template v-else>{{ view.progress.outstanding }} of {{ view.progress.total }} still to answer or to look at again.</template>
        </p>
      </div>

      <div v-for="item in view.items" :key="item.id" class="mb-3 rounded-lg bg-white p-4 shadow-sm">
        <div class="flex items-start justify-between gap-3">
          <div>
            <p class="font-medium text-gray-900">
              {{ item.label }}<span v-if="!item.required" class="text-sm font-normal text-gray-500"> (if you have it)</span>
            </p>
            <p v-if="item.help_text" class="mt-0.5 text-sm text-gray-500">{{ item.help_text }}</p>
          </div>
          <span class="shrink-0 rounded px-2 py-0.5 text-xs" :class="STATE[item.status][1]">{{ STATE[item.status][0] }}</span>
        </div>

        <p v-if="item.status === 'returned' && item.review_note" class="mt-2 rounded border border-amber-200 bg-amber-50 p-2 text-sm text-amber-900">
          {{ item.review_note }}
        </p>
        <p v-if="item.file_name || item.response_value !== null" class="mt-2 text-sm text-gray-600">
          You sent: {{ item.file_name ?? rupees(item.response_value) }}
        </p>
        <p v-if="item.response_note" class="mt-1 text-sm italic text-gray-500">Your note: “{{ item.response_note }}”</p>

        <template v-if="['pending', 'received', 'returned'].includes(item.status)">
          <div v-if="item.kind === 'document'" class="mt-3">
            <label class="inline-block cursor-pointer rounded bg-blue-600 px-3 py-2 text-sm text-white hover:bg-blue-500">
              {{ busy === item.id ? "Sending…" : item.file_name ? "Send a different file" : "Choose a file" }}
              <input
                type="file"
                class="hidden"
                accept=".pdf,.jpg,.jpeg,.png,.webp,.tif,.tiff,.doc,.docx,.xls,.xlsx,.csv"
                :disabled="busy !== null"
                @change="sendFile(item, $event)"
              />
            </label>
            <span class="ml-2 text-xs text-gray-500">PDF, photo, Word, Excel or CSV, up to 10 MB</span>
          </div>
          <div v-else class="mt-3 flex flex-wrap items-center gap-2">
            <input
              v-model="figure[item.id]"
              inputmode="decimal"
              :placeholder="item.fy ? `Rupees, for ${item.fy}` : 'Rupees'"
              class="w-48 rounded border border-gray-300 px-2 py-2 text-sm"
            />
            <button
              class="rounded bg-blue-600 px-3 py-2 text-sm text-white hover:bg-blue-500 disabled:opacity-50"
              :disabled="busy !== null || !figure[item.id]"
              @click="sendFigure(item)"
            >
              {{ busy === item.id ? "Sending…" : "Send" }}
            </button>
          </div>
          <input
            v-if="!noting[item.id]"
            v-model="note[item.id]"
            placeholder="A note with your answer (optional)"
            class="mt-2 w-full rounded border border-gray-200 px-2 py-1.5 text-sm"
          />
          <div class="mt-2 text-xs">
            <button v-if="!noting[item.id]" class="text-gray-500 underline" @click="noting[item.id] = true">Can't answer this? Leave a note instead</button>
            <div v-else class="flex flex-wrap items-center gap-2">
              <input v-model="note[item.id]" placeholder="For example: we do not have this" class="flex-1 rounded border border-gray-300 px-2 py-1.5 text-sm" />
              <button class="rounded border border-gray-300 px-2 py-1.5 text-sm" :disabled="busy !== null || !note[item.id]" @click="sendNote(item)">Send note</button>
              <button class="text-gray-500 underline" @click="noting[item.id] = false">Back</button>
            </div>
          </div>
          <p v-if="itemError[item.id]" class="mt-2 text-sm text-red-700">{{ itemError[item.id] }}</p>
        </template>
      </div>
    </template>
  </PortalShell>
</template>
