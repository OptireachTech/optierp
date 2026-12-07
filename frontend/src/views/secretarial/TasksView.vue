<script setup lang="ts">
// The task board — who is doing what, and how far in.
//
// A task is not an obligation. The compliance calendar says what the Act requires
// and when; this says who has picked it up. That is why cards can exist with no
// obligation behind them (plenty of real work spans entities or precedes one) and
// why closing a card never touches a deadline.
//
// Laid out as columns by status rather than a flat list, because the question a
// partner actually asks on a Monday is "what is stuck", and a list sorted by due
// date answers a different one.
import { computed, ref, watch } from "vue";
import { api } from "@/api/client";
import { useSecretarialStore } from "@/stores/secretarial";
import type { ErrorEnvelope, ListResponse } from "@/types/core";
import type { ChecklistItem, SecretarialTask, TaskTemplate } from "@/types/secretarial";

const store = useSecretarialStore();
const tasks = ref<SecretarialTask[]>([]);
const templates = ref<TaskTemplate[]>([]);
const loading = ref(false);
const error = ref<ErrorEnvelope | null>(null);
// A practice's board is the whole firm's work, and plenty of it belongs to no single client
// ("collect DSCs for the Mehta group"), so it opens on everything. Narrowing to the client
// chosen under "Working on" is one tick away.
const scopeAll = ref(true);

const COLUMNS: { key: string; label: string; tone: string }[] = [
  { key: "open", label: "To do", tone: "border-gray-300" },
  { key: "in_progress", label: "In progress", tone: "border-blue-400" },
  { key: "blocked", label: "Blocked", tone: "border-amber-400" },
  { key: "done", label: "Done", tone: "border-green-400" },
];

const PRIORITY_TONE: Record<string, string> = {
  low: "bg-gray-100 text-gray-600",
  normal: "bg-gray-100 text-gray-700",
  high: "bg-amber-100 text-amber-800",
  urgent: "bg-red-100 text-red-800",
};

const showNew = ref(false);
const form = ref({ title: "", template_code: "", due_on: "", priority: "normal" });

// Checklists are fetched per card on expand rather than with the board: a firm
// with 60 open tasks does not need 600 checklist rows to render a column header,
// and the counts on the card already come back with the board in one query.
const openTask = ref<string | null>(null);
const checklists = ref<Record<string, ChecklistItem[]>>({});

function envelope(e: unknown): ErrorEnvelope {
  return (e as { response?: { data: ErrorEnvelope } }).response?.data ?? (e as ErrorEnvelope);
}

async function load(): Promise<void> {
  loading.value = true;
  error.value = null;
  try {
    tasks.value = (
      await api.get<ListResponse<SecretarialTask>>("/secretarial/tasks", {
        params: { page_size: 200, entity_id: scopeAll.value ? undefined : store.entityId || undefined },
      })
    ).data.items;
    templates.value = (await api.get<TaskTemplate[]>("/secretarial/task-templates")).data;
  } catch (e) {
    error.value = envelope(e);
  } finally {
    loading.value = false;
  }
}

function column(key: string) {
  return computed(() => tasks.value.filter((t) => t.status === key));
}

const byColumn = computed(() =>
  COLUMNS.map((c) => ({ ...c, items: tasks.value.filter((t) => t.status === c.key) })),
);

const cancelled = computed(() => tasks.value.filter((t) => t.status === "cancelled"));

async function create(): Promise<void> {
  error.value = null;
  try {
    await api.post("/secretarial/tasks", {
      title: form.value.title,
      entity_id: store.entityId || null,
      template_code: form.value.template_code || null,
      due_on: form.value.due_on || null,
      priority: form.value.priority,
    });
    showNew.value = false;
    form.value = { title: "", template_code: "", due_on: "", priority: "normal" };
    await load();
  } catch (e) {
    error.value = envelope(e);
  }
}

