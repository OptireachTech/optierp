<script setup lang="ts">
// My reminders (docs/REMINDERS_AND_NOTIFICATIONS_PLAN.md §7, §10.5, §11): one row per reminder type,
// grouped by category; columns On, one per channel the server lists (never hard-coded), Scope and
// Timing. Saves on each change. For one company or all my companies. Pause, daily summary, and the
// records I stopped reminders about.
import { computed, onMounted, ref, watch } from "vue";
import { useRoute } from "vue-router";
import {
  confirmMobile,
  errorText,
  listMutes,
  myReminders,
  resetType,
  saveMobile,
  unmute,
  updateGeneral,
  updateType,
  type MobileOut,
  type Mute,
  type MyReminders,
  type ReminderTypeOut,
} from "@/api/reminders";
import { useAuthStore } from "@/stores/auth";

const route = useRoute();
const auth = useAuthStore();

const data = ref<MyReminders | null>(null);
const mutes = ref<Mute[]>([]);
const scopeChoice = ref<string>("this"); // "all" or a company id
const loading = ref(false);
const savingKey = ref<string | null>(null);
const error = ref<string | null>(null);
const saved = ref<string | null>(null);
const openKey = ref<string | null>(typeof route.query.type === "string" ? route.query.type : null);

const EMAIL_LABELS: Record<string, string> = { instant: "Right away", digest: "Daily summary", off: "Off" };
const SOURCE_LABELS: Record<string, string> = {
  role_default: "Default for your role",
  all_companies: "Your setting for all companies",
  this_company: "Your setting for this company",
  compulsory: "Required by the company",
};

const allCompanies = computed(() => scopeChoice.value === "all");
const companyId = computed(() =>
  scopeChoice.value === "all" ? null : scopeChoice.value === "this" ? auth.companyId : scopeChoice.value,
);
const byCategory = computed(() => {
  const out: { key: string; label: string; enabled: number; types: ReminderTypeOut[] }[] = [];
  for (const c of data.value?.categories ?? []) {
    out.push({ key: c.key, label: c.label, enabled: c.enabled_count, types: (data.value?.types ?? []).filter((t) => t.category === c.key) });
  }
  return out;
});
const pausedUntil = ref<string>("");
const digestEnabled = ref(true);
const digestTime = ref("09:00");
// My mobile number: to sign in with a code, and for WhatsApp. In development simulation the code is
// shown here instead of being sent.
const mobileInput = ref("");
const mobileCode = ref("");
const mobileSent = ref<MobileOut | null>(null);
const mobileBusy = ref(false);

async function load(): Promise<void> {
  loading.value = true;
  error.value = null;
  try {
    data.value = await myReminders({ company_id: companyId.value, all_companies: allCompanies.value });
    pausedUntil.value = data.value.general.paused_until ?? "";
    digestEnabled.value = data.value.general.digest.enabled;
    digestTime.value = data.value.general.digest.time;
    mobileInput.value = data.value.general.mobile?.number ?? "";
    mutes.value = await listMutes();
  } catch (e) {
    error.value = errorText(e);
  } finally {
    loading.value = false;
  }
}

function flash(text: string): void {
  saved.value = text;
  setTimeout(() => (saved.value = null), 2000);
}

function body(extra: Record<string, unknown>): Record<string, unknown> {
  return allCompanies.value
    ? { for: "all_companies", ...extra }
    : { for: "this_company", company_id: companyId.value, ...extra };
}

async function change(t: ReminderTypeOut, extra: Record<string, unknown>): Promise<void> {
  savingKey.value = t.key;
  error.value = null;
  try {
    const updated = await updateType(t.key, body(extra));
    const i = data.value!.types.findIndex((x) => x.key === t.key);
    data.value!.types[i] = updated;
    recount();
    flash("Saved");
  } catch (e) {
    error.value = errorText(e);
  } finally {
    savingKey.value = null;
  }
}

function recount(): void {
  if (!data.value) return;
  for (const c of data.value.categories) {
    const ts = data.value.types.filter((t) => t.category === c.key);
    c.enabled_count = ts.filter((t) => t.setting.enabled).length;
    c.total = ts.length;
  }
}

