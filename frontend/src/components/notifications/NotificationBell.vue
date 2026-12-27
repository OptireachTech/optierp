<script setup lang="ts">
// The bell (docs/REMINDERS_AND_NOTIFICATIONS_PLAN.md §11): unread badge across my companies, a
// dropdown with the latest 8, Mark all read, See all. A small banner when something new arrives.
import { onMounted, onUnmounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { iconFor, isOverdue, markAllRead, timeAgo, type AppNotification } from "@/api/reminders";
import { useNotificationsStore } from "@/stores/notifications";

const props = withDefaults(defineProps<{ compact?: boolean; align?: "left" | "right" }>(), {
  compact: false,
  align: "left",
});

const store = useNotificationsStore();
const router = useRouter();
const route = useRoute();
const open = ref(false);
const root = ref<HTMLElement | null>(null);
const message = ref<string | null>(null);

function onDocClick(e: MouseEvent): void {
  if (open.value && root.value && !root.value.contains(e.target as Node)) open.value = false;
}
function onKey(e: KeyboardEvent): void {
  if (e.key === "Escape") open.value = false;
}

// Any page change closes the dropdown, so its links are plain router links with no click handlers of
// their own (real links: they also open in a new tab).
watch(() => route.fullPath, () => {
  open.value = false;
});

onMounted(() => {
  store.startPolling();
  document.addEventListener("click", onDocClick);
  document.addEventListener("keydown", onKey);
});
onUnmounted(() => {
  store.stopPolling();
  document.removeEventListener("click", onDocClick);
  document.removeEventListener("keydown", onKey);
});

async function toggle(): Promise<void> {
  open.value = !open.value;
  message.value = null;
  if (open.value) await store.loadLatest();
}

async function choose(n: AppNotification): Promise<void> {
  open.value = false;
  message.value = await store.open(n, router);
  if (message.value) open.value = true;
}

async function readAll(): Promise<void> {
  await markAllRead({ all_companies: true });
  await Promise.all([store.refresh(), store.loadLatest()]);
}

async function openBanner(): Promise<void> {
  const item = store.bannerItem;
  store.dismissBanner();
  if (item) await choose(item);
  else await router.push("/notifications");
}
</script>

<template>
  <div ref="root" class="relative" data-testid="notification-bell">
    <button
      type="button"
      class="relative inline-flex h-8 w-8 items-center justify-center rounded-md text-gray-600 hover:bg-gray-100 hover:text-gray-900"
      :title="store.total ? `${store.total} unread notifications` : 'Notifications'"
      :aria-label="store.total ? `${store.total} unread notifications` : 'Notifications'"
      data-testid="notification-bell-button"
      @click.stop="toggle"
    >
      <span aria-hidden="true" class="text-base leading-none">🔔</span>
      <span
        v-if="store.total"
        class="absolute -right-1 -top-1 min-w-[1.1rem] rounded-full bg-red-600 px-1 text-center text-[10px] font-semibold leading-4 text-white"
        data-testid="notification-badge"
      >{{ store.total > 99 ? "99+" : store.total }}</span>
    </button>

    <!-- The width is set inline, not by a utility class only this component uses, so a page still
         holding an older stylesheet cannot shrink the panel to its header's width. -->
    <div
      v-if="open"
      class="absolute z-50 mt-2 rounded-lg border border-gray-200 bg-white text-left shadow-lg"
      :class="props.align === 'right' ? 'right-0' : 'left-0'"
      style="width: min(24rem, calc(100vw - 2rem))"
      data-testid="notification-dropdown"
    >
      <div class="flex items-center justify-between gap-4 border-b border-gray-100 px-3 py-2">
        <span class="whitespace-nowrap text-sm font-semibold text-gray-900">Notifications</span>
        <div class="flex items-center gap-3 whitespace-nowrap text-xs">
          <button v-if="store.total" type="button" class="text-primary hover:underline" @click="readAll">Mark all read</button>
          <RouterLink
            to="/notifications/settings"
            class="font-medium text-primary hover:underline"
            data-testid="notification-settings-link"
          >
            Reminder settings
          </RouterLink>
        </div>
      </div>
      <p v-if="message" class="m-2 rounded bg-amber-50 p-2 text-xs text-amber-900">{{ message }}</p>
      <p v-if="store.loadingLatest && !store.latest.length" class="p-4 text-sm text-gray-500">Loading…</p>
      <p v-else-if="!store.latest.length" class="p-4 text-sm text-gray-500">You're all caught up.</p>
      <ul v-else class="max-h-[60vh] divide-y divide-gray-100 overflow-y-auto">
        <li v-for="n in store.latest" :key="n.id">
          <button
            type="button"
            class="flex w-full gap-3 px-3 py-2 text-left hover:bg-gray-50"
            :class="n.resolved_at ? 'opacity-60' : ''"
            @click="choose(n)"
          >
            <span aria-hidden="true" class="mt-0.5 w-5 shrink-0 text-center">{{ iconFor(n) }}</span>
            <span class="min-w-0 flex-1">
              <span class="block truncate text-sm" :class="n.read_at ? 'text-gray-700' : 'font-semibold text-gray-900'">
                {{ n.title }}
              </span>
              <span v-if="n.body" class="line-clamp-2 block text-xs text-gray-500">{{ n.body }}</span>
              <span class="mt-0.5 flex flex-wrap items-center gap-2 text-[11px] text-gray-400">
                <span v-if="store.multiCompany && n.company_name">{{ n.company_name }}</span>
                <span>{{ timeAgo(n.updated_at ?? n.created_at) }}</span>
                <span
                  v-if="n.due_label && !n.resolved_at"
                  class="rounded px-1.5 py-0.5"
                  :class="isOverdue(n) ? 'bg-red-50 text-red-700' : 'bg-gray-100 text-gray-600'"
                >{{ n.due_label }}</span>
                <span v-if="n.resolved_at" class="text-gray-500">✓ {{ n.resolved_reason }}</span>
              </span>
            </span>
            <span v-if="!n.read_at" class="mt-2 h-2 w-2 shrink-0 rounded-full bg-primary" aria-label="unread" />
          </button>
        </li>
      </ul>
      <RouterLink
        to="/notifications"
        class="block w-full border-t border-gray-100 px-3 py-2 text-center text-sm font-medium text-primary hover:bg-gray-50"
        data-testid="notification-see-all"
      >
        See all notifications
      </RouterLink>
    </div>

    <div
      v-if="store.banner"
      class="fixed bottom-4 right-4 z-50 flex max-w-sm items-center gap-3 rounded-lg border border-gray-200 bg-white px-4 py-3 shadow-lg"
      data-testid="notification-banner"
    >
      <span aria-hidden="true">🔔</span>
      <span class="min-w-0 flex-1 truncate text-sm text-gray-800">{{ store.banner }}</span>
      <button class="text-sm font-medium text-primary hover:underline" @click="openBanner">Open</button>
      <button class="text-gray-400 hover:text-gray-700" aria-label="Dismiss" @click="store.dismissBanner()">×</button>
    </div>
  </div>
</template>