async function move(task: SecretarialTask, status: string): Promise<void> {
  const body: Record<string, unknown> = { status };
  if (status === "blocked") {
    // The API refuses a blocked task with no reason, and it is right to: a blocked
    // card with no reason reads the same as one nobody has looked at.
    const reason = window.prompt("What is it waiting on?");
    if (!reason) return;
    body.blocked_reason = reason;
  }
  error.value = null;
  try {
    await api.patch(`/secretarial/tasks/${task.id}`, body);
    await load();
  } catch (e) {
    error.value = envelope(e);
  }
}

async function toggleChecklist(task: SecretarialTask): Promise<void> {
  if (openTask.value === task.id) {
    openTask.value = null;
    return;
  }
  openTask.value = task.id;
  if (checklists.value[task.id]) return;
  try {
    checklists.value[task.id] = (
      await api.get<ChecklistItem[]>(`/secretarial/tasks/${task.id}/checklist`)
    ).data;
  } catch (e) {
    error.value = envelope(e);
  }
}

async function tick(task: SecretarialTask, item: ChecklistItem): Promise<void> {
  try {
    const updated = (
      await api.post<ChecklistItem>(`/secretarial/checklist-items/${item.id}/tick`, {
        is_done: !item.is_done,
      })
    ).data;
    const list = checklists.value[task.id];
    const i = list.findIndex((x) => x.id === item.id);
    if (i >= 0) list[i] = updated;
    const card = tasks.value.find((t) => t.id === task.id);
    if (card) card.checklist_done += updated.is_done ? 1 : -1;
  } catch (e) {
    error.value = envelope(e);
  }
}

function overdue(task: SecretarialTask): boolean {
  return (
    !!task.due_on && task.status !== "done" && task.due_on < new Date().toISOString().slice(0, 10)
  );
}

void column; // kept for readability of the COLUMNS mapping above

// Every other secretarial screen follows the client picker; this one did not, so choosing a
// different client left the previous client's cards on screen.
watch(() => [store.entityId, scopeAll.value], load);

(async () => {
  await store.load();
  await load();
})();
</script>