async function reset(t: ReminderTypeOut): Promise<void> {
  savingKey.value = t.key;
  try {
    const updated = await resetType(t.key, { for: allCompanies.value ? "all_companies" : "this_company", company_id: companyId.value });
    const i = data.value!.types.findIndex((x) => x.key === t.key);
    data.value!.types[i] = updated;
    recount();
    flash("Back to the default");
  } catch (e) {
    error.value = errorText(e);
  } finally {
    savingKey.value = null;
  }
}

function toggleDay(t: ReminderTypeOut, field: "before_days" | "after_days", day: number): void {
  const current = new Set(t.setting[field]);
  if (current.has(day)) current.delete(day);
  else current.add(day);
  void change(t, { [field]: [...current].sort((a, b) => a - b) });
}

function summary(t: ReminderTypeOut): string {
  if (!t.setting.enabled) return "Off";
  const parts = ["In the app"];
  const email = t.setting.channels.email;
  if (email && email !== "off") parts.push(email === "instant" ? "Email right away" : "Daily summary email");
  for (const c of data.value?.channels ?? []) {
    if (c.key === "in_app" || c.key === "email") continue;
    const mode = t.setting.channels[c.key];
    if (mode && mode !== "off") parts.push(c.label);
  }
  return parts.join(" · ");
}

function dayLabel(d: number, kind: "before" | "after"): string {
  if (kind === "before") return d === 0 ? "On the day" : `${d} day${d === 1 ? "" : "s"} before`;
  return `${d} day${d === 1 ? "" : "s"} after`;
}

async function saveGeneral(extra: Record<string, unknown>): Promise<void> {
  error.value = null;
  try {
    const g = await updateGeneral(extra);
    data.value!.general = g;
    flash("Saved");
  } catch (e) {
    error.value = errorText(e);
  }
}

async function sendMobileCode(): Promise<void> {
  mobileBusy.value = true;
  error.value = null;
  try {
    mobileSent.value = await saveMobile(mobileInput.value);
    mobileCode.value = "";
    if (data.value?.general.mobile) {
      data.value.general.mobile.number = mobileSent.value.number;
      data.value.general.mobile.verified = mobileSent.value.verified;
    }
    mobileInput.value = mobileSent.value.number ?? mobileInput.value;
  } catch (e) {
    error.value = errorText(e);
  } finally {
    mobileBusy.value = false;
  }
}

async function confirmMobileCode(): Promise<void> {
  mobileBusy.value = true;
  error.value = null;
  try {
    const out = await confirmMobile(mobileCode.value);
    if (data.value?.general.mobile) {
      data.value.general.mobile.number = out.number;
      data.value.general.mobile.verified = out.verified;
    }
    mobileSent.value = null;
    mobileCode.value = "";
    flash("Number confirmed");
  } catch (e) {
    error.value = errorText(e);
  } finally {
    mobileBusy.value = false;
  }
}

async function doUnmute(m: Mute): Promise<void> {
  try {
    await unmute(m.id);
    mutes.value = mutes.value.filter((x) => x.id !== m.id);
    flash("Reminders back on for that record");
  } catch (e) {
    error.value = errorText(e);
  }
}

watch(scopeChoice, () => void load());
onMounted(load);
</script>

