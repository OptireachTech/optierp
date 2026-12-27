<script setup lang="ts">
// Notifications (docs/REMINDERS_AND_NOTIFICATIONS_PLAN.md §10.2, §11): every notification of mine,
// in all my companies or one; unread / all / resolved; one chip per category; read and unread,
// snooze, "stop reminding me", "why am I getting this?", bundles (?group=<id>), and Mark filed on a
// GST or TDS return.
import { computed, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import {
  CATEGORY_LABELS,
  errorText,
  groupItems,
  iconFor,
  isOverdue,
  listNotifications,
  markAllRead,
  markFiled,
  markRead,
  markUnread,
  mute,
  snooze,
  timeAgo,
  why,
  type AppNotification,
  type GroupItem,
} from "@/api/reminders";
import { useAuthStore } from "@/stores/auth";
import { useNotificationsStore } from "@/stores/notifications";

const route = useRoute();
const router = useRouter();
const auth = useAuthStore();
const store = useNotificationsStore();

const items = ref<AppNotification[]>([]);
const total = ref(0);
const page = ref(1);
const PAGE_SIZE = 20;
const status = ref<"all" | "unread" | "resolved">("all");
const category = ref<string | null>(null);
const companyId = ref<string | null>(null); // null: all my companies
const loading = ref(false);
const error = ref<string | null>(null);
const notice = ref<string | null>(null);
const selected = ref<Set<string>>(new Set());
const menuFor = ref<string | null>(null);
const whyFor = ref<{ id: string; text: string; path: string } | null>(null);
const snoozeFor = ref<string | null>(null);
const snoozeDate = ref("");
const filing = ref<{ n: AppNotification; filedOn: string; reference: string } | null>(null);

const group = ref<{ notification: AppNotification; items: GroupItem[] } | null>(null);

const categories = computed(() => {
  const seen = new Set(items.value.map((n) => n.category).filter(Boolean) as string[]);
  if (category.value) seen.add(category.value);
  return Object.keys(CATEGORY_LABELS).filter((k) => seen.has(k));
});

function sectionOf(n: AppNotification): string {
  const d = new Date(n.updated_at ?? n.created_at);
  const today = new Date();
  const start = new Date(today.getFullYear(), today.getMonth(), today.getDate()).getTime();
  if (d.getTime() >= start) return "Today";
  if (d.getTime() >= start - 86_400_000) return "Yesterday";
  return "Earlier";
}

const sections = computed(() => {
  const out: { title: string; rows: AppNotification[] }[] = [];
  for (const n of items.value) {
    const title = sectionOf(n);
    let sec = out.find((s) => s.title === title);
    if (!sec) out.push((sec = { title, rows: [] }));
    sec.rows.push(n);
  }
  return out;
});

async function load(reset = true): Promise<void> {
  if (reset) page.value = 1;
  loading.value = true;
  error.value = null;
  try {
    const res = await listNotifications({
      page: page.value,
      page_size: PAGE_SIZE,
      status: status.value,
      category: category.value,
      all_companies: companyId.value === null,
      company_id: companyId.value,
    });
    items.value = reset ? res.items : [...items.value, ...res.items];
    total.value = res.total;
    selected.value = new Set();
  } catch (e) {
    error.value = errorText(e);
  } finally {
    loading.value = false;
  }
}

async function loadMore(): Promise<void> {
  page.value += 1;
  await load(false);
}

async function openGroup(id: string): Promise<void> {
  try {
    group.value = await groupItems(id);
  } catch (e) {
    error.value = errorText(e);
    group.value = null;
  }
}

watch(
  () => route.query.group,
  (g) => {
    if (typeof g === "string" && g) void openGroup(g);
    else group.value = null;
  },
  { immediate: true },
);

watch([status, category, companyId], () => void load());

function replace(n: AppNotification): void {
  const i = items.value.findIndex((x) => x.id === n.id);
  if (i >= 0) items.value[i] = n;
}

async function openOne(n: AppNotification): Promise<void> {
  menuFor.value = null;
  if (n.group) {
    if (!n.read_at) replace(await markRead(n.id));
    await router.push({ path: "/notifications", query: { group: n.id } });
    void store.refresh();
    return;
  }
  const msg = await store.open(n, router);
  if (msg) error.value = msg;
}

async function openItem(it: GroupItem): Promise<void> {
  const target = it.link?.web_path;
  const cid = it.link?.company_id;
  if (cid && cid !== auth.companyId && group.value) {
    const msg = await store.open({ ...group.value.notification, link: it.link, group: null }, router);
    if (msg) error.value = msg;
    return;
  }
  if (target) await router.push(target);
}

async function toggleRead(n: AppNotification): Promise<void> {
  menuFor.value = null;
  try {
    replace(n.read_at ? await markUnread(n.id) : await markRead(n.id));
    void store.refresh();
  } catch (e) {
    error.value = errorText(e);
  }
}

async function doSnooze(n: AppNotification, preset: string | null): Promise<void> {
  try {
    if (preset) await snooze(n.id, { preset });
    else if (snoozeDate.value) await snooze(n.id, { until: new Date(`${snoozeDate.value}T09:00:00`).toISOString() });
    else return;
    snoozeFor.value = null;
    menuFor.value = null;
    items.value = items.value.filter((x) => x.id !== n.id);
    total.value = Math.max(0, total.value - 1);
    notice.value = "Snoozed. It will come back unread.";
    void store.refresh();
  } catch (e) {
    error.value = errorText(e);
  }
}

async function doMute(n: AppNotification): Promise<void> {
  menuFor.value = null;
  if (!confirm(`Stop reminding you about "${n.title}"? You can start again from your reminder settings.`)) return;
  try {
    replace(await mute(n.id, true));
    notice.value = "You will not be reminded about this again.";
    void store.refresh();
  } catch (e) {
    error.value = errorText(e);
  }
}

async function showWhy(n: AppNotification): Promise<void> {
  menuFor.value = null;
  try {
    const w = await why(n.id);
    whyFor.value = { id: n.id, text: w.why, path: w.settings_path };
  } catch (e) {
    error.value = errorText(e);
  }
}

function obligationKey(n: AppNotification): string | null {
  const key = n.link?.id ?? n.reference_id ?? null;
  if (key && /^(GSTR1|GSTR3B):\d{4}-\d{2}$|^TDSRET:\d{4}-Q[1-4]$/.test(key)) return key;
  const d = (n.data ?? {}) as Record<string, unknown>;
  return typeof d.obligation_key === "string" ? d.obligation_key : null;
}

function startFiling(n: AppNotification): void {
  menuFor.value = null;
  filing.value = { n, filedOn: new Date().toISOString().slice(0, 10), reference: "" };
}

async function saveFiling(): Promise<void> {
  const f = filing.value;
  if (!f) return;
  const key = obligationKey(f.n);
  if (!key) {
    error.value = "This notification does not name a return.";
    return;
  }
  try {
    if (f.n.company_id !== auth.companyId) {
      const msg = await store.open(f.n, router);
      if (msg) {
        error.value = msg;
        return;
      }
    }
    await markFiled({ obligation_key: key, filed_on: f.filedOn, reference: f.reference || null });
    filing.value = null;
    notice.value = "Marked filed. Its reminders stop for everyone.";
    await load();
    void store.refresh();
  } catch (e) {
    error.value = errorText(e);
  }
}

async function readSelected(): Promise<void> {
  for (const id of selected.value) {
    const n = items.value.find((x) => x.id === id);
    if (n && !n.read_at) replace(await markRead(id));
  }
  selected.value = new Set();
  void store.refresh();
}

async function readAllHere(): Promise<void> {
  try {
    await markAllRead({
      all_companies: companyId.value === null,
      company_id: companyId.value ?? undefined,
      category: category.value ?? undefined,
    });
    await load();
    void store.refresh();
  } catch (e) {
    error.value = errorText(e);
  }
}

function toggleSelect(id: string): void {
  const s = new Set(selected.value);
  if (s.has(id)) s.delete(id);
  else s.add(id);
  selected.value = s;
}

function closeGroup(): void {
  void router.push({ path: "/notifications" });
}

onMounted(async () => {
  await store.refresh();
  await load();
});
</script>

<template>
  <div class="max-w-4xl">
    <div class="mb-4 flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 class="text-xl font-semibold text-gray-900">Notifications</h1>
        <p class="text-sm text-gray-500">Reminders and alerts for you. Change what you get in
          <RouterLink to="/notifications/settings" class="text-primary hover:underline">My reminders</RouterLink>.
        </p>
      </div>
      <div class="flex items-center gap-2">
        <button v-if="selected.size" class="rounded border border-gray-300 px-3 py-1.5 text-sm hover:bg-gray-50" @click="readSelected">
          Mark {{ selected.size }} read
        </button>
        <button class="rounded border border-gray-300 px-3 py-1.5 text-sm hover:bg-gray-50" data-testid="notifications-read-all" @click="readAllHere">
          Mark all read
        </button>
      </div>
    </div>

    <p v-if="error" class="mb-3 rounded border border-red-200 bg-red-50 p-3 text-sm text-red-800">
      {{ error }} <button class="ml-2 underline" @click="error = null">Dismiss</button>
    </p>
    <p v-if="notice" class="mb-3 rounded border border-green-200 bg-green-50 p-2 text-sm text-green-800">
      {{ notice }} <button class="ml-2 underline" @click="notice = null">OK</button>
    </p>

    <!-- A bundle: the records inside it. -->
    <div v-if="group" class="mb-6 rounded-lg border border-gray-200 bg-white shadow-sm" data-testid="notification-group">
      <div class="flex items-center justify-between border-b border-gray-100 px-4 py-3">
        <div>
          <div class="text-sm font-semibold text-gray-900">{{ group.notification.title }}</div>
          <div v-if="group.notification.company_name" class="text-xs text-gray-500">{{ group.notification.company_name }}</div>
        </div>
        <button class="text-sm text-gray-500 hover:underline" @click="closeGroup">Back to all</button>
      </div>
      <ul class="divide-y divide-gray-100">
        <li v-for="it in group.items" :key="it.record_key" class="flex items-center justify-between gap-3 px-4 py-2">
          <span class="min-w-0">
            <span class="block truncate text-sm text-gray-800">{{ it.line || it.title }}</span>
            <span v-if="it.due_label" class="text-xs" :class="it.stage?.startsWith('after_') ? 'text-red-700' : 'text-gray-500'">{{ it.due_label }}</span>
          </span>
          <button v-if="it.link?.web_path" class="shrink-0 text-sm font-medium text-primary hover:underline" @click="openItem(it)">Open</button>
        </li>
      </ul>
    </div>

    <div class="mb-3 flex flex-wrap items-center gap-2">
      <select
        v-if="store.multiCompany"
        v-model="companyId"
        class="rounded border border-gray-300 px-2 py-1 text-sm"
        data-testid="notifications-company"
      >
        <option :value="null">All companies</option>
        <option v-for="c in store.companies" :key="c.company_id" :value="c.company_id">
          {{ c.company_name }}{{ c.unread_count ? ` (${c.unread_count})` : "" }}
        </option>
      </select>
      <button
        v-for="s in (['all', 'unread', 'resolved'] as const)"
        :key="s"
        class="rounded-full border px-3 py-1 text-xs font-medium"
        :class="status === s ? 'border-primary bg-primary/10 text-primary' : 'border-gray-300 text-gray-600 hover:bg-gray-50'"
        @click="status = s"
      >{{ s === "all" ? "All" : s === "unread" ? "Unread" : "Resolved" }}</button>
      <span class="mx-1 h-4 w-px bg-gray-200" />
      <button
        v-for="c in categories"
        :key="c"
        class="rounded-full border px-3 py-1 text-xs"
        :class="category === c ? 'border-primary bg-primary/10 text-primary' : 'border-gray-300 text-gray-600 hover:bg-gray-50'"
        @click="category = category === c ? null : c"
      >{{ CATEGORY_LABELS[c] }}</button>
    </div>

    <p v-if="loading && !items.length" class="text-sm text-gray-500">Loading…</p>
    <div v-else-if="!items.length" class="rounded-lg border border-dashed border-gray-300 p-8 text-center text-sm text-gray-500">
      You're all caught up.
      <RouterLink to="/notifications/settings" class="block pt-1 text-primary hover:underline">Choose what you get reminded about</RouterLink>
    </div>

    <div v-for="sec in sections" :key="sec.title" class="mb-4">
      <h2 class="mb-1 text-xs font-semibold uppercase tracking-wider text-gray-400">{{ sec.title }}</h2>
      <ul class="divide-y divide-gray-100 rounded-lg border border-gray-200 bg-white shadow-sm">
        <li
          v-for="n in sec.rows"
          :key="n.id"
          class="relative flex gap-3 px-3 py-3"
          :class="n.resolved_at ? 'bg-gray-50 opacity-70' : ''"
          data-testid="notification-row"
        >
          <input type="checkbox" class="mt-1" :checked="selected.has(n.id)" @change="toggleSelect(n.id)" />
          <span aria-hidden="true" class="mt-0.5 w-5 shrink-0 text-center">{{ iconFor(n) }}</span>
          <button type="button" class="min-w-0 flex-1 text-left" @click="openOne(n)">
            <span class="block text-sm" :class="n.read_at ? 'text-gray-700' : 'font-semibold text-gray-900'">
              {{ n.title }}
              <span v-if="n.priority === 'high' && !n.resolved_at" class="ml-1 rounded bg-amber-100 px-1.5 text-[10px] font-medium text-amber-800">waiting on you</span>
            </span>
            <span v-if="n.body" class="line-clamp-2 block text-sm text-gray-500">{{ n.body }}</span>
            <span class="mt-1 flex flex-wrap items-center gap-2 text-xs text-gray-400">
              <span v-if="store.multiCompany && n.company_name" class="text-gray-500">{{ n.company_name }}</span>
              <span>{{ timeAgo(n.updated_at ?? n.created_at) }}</span>
              <span v-if="n.type_label">· {{ n.type_label }}</span>
              <span
                v-if="n.due_label && !n.resolved_at"
                class="rounded px-1.5 py-0.5"
                :class="isOverdue(n) ? 'bg-red-50 text-red-700' : 'bg-gray-100 text-gray-600'"
              >{{ n.due_label }}</span>
              <span v-if="n.group" class="rounded bg-gray-100 px-1.5 py-0.5 text-gray-600">{{ n.group.label }}</span>
              <span v-if="n.resolved_at" class="text-gray-600">✓ {{ n.resolved_reason }}</span>
            </span>
          </button>
          <div class="flex shrink-0 items-start gap-1">
            <button
              v-if="n.actions.includes('mark_filed') && !n.resolved_at && obligationKey(n)"
              class="rounded border border-gray-300 px-2 py-1 text-xs hover:bg-gray-50"
              @click="startFiling(n)"
            >Mark filed</button>
            <button
              class="rounded px-2 py-1 text-gray-500 hover:bg-gray-100"
              :aria-label="`More actions for ${n.title}`"
              @click.stop="menuFor = menuFor === n.id ? null : n.id; snoozeFor = null"
            >⋯</button>
          </div>

          <div v-if="menuFor === n.id" class="absolute right-3 top-10 z-20 w-56 rounded-md border border-gray-200 bg-white py-1 text-sm shadow-lg">
            <button class="block w-full px-3 py-1.5 text-left hover:bg-gray-50" @click="toggleRead(n)">
              {{ n.read_at ? "Mark unread" : "Mark read" }}
            </button>
            <template v-if="!n.resolved_at && n.actions.includes('snooze')">
              <button class="block w-full px-3 py-1.5 text-left hover:bg-gray-50" @click="snoozeFor = snoozeFor === n.id ? null : n.id">Snooze…</button>
              <div v-if="snoozeFor === n.id" class="space-y-1 border-y border-gray-100 bg-gray-50 px-3 py-2">
                <button class="block text-left text-primary hover:underline" @click="doSnooze(n, 'later_today')">Later today</button>
                <button class="block text-left text-primary hover:underline" @click="doSnooze(n, 'tomorrow')">Tomorrow morning</button>
                <button class="block text-left text-primary hover:underline" @click="doSnooze(n, 'next_week')">Next week</button>
                <div class="flex items-center gap-1 pt-1">
                  <input v-model="snoozeDate" type="date" class="w-32 rounded border border-gray-300 px-1 text-xs" />
                  <button class="text-xs text-primary hover:underline" @click="doSnooze(n, null)">Snooze</button>
                </div>
              </div>
            </template>
            <button
              v-if="!n.resolved_at && n.actions.includes('mute')"
              class="block w-full px-3 py-1.5 text-left hover:bg-gray-50"
              @click="doMute(n)"
            >Stop reminding me about this</button>
            <button class="block w-full px-3 py-1.5 text-left hover:bg-gray-50" @click="showWhy(n)">Why am I getting this?</button>
            <RouterLink
              :to="`/notifications/settings?type=${n.kind}`"
              class="block px-3 py-1.5 hover:bg-gray-50"
            >Settings for this type</RouterLink>
          </div>
        </li>
      </ul>
    </div>

    <button
      v-if="items.length < total"
      class="mt-2 w-full rounded border border-gray-300 py-2 text-sm hover:bg-gray-50"
      :disabled="loading"
      @click="loadMore"
    >{{ loading ? "Loading…" : "Load more" }}</button>

    <!-- Why am I getting this? -->
    <div v-if="whyFor" class="fixed inset-0 z-40 flex items-center justify-center bg-black/30" @click.self="whyFor = null">
      <div class="w-full max-w-md rounded-lg bg-white p-5 shadow-xl">
        <h3 class="mb-2 text-base font-semibold text-gray-900">Why am I getting this?</h3>
        <p class="text-sm text-gray-700">{{ whyFor.text }}</p>
        <div class="mt-4 flex justify-end gap-2">
          <RouterLink :to="whyFor.path" class="rounded border border-gray-300 px-3 py-1.5 text-sm hover:bg-gray-50">Change this setting</RouterLink>
          <button class="rounded bg-gray-800 px-3 py-1.5 text-sm text-white" @click="whyFor = null">OK</button>
        </div>
      </div>
    </div>

    <!-- Mark filed -->
    <div v-if="filing" class="fixed inset-0 z-40 flex items-center justify-center bg-black/30" @click.self="filing = null">
      <div class="w-full max-w-md rounded-lg bg-white p-5 shadow-xl">
        <h3 class="mb-1 text-base font-semibold text-gray-900">Mark filed</h3>
        <p class="mb-3 text-sm text-gray-500">{{ filing.n.title }}</p>
        <label class="block text-xs text-gray-500">Filed on</label>
        <input v-model="filing.filedOn" type="date" class="mb-2 w-full rounded border border-gray-300 px-2 py-1 text-sm" />
        <label class="block text-xs text-gray-500">ARN or acknowledgement number (optional)</label>
        <input v-model="filing.reference" maxlength="80" class="w-full rounded border border-gray-300 px-2 py-1 text-sm" />
        <div class="mt-4 flex justify-end gap-2">
          <button class="rounded border border-gray-300 px-3 py-1.5 text-sm" @click="filing = null">Cancel</button>
          <button class="rounded bg-gray-800 px-3 py-1.5 text-sm text-white" @click="saveFiling">Mark filed</button>
        </div>
      </div>
    </div>
  </div>
</template>