<template>
  <div>
    <div class="mb-4 flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 class="text-xl font-semibold text-gray-900">Work</h1>
        <p class="max-w-3xl text-sm text-gray-500">
          What your team has picked up, and how far in. Closing a card never changes a
          statutory deadline — the compliance calendar stays the record of what is due.
        </p>
      </div>
      <div class="flex items-center gap-4">
        <label class="flex items-center gap-1.5 text-sm text-gray-600">
          <input v-model="scopeAll" type="checkbox" />
          {{ store.isPractice ? "All clients" : "All companies" }}
        </label>
        <button
          class="rounded bg-blue-600 px-3 py-1.5 text-sm text-white hover:bg-blue-500"
          @click="showNew = !showNew"
        >
          New task
        </button>
      </div>
    </div>

    <p v-if="error" class="mb-3 rounded border border-red-200 bg-red-50 p-3 text-sm text-red-700">
      {{ error.detail }}
    </p>

    <div v-if="showNew" class="mb-5 rounded-lg border border-blue-200 bg-blue-50 p-4">
      <div class="grid gap-3 sm:grid-cols-4">
        <label class="text-sm sm:col-span-2">
          <span class="mb-1 block text-gray-700">What needs doing</span>
          <input v-model="form.title" class="w-full rounded border border-gray-300 px-2 py-1.5" />
        </label>
        <label class="text-sm">
          <span class="mb-1 block text-gray-700">Checklist</span>
          <select
            v-model="form.template_code"
            class="w-full rounded border border-gray-300 px-2 py-1.5"
          >
            <option value="">None</option>
            <option v-for="t in templates" :key="t.code" :value="t.code">
              {{ t.title }} ({{ t.item_count }})
            </option>
          </select>
        </label>
        <label class="text-sm">
          <span class="mb-1 block text-gray-700">Due</span>
          <input
            v-model="form.due_on"
            type="date"
            class="w-full rounded border border-gray-300 px-2 py-1.5"
          />
        </label>
      </div>
      <button
        class="mt-3 rounded bg-blue-600 px-3 py-1.5 text-sm text-white hover:bg-blue-500 disabled:opacity-50"
        :disabled="!form.title"
        @click="create"
      >
        Create
      </button>
    </div>

    <p v-if="loading" class="text-sm text-gray-500">Loading…</p>

    <div class="grid gap-3 lg:grid-cols-4">
      <div v-for="col in byColumn" :key="col.key">
        <h2 class="mb-2 flex items-center gap-2 text-sm font-semibold text-gray-900">
          {{ col.label }}
          <span class="rounded bg-gray-100 px-1.5 text-xs text-gray-600">{{ col.items.length }}</span>
        </h2>
        <div class="space-y-2">
          <p
            v-if="!col.items.length"
            class="rounded border border-dashed border-gray-200 p-3 text-xs text-gray-400"
          >
            Nothing here.
          </p>
          <div
            v-for="task in col.items"
            :key="task.id"
            class="rounded-lg border-l-4 bg-white p-3 shadow-sm"
            :class="col.tone"
          >
            <p class="text-sm font-medium text-gray-900">{{ task.title }}</p>
            <p v-if="task.entity_name" class="text-xs text-gray-500">{{ task.entity_name }}</p>

            <div class="mt-2 flex flex-wrap items-center gap-1.5 text-xs">
              <span class="rounded px-1.5 py-0.5" :class="PRIORITY_TONE[task.priority]">
                {{ task.priority }}
              </span>
              <span v-if="task.due_on" :class="overdue(task) ? 'text-red-700' : 'text-gray-500'">
                due {{ task.due_on }}
              </span>
              <span v-if="task.checklist_total" class="text-gray-500">
                {{ task.checklist_done }}/{{ task.checklist_total }}
              </span>
            </div>

            <div v-if="task.checklist_total" class="mt-1.5 h-1 rounded bg-gray-100">
              <div
                class="h-1 rounded bg-green-500"
                :style="{ width: `${(task.checklist_done / task.checklist_total) * 100}%` }"
              />
            </div>

            <p v-if="task.blocked_reason" class="mt-2 text-xs text-amber-800">
              {{ task.blocked_reason }}
            </p>

            <div class="mt-2 flex flex-wrap gap-2 text-xs">
              <button
                v-if="task.checklist_total"
                class="text-blue-700 hover:underline"
                @click="toggleChecklist(task)"
              >
                {{ openTask === task.id ? "Hide steps" : "Steps" }}
              </button>
              <button
                v-if="task.status !== 'in_progress'"
                class="text-gray-600 hover:underline"
                @click="move(task, 'in_progress')"
              >
                Start
              </button>
              <button
                v-if="task.status !== 'blocked' && task.status !== 'done'"
                class="text-amber-700 hover:underline"
                @click="move(task, 'blocked')"
              >
                Block
              </button>
              <button
                v-if="task.status !== 'done'"
                class="text-green-700 hover:underline"
                @click="move(task, 'done')"
              >
                Done
              </button>
              <button
                v-if="task.status === 'done'"
                class="text-gray-600 hover:underline"
                @click="move(task, 'in_progress')"
              >
                Reopen
              </button>
            </div>

            <ul v-if="openTask === task.id" class="mt-2 space-y-1 border-t border-gray-100 pt-2">
              <li
                v-for="item in checklists[task.id] ?? []"
                :key="item.id"
                class="flex items-start gap-2 text-xs"
              >
                <input
                  type="checkbox"
                  :checked="item.is_done"
                  class="mt-0.5 rounded border-gray-300"
                  @change="tick(task, item)"
                />
                <span>
                  <span :class="item.is_done ? 'text-gray-400 line-through' : 'text-gray-800'">
                    {{ item.label }}
                  </span>
                  <span v-if="item.statutory_note" class="block text-gray-500">
                    {{ item.statutory_note }}
                  </span>
                </span>
              </li>
            </ul>
          </div>
        </div>
      </div>
    </div>

    <details v-if="cancelled.length" class="mt-5">
      <summary class="cursor-pointer text-sm text-gray-500">
        {{ cancelled.length }} cancelled
      </summary>
      <ul class="mt-2 space-y-1 text-sm text-gray-500">
        <li v-for="t in cancelled" :key="t.id">{{ t.title }}</li>
      </ul>
    </details>
  </div>
</template>