<template>
  <div class="max-w-5xl">
    <div class="mb-4">
      <RouterLink to="/notifications" class="text-xs text-gray-500 hover:underline">← Notifications</RouterLink>
      <h1 class="text-xl font-semibold text-gray-900">My reminders</h1>
      <p class="max-w-3xl text-sm text-gray-500">
        Choose what you are reminded about and how. You only see the reminders your roles allow. Changes save as you make them.
      </p>
    </div>

    <p v-if="error" class="mb-3 rounded border border-red-200 bg-red-50 p-3 text-sm text-red-800">{{ error }}</p>
    <p v-if="saved" class="fixed bottom-4 right-4 z-30 rounded bg-gray-900 px-3 py-2 text-sm text-white shadow">{{ saved }}</p>
    <p v-if="loading && !data" class="text-sm text-gray-500">Loading…</p>

    <template v-if="data">
      <div class="mb-4 grid gap-3 md:grid-cols-2">
        <div class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
          <p class="text-xs font-semibold uppercase text-gray-400">Pause all reminders</p>
          <div class="mt-2 flex items-center gap-2 text-sm">
            <input v-model="pausedUntil" type="date" class="rounded border border-gray-300 px-2 py-1" data-testid="pause-until" />
            <button class="rounded bg-gray-800 px-3 py-1 text-white" @click="saveGeneral({ paused_until: pausedUntil || null })">
              {{ pausedUntil ? "Pause until then" : "Save" }}
            </button>
            <button v-if="data.general.paused_until" class="text-primary hover:underline" @click="pausedUntil = ''; saveGeneral({ paused_until: null })">Resume now</button>
          </div>
          <p class="mt-1 text-xs text-gray-500">
            {{ data.general.paused_until ? `Paused until ${data.general.paused_until}: they still appear in the app, but no emails.` : "Not paused." }}
          </p>
        </div>
        <div class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
          <p class="text-xs font-semibold uppercase text-gray-400">Daily summary email</p>
          <label class="mt-2 flex items-center gap-2 text-sm">
            <input v-model="digestEnabled" type="checkbox" @change="saveGeneral({ digest: { enabled: digestEnabled } })" />
            One email a day with what needs you
          </label>
          <div class="mt-1 flex items-center gap-2 text-sm">
            <span class="text-gray-500">at</span>
            <input v-model="digestTime" type="time" class="rounded border border-gray-300 px-2 py-1" :disabled="!digestEnabled"
                   @change="saveGeneral({ digest: { time: digestTime } })" />
            <span class="text-xs text-gray-500">{{ data.general.time_zone }}</span>
          </div>
        </div>
        <div v-if="data.general.mobile" class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm md:col-span-2" data-testid="mobile-card">
          <div class="flex flex-wrap items-baseline justify-between gap-2">
            <p class="text-xs font-semibold uppercase text-gray-400">My mobile number</p>
            <span v-if="data.general.mobile.verified" class="rounded bg-green-50 px-2 py-0.5 text-xs text-green-700" data-testid="mobile-confirmed">
              Confirmed: {{ data.general.mobile.number }}
            </span>
            <span v-else-if="data.general.mobile.number" class="rounded bg-gray-100 px-2 py-0.5 text-xs text-gray-600">Not confirmed yet</span>
          </div>
          <p class="mt-1 text-xs text-gray-500">
            Lets you sign in with a code instead of your password{{ data.channels.some((c) => c.key === "whatsapp") ? ", and get reminders on WhatsApp" : "" }}.
          </p>
          <div class="mt-2 flex flex-wrap items-center gap-2 text-sm">
            <input v-model="mobileInput" type="tel" placeholder="98123 45678" class="rounded border border-gray-300 px-2 py-1" data-testid="mobile-input" />
            <button class="rounded bg-gray-800 px-3 py-1 text-white disabled:opacity-50" :disabled="mobileBusy || !mobileInput.trim() || !data.general.mobile.codes" data-testid="mobile-send" @click="sendMobileCode">
              {{ data.general.mobile.verified && mobileInput === data.general.mobile.number ? "Confirm again" : "Send code" }}
            </button>
            <span v-if="!data.general.mobile.codes" class="text-xs text-gray-500">Codes cannot be sent yet.</span>
          </div>
          <div v-if="mobileSent?.code_sent" class="mt-3 space-y-2">
            <p v-if="mobileSent.simulated_code" class="rounded border border-amber-200 bg-amber-50 p-2 text-sm text-amber-900" data-testid="mobile-simulated-code">
              Simulation: no message was sent. Your code is
              <span class="ml-1 font-mono text-lg font-semibold tracking-widest">{{ mobileSent.simulated_code }}</span>
            </p>
            <div class="flex items-center gap-2 text-sm">
              <input v-model="mobileCode" inputmode="numeric" autocomplete="one-time-code" maxlength="6" placeholder="6-digit code"
                     class="w-32 rounded border border-gray-300 px-2 py-1 font-mono tracking-widest" data-testid="mobile-code" />
              <button class="rounded bg-primary px-3 py-1 text-white disabled:opacity-50" :disabled="mobileBusy || mobileCode.trim().length < 6"
                      data-testid="mobile-confirm" @click="confirmMobileCode">Confirm</button>
            </div>
          </div>
          <p v-else-if="mobileSent?.note" class="mt-2 text-xs text-gray-500">{{ mobileSent.note }}</p>
        </div>
      </div>

      <div class="mb-3 flex flex-wrap items-center gap-2 text-sm">
        <span class="text-gray-500">Settings for</span>
        <select v-model="scopeChoice" class="rounded border border-gray-300 px-2 py-1" data-testid="settings-scope">
          <option value="this">This company{{ data.applies_to.company_name && !allCompanies ? ` (${data.applies_to.company_name})` : "" }}</option>
          <option v-if="data.companies.length > 1" value="all">All my companies</option>
          <template v-if="data.companies.length > 1">
            <option v-for="c in data.companies.filter((x) => x.company_id !== auth.companyId)" :key="c.company_id" :value="c.company_id">
              {{ c.company_name }}
            </option>
          </template>
        </select>
        <span v-if="allCompanies" class="text-xs text-gray-500">A setting for one company wins over this.</span>
      </div>

      <div v-for="cat in byCategory" :key="cat.key" class="mb-5">
        <h2 class="mb-1 flex items-baseline gap-2 text-sm font-semibold text-gray-800">
          {{ cat.label }}
          <span class="text-xs font-normal text-gray-400">{{ cat.enabled }} of {{ cat.types.length }} on</span>
        </h2>
        <div class="overflow-hidden rounded-lg border border-gray-200 bg-white shadow-sm">
          <table class="w-full text-sm">
            <thead class="bg-gray-50 text-left text-xs text-gray-500">
              <tr>
                <th class="px-3 py-2 font-medium">Reminder</th>
                <th class="w-14 px-2 py-2 font-medium">On</th>
                <th v-for="c in data.channels" :key="c.key" class="px-2 py-2 font-medium">{{ c.label }}</th>
                <th class="px-2 py-2 font-medium">Scope</th>
                <th class="px-2 py-2 font-medium" />
              </tr>
            </thead>
            <tbody class="divide-y divide-gray-100">
              <template v-for="t in cat.types" :key="t.key">
                <tr :class="openKey === t.key ? 'bg-primary/5' : ''" :data-testid="`reminder-row-${t.key}`">
                  <td class="px-3 py-2">
                    <div class="font-medium text-gray-900">{{ t.label }}</div>
                    <div class="text-xs text-gray-500">{{ summary(t) }}</div>
                    <div v-if="t.locked" class="text-xs text-amber-800">🔒 {{ t.locked_reason }}</div>
                  </td>
                  <td class="px-2 py-2">
                    <input
                      type="checkbox"
                      :checked="t.setting.enabled"
                      :disabled="(t.locked && t.setting.enabled) || savingKey === t.key"
                      :aria-label="`${t.label} on`"
                      @change="change(t, { enabled: ($event.target as HTMLInputElement).checked })"
                    />
                  </td>
                  <td v-for="c in data.channels" :key="c.key" class="px-2 py-2">
                    <span v-if="t.supports.channels[c.key]?.locked" class="text-xs text-gray-500">Always</span>
                    <select
                      v-else-if="t.supports.channels[c.key]?.modes"
                      :value="t.setting.channels[c.key] ?? 'off'"
                      class="rounded border border-gray-300 px-1 py-0.5 text-xs"
                      :disabled="!t.setting.enabled || savingKey === t.key"
                      @change="change(t, { channels: { [c.key]: ($event.target as HTMLSelectElement).value } })"
                    >
                      <option v-for="m in t.supports.channels[c.key]!.modes" :key="m" :value="m">{{ c.key === "email" ? EMAIL_LABELS[m] ?? m : m }}</option>
                    </select>
                  </td>
                  <td class="px-2 py-2">
                    <select
                      v-if="t.supports.scope.length"
                      :value="t.setting.scope"
                      class="rounded border border-gray-300 px-1 py-0.5 text-xs"
                      :disabled="!t.setting.enabled || savingKey === t.key"
                      @change="change(t, { scope: ($event.target as HTMLSelectElement).value })"
                    >
                      <option value="mine">Only mine</option>
                      <option value="all">Everything I can see</option>
                    </select>
                    <span v-else class="text-xs text-gray-400">—</span>
                  </td>
                  <td class="whitespace-nowrap px-2 py-2 text-right">
                    <button class="text-xs text-primary hover:underline" @click="openKey = openKey === t.key ? null : t.key">
                      {{ openKey === t.key ? "Close" : "More" }}
                    </button>
                  </td>
                </tr>
                <tr v-if="openKey === t.key" class="bg-primary/5">
                  <td :colspan="4 + data.channels.length" class="px-3 pb-3">
                    <p class="mb-2 text-xs text-gray-600">{{ t.description }}</p>
                    <div v-if="t.supports.before_days.length" class="mb-1 flex flex-wrap items-center gap-2 text-xs">
                      <span class="w-24 text-gray-500">Before due</span>
                      <label v-for="d in t.supports.before_days" :key="`b${d}`" class="flex items-center gap-1">
                        <input type="checkbox" :checked="t.setting.before_days.includes(d)" :disabled="!t.setting.enabled"
                               @change="toggleDay(t, 'before_days', d)" />
                        {{ dayLabel(d, "before") }}
                      </label>
                    </div>
                    <div v-if="t.supports.after_days.length" class="mb-1 flex flex-wrap items-center gap-2 text-xs">
                      <span class="w-24 text-gray-500">First after due</span>
                      <label v-for="d in t.supports.after_days" :key="`a${d}`" class="flex items-center gap-1">
                        <input type="radio" :name="`after-${t.key}`" :checked="t.setting.after_days[0] === d" :disabled="!t.setting.enabled"
                               @change="change(t, { after_days: [d] })" />
                        {{ dayLabel(d, "after") }}
                      </label>
                    </div>
                    <div v-if="t.supports.repeat_every_days.length" class="mb-1 flex flex-wrap items-center gap-2 text-xs">
                      <span class="w-24 text-gray-500">Then repeat</span>
                      <select :value="t.setting.repeat_every_days" class="rounded border border-gray-300 px-1 py-0.5"
                              :disabled="!t.setting.enabled"
                              @change="change(t, { repeat_every_days: Number(($event.target as HTMLSelectElement).value) })">
                        <option v-for="r in t.supports.repeat_every_days" :key="r" :value="r">{{ r === 0 ? "Never" : `Every ${r} days` }}</option>
                      </select>
                    </div>
                    <div class="mt-2 flex items-center gap-3 text-xs text-gray-500">
                      <span>{{ SOURCE_LABELS[t.source] ?? t.source }}</span>
                      <button v-if="t.source === 'this_company' || t.source === 'all_companies'" class="text-primary hover:underline" @click="reset(t)">
                        Reset to default
                      </button>
                    </div>
                  </td>
                </tr>
              </template>
            </tbody>
          </table>
        </div>
      </div>

      <div class="mb-6 rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
        <p class="text-xs font-semibold uppercase text-gray-400">Stopped reminders</p>
        <p v-if="!mutes.length" class="mt-1 text-sm text-gray-500">None. Use "Stop reminding me about this" on a notification.</p>
        <ul v-else class="mt-1 divide-y divide-gray-100 text-sm">
          <li v-for="m in mutes" :key="m.id" class="flex items-center justify-between gap-3 py-1.5">
            <span class="min-w-0 truncate">
              {{ m.label || m.record_key }}
              <span class="text-xs text-gray-500">· {{ m.type_label || "every reminder" }}<template v-if="data.companies.length > 1"> · {{ m.company_name }}</template></span>
            </span>
            <button class="shrink-0 text-xs text-primary hover:underline" @click="doUnmute(m)">Remind me again</button>
          </li>
        </ul>
      </div>
    </template>
  </div>
</template>
