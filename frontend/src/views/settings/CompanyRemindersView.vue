<script setup lang="ts">
// Company settings → Reminders (docs/REMINDERS_AND_NOTIFICATIONS_PLAN.md §7.5, §11): which types are
// compulsory for which roles, how clients are chased on request lists, a dry-run preview of a day,
// the sending log with failures, and GST / TDS returns marked filed.
import { computed, onMounted, ref } from "vue";
import {
  companySettings,
  errorText,
  markFiled,
  preview as loadPreview,
  returnsFiled,
  saveCompanySettings,
  sendingLog,
  unmarkFiled,
  type CompanyReminderSettings,
  type LogRow,
  type Preview,
  type ReturnRow,
} from "@/api/reminders";

const tab = ref<"compulsory" | "preview" | "log" | "returns" | "requests">("compulsory");
const settings = ref<CompanyReminderSettings | null>(null);
const compulsory = ref<Record<string, Set<string>>>({});
const schedule = ref({ enabled: true, before_days: "3, 0", every_days: 3, max_reminders: 5, tell_firm_after: 3 });
const error = ref<string | null>(null);
const saved = ref(false);
const saving = ref(false);

const previewOn = ref(new Date().toISOString().slice(0, 10));
const previewData = ref<Preview | null>(null);
const previewLoading = ref(false);

const log = ref<LogRow[]>([]);
const logTotal = ref(0);
const logPage = ref(1);
const logStatus = ref("");

const returns = ref<ReturnRow[]>([]);
const marking = ref<{ row: ReturnRow; filedOn: string; reference: string } | null>(null);

const typesByCategory = computed(() => {
  const out: Record<string, CompanyReminderSettings["types"]> = {};
  for (const t of settings.value?.types ?? []) (out[t.category_label] ??= []).push(t);
  return out;
});

function fail(e: unknown): void {
  error.value = errorText(e);
}

async function load(): Promise<void> {
  error.value = null;
  try {
    settings.value = await companySettings();
    compulsory.value = {};
    for (const [k, roles] of Object.entries(settings.value.compulsory)) compulsory.value[k] = new Set(roles);
    const s = settings.value.request_schedule;
    schedule.value = { ...s, before_days: s.before_days.join(", ") };
  } catch (e) {
    fail(e);
  }
}

function isOn(type: string, role: string): boolean {
  return compulsory.value[type]?.has(role) ?? false;
}

function eligible(type: string, role: string): boolean {
  return settings.value?.roles.find((r) => r.role === role)?.eligible_types.includes(type) ?? false;
}

function toggle(type: string, role: string): void {
  const set = new Set(compulsory.value[type] ?? []);
  if (set.has(role)) set.delete(role);
  else set.add(role);
  compulsory.value = { ...compulsory.value, [type]: set };
}

async function saveCompulsory(): Promise<void> {
  saving.value = true;
  error.value = null;
  try {
    const body: Record<string, string[]> = {};
    for (const [k, set] of Object.entries(compulsory.value)) if (set.size) body[k] = [...set].sort();
    settings.value = await saveCompanySettings({ compulsory: body });
    saved.value = true;
    setTimeout(() => (saved.value = false), 2500);
  } catch (e) {
    fail(e);
  } finally {
    saving.value = false;
  }
}

async function saveSchedule(): Promise<void> {
  saving.value = true;
  error.value = null;
  try {
    const days = schedule.value.before_days.split(",").map((s) => Number(s.trim())).filter((n) => Number.isInteger(n) && n >= 0);
    settings.value = await saveCompanySettings({
      request_schedule: { ...schedule.value, before_days: days },
    });
    const s = settings.value.request_schedule;
    schedule.value = { ...s, before_days: s.before_days.join(", ") };
    saved.value = true;
    setTimeout(() => (saved.value = false), 2500);
  } catch (e) {
    fail(e);
  } finally {
    saving.value = false;
  }
}

async function runPreview(): Promise<void> {
  previewLoading.value = true;
  error.value = null;
  try {
    previewData.value = await loadPreview(previewOn.value);
  } catch (e) {
    fail(e);
  } finally {
    previewLoading.value = false;
  }
}

async function loadLog(): Promise<void> {
  try {
    const res = await sendingLog({ page: logPage.value, status: logStatus.value || undefined });
    log.value = res.items;
    logTotal.value = res.total;
  } catch (e) {
    fail(e);
  }
}

async function loadReturns(): Promise<void> {
  try {
    returns.value = await returnsFiled();
  } catch (e) {
    fail(e);
  }
}

async function saveMark(): Promise<void> {
  const m = marking.value;
  if (!m) return;
  try {
    await markFiled({ obligation_key: m.row.obligation_key, filed_on: m.filedOn, reference: m.reference || null });
    marking.value = null;
    await loadReturns();
  } catch (e) {
    fail(e);
  }
}

async function undoMark(row: ReturnRow): Promise<void> {
  if (!row.mark_id || !confirm(`Undo "filed" on ${row.form} for ${row.period}? Its reminders start again.`)) return;
  try {
    await unmarkFiled(row.mark_id);
    await loadReturns();
  } catch (e) {
    fail(e);
  }
}

function show(t: typeof tab.value): void {
  tab.value = t;
  if (t === "log" && !log.value.length) void loadLog();
  if (t === "returns" && !returns.value.length) void loadReturns();
  if (t === "preview" && !previewData.value) void runPreview();
}

const STATUS_CLASS: Record<string, string> = {
  sent: "text-green-700",
  digest: "text-gray-600",
  failed: "text-red-700",
  skipped: "text-amber-700",
  nobody: "text-red-700",
};

onMounted(load);
</script>

<template>
  <div class="max-w-6xl">
    <div class="mb-4">
      <RouterLink to="/settings" class="text-xs text-gray-500 hover:underline">← Settings</RouterLink>
      <h1 class="text-xl font-semibold text-gray-900">Reminders</h1>
      <p class="max-w-3xl text-sm text-gray-500">
        Everyone chooses their own reminders in
        <RouterLink to="/notifications/settings" class="text-primary hover:underline">My reminders</RouterLink>.
        Here you can make some compulsory for a role, see what a day's run would send, and check what went out.
      </p>
    </div>

    <p v-if="error" class="mb-3 rounded border border-red-200 bg-red-50 p-3 text-sm text-red-800">{{ error }}</p>
    <p v-if="saved" class="mb-3 rounded border border-green-200 bg-green-50 p-2 text-sm text-green-800">Saved.</p>

    <div class="mb-4 flex flex-wrap gap-1 border-b border-gray-200">
      <button
        v-for="[key, label] in ([['compulsory', 'Compulsory'], ['preview', 'Preview a day'], ['log', 'Sending log'], ['returns', 'Returns filed'], ['requests', 'Client request lists']] as const)"
        :key="key"
        class="-mb-px border-b-2 px-3 py-2 text-sm"
        :class="tab === key ? 'border-primary font-medium text-primary' : 'border-transparent text-gray-500 hover:text-gray-800'"
        :data-testid="`reminders-tab-${key}`"
        @click="show(key)"
      >{{ label }}</button>
    </div>

    <!-- Compulsory types per role -->
    <div v-if="tab === 'compulsory' && settings">
      <p class="mb-2 text-sm text-gray-600">
        Tick a role to make a reminder compulsory for everyone holding it: they cannot switch it off, and see "Required by the company".
        Only roles held in this company are shown; a dash means that role cannot see that kind of record.
      </p>
      <div class="overflow-x-auto rounded-lg border border-gray-200 bg-white shadow-sm">
        <table class="text-sm">
          <thead class="bg-gray-50 text-xs text-gray-500">
            <tr>
              <th class="sticky left-0 bg-gray-50 px-3 py-2 text-left font-medium">Reminder</th>
              <th v-for="r in settings.roles" :key="r.role" class="px-2 py-2 text-center font-medium">
                {{ r.role }}<div class="font-normal text-gray-400">{{ r.members }} {{ r.members === 1 ? "person" : "people" }}</div>
              </th>
            </tr>
          </thead>
          <tbody>
            <template v-for="(types, cat) in typesByCategory" :key="cat">
              <tr class="bg-gray-50/60"><td :colspan="1 + settings.roles.length" class="px-3 py-1 text-xs font-semibold text-gray-500">{{ cat }}</td></tr>
              <tr v-for="t in types" :key="t.key" class="border-t border-gray-100">
                <td class="sticky left-0 bg-white px-3 py-1.5 text-gray-800">{{ t.label }}</td>
                <td v-for="r in settings.roles" :key="r.role" class="px-2 py-1.5 text-center">
                  <input
                    v-if="eligible(t.key, r.role)"
                    type="checkbox"
                    :checked="isOn(t.key, r.role)"
                    :aria-label="`${t.label} compulsory for ${r.role}`"
                    @change="toggle(t.key, r.role)"
                  />
                  <span v-else class="text-gray-300">—</span>
                </td>
              </tr>
            </template>
          </tbody>
        </table>
      </div>
      <button class="mt-3 rounded bg-gray-800 px-4 py-1.5 text-sm text-white hover:bg-gray-700" :disabled="saving" data-testid="save-compulsory" @click="saveCompulsory">
        {{ saving ? "Saving…" : "Save" }}
      </button>
    </div>

    <!-- Preview -->
    <div v-if="tab === 'preview'">
      <div class="mb-3 flex items-center gap-2 text-sm">
        <span class="text-gray-500">What the 7:00 run would send on</span>
        <input v-model="previewOn" type="date" class="rounded border border-gray-300 px-2 py-1" />
        <button class="rounded bg-gray-800 px-3 py-1 text-white" :disabled="previewLoading" @click="runPreview">{{ previewLoading ? "Working…" : "Preview" }}</button>
        <span class="text-xs text-gray-400">Nothing is sent.</span>
      </div>
      <template v-if="previewData">
        <p v-if="previewData.errors.length" class="mb-2 text-xs text-amber-800">Could not check: {{ previewData.errors.join(", ") }}</p>
        <p v-if="!previewData.rows.length" class="text-sm text-gray-500">Nothing would be sent that day.</p>
        <div v-else class="overflow-x-auto rounded-lg border border-gray-200 bg-white shadow-sm">
          <table class="w-full text-sm">
            <thead class="bg-gray-50 text-left text-xs text-gray-500">
              <tr><th class="px-3 py-2">To</th><th class="px-3 py-2">Reminder</th><th class="px-3 py-2">What</th><th class="px-3 py-2">Email</th><th class="px-3 py-2">Why</th></tr>
            </thead>
            <tbody class="divide-y divide-gray-100">
              <tr v-for="(r, i) in previewData.rows" :key="i" :class="r.already_sent ? 'text-gray-400' : ''">
                <td class="whitespace-nowrap px-3 py-1.5">{{ r.user_name }}</td>
                <td class="whitespace-nowrap px-3 py-1.5">{{ r.type_label }}</td>
                <td class="px-3 py-1.5">{{ r.title }} <span v-if="r.already_sent" class="text-xs">(already sent)</span></td>
                <td class="px-3 py-1.5 text-xs">{{ r.email === "instant" ? "Right away" : r.email === "digest" ? "Daily summary" : "Off" }}</td>
                <td class="px-3 py-1.5 text-xs text-gray-500">{{ r.why }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-if="previewData.nobody.length" class="mt-4 rounded-lg border border-red-200 bg-red-50 p-3 text-sm">
          <p class="font-medium text-red-900">Would reach nobody ({{ previewData.nobody.length }})</p>
          <p class="text-xs text-red-800">No one may or wants to receive these. Make the type compulsory for a role, or ask someone to switch it on.</p>
          <ul class="mt-1 list-disc pl-5 text-xs text-red-900">
            <li v-for="n in previewData.nobody" :key="n.record_key">{{ n.type_label }}: {{ n.title }}</li>
          </ul>
        </div>
      </template>
    </div>

    <!-- Sending log -->
    <div v-if="tab === 'log'">
      <div class="mb-2 flex items-center gap-2 text-sm">
        <select v-model="logStatus" class="rounded border border-gray-300 px-2 py-1" @change="logPage = 1; loadLog()">
          <option value="">Everything</option>
          <option value="failed">Failed</option>
          <option value="nobody">Reached nobody</option>
          <option value="skipped">Skipped</option>
          <option value="sent">Sent</option>
          <option value="digest">In the daily summary</option>
        </select>
        <span class="text-xs text-gray-500">{{ logTotal }} entries</span>
      </div>
      <div class="overflow-x-auto rounded-lg border border-gray-200 bg-white shadow-sm">
        <table class="w-full text-sm">
          <thead class="bg-gray-50 text-left text-xs text-gray-500">
            <tr><th class="px-3 py-2">When</th><th class="px-3 py-2">Reminder</th><th class="px-3 py-2">To</th><th class="px-3 py-2">Channel</th><th class="px-3 py-2">Status</th><th class="px-3 py-2">Note</th></tr>
          </thead>
          <tbody class="divide-y divide-gray-100">
            <tr v-for="r in log" :key="r.id">
              <td class="whitespace-nowrap px-3 py-1.5 text-xs text-gray-500">{{ new Date(r.at).toLocaleString("en-IN") }}</td>
              <td class="px-3 py-1.5">{{ r.type_label }} <span class="text-xs text-gray-400">{{ r.stage }}</span></td>
              <td class="px-3 py-1.5">{{ r.recipient }}</td>
              <td class="px-3 py-1.5 text-xs">{{ r.channel === "in_app" ? "In the app" : r.channel }}</td>
              <td class="px-3 py-1.5 text-xs font-medium" :class="STATUS_CLASS[r.status] ?? ''">{{ r.status }}</td>
              <td class="px-3 py-1.5 text-xs text-gray-500">{{ r.reason }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="mt-2 flex gap-2 text-sm">
        <button class="rounded border border-gray-300 px-2 py-1" :disabled="logPage === 1" @click="logPage--; loadLog()">Previous</button>
        <button class="rounded border border-gray-300 px-2 py-1" :disabled="logPage * 50 >= logTotal" @click="logPage++; loadLog()">Next</button>
      </div>
    </div>

    <!-- Returns filed -->
    <div v-if="tab === 'returns'">
      <p class="mb-2 text-sm text-gray-600">
        GST and TDS returns due from three months back to six weeks ahead. Marking one filed stops its reminders for everyone.
        Only returns this company files are listed (GSTIN, not composition; TAN for TDS).
      </p>
      <p v-if="!returns.length" class="text-sm text-gray-500">No returns to show. Add the GSTIN or TAN in the company settings.</p>
      <div v-else class="overflow-x-auto rounded-lg border border-gray-200 bg-white shadow-sm">
        <table class="w-full text-sm">
          <thead class="bg-gray-50 text-left text-xs text-gray-500">
            <tr><th class="px-3 py-2">Return</th><th class="px-3 py-2">Period</th><th class="px-3 py-2">Due</th><th class="px-3 py-2">Status</th><th class="px-3 py-2" /></tr>
          </thead>
          <tbody class="divide-y divide-gray-100">
            <tr v-for="r in returns" :key="r.obligation_key" :data-testid="`return-${r.obligation_key}`">
              <td class="px-3 py-1.5">{{ r.form }}</td>
              <td class="px-3 py-1.5">{{ r.period }}</td>
              <td class="px-3 py-1.5">{{ r.due_on }}</td>
              <td class="px-3 py-1.5">
                <span v-if="r.filed" class="text-green-700">Filed {{ r.filed_on }}<span v-if="r.reference" class="text-xs text-gray-500"> · {{ r.reference }}</span></span>
                <span v-else-if="r.days_left < 0" class="text-red-700">{{ -r.days_left }} days late</span>
                <span v-else class="text-gray-600">Due in {{ r.days_left }} days</span>
              </td>
              <td class="px-3 py-1.5 text-right">
                <button v-if="!r.filed" class="text-xs text-primary hover:underline"
                        @click="marking = { row: r, filedOn: new Date().toISOString().slice(0, 10), reference: '' }">Mark filed</button>
                <button v-else class="text-xs text-gray-500 hover:underline" @click="undoMark(r)">Undo</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- Client request lists -->
    <div v-if="tab === 'requests'" class="max-w-xl rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
      <p class="mb-3 text-sm text-gray-600">
        For practices: how clients are chased on request lists. Each reminder emails a fresh upload link; earlier links stop working.
      </p>
      <label class="mb-2 flex items-center gap-2 text-sm"><input v-model="schedule.enabled" type="checkbox" /> Remind clients automatically</label>
      <label class="block text-xs text-gray-500">Days before the due date (0 = on the day)</label>
      <input v-model="schedule.before_days" class="mb-2 w-40 rounded border border-gray-300 px-2 py-1 text-sm" :disabled="!schedule.enabled" />
      <div class="grid grid-cols-3 gap-3">
        <label class="text-xs text-gray-500">Then every (days)
          <input v-model.number="schedule.every_days" type="number" min="1" max="30" class="mt-1 w-full rounded border border-gray-300 px-2 py-1 text-sm" :disabled="!schedule.enabled" />
        </label>
        <label class="text-xs text-gray-500">At most (reminders)
          <input v-model.number="schedule.max_reminders" type="number" min="0" max="20" class="mt-1 w-full rounded border border-gray-300 px-2 py-1 text-sm" :disabled="!schedule.enabled" />
        </label>
        <label class="text-xs text-gray-500">Tell us after (reminders)
          <input v-model.number="schedule.tell_firm_after" type="number" min="1" max="20" class="mt-1 w-full rounded border border-gray-300 px-2 py-1 text-sm" />
        </label>
      </div>
      <button class="mt-3 rounded bg-gray-800 px-4 py-1.5 text-sm text-white hover:bg-gray-700" :disabled="saving" @click="saveSchedule">
        {{ saving ? "Saving…" : "Save" }}
      </button>
    </div>

    <div v-if="marking" class="fixed inset-0 z-40 flex items-center justify-center bg-black/30" @click.self="marking = null">
      <div class="w-full max-w-md rounded-lg bg-white p-5 shadow-xl">
        <h3 class="mb-1 text-base font-semibold text-gray-900">Mark {{ marking.row.form }} filed</h3>
        <p class="mb-3 text-sm text-gray-500">{{ marking.row.period }}, due {{ marking.row.due_on }}</p>
        <label class="block text-xs text-gray-500">Filed on</label>
        <input v-model="marking.filedOn" type="date" class="mb-2 w-full rounded border border-gray-300 px-2 py-1 text-sm" />
        <label class="block text-xs text-gray-500">ARN or acknowledgement number (optional)</label>
        <input v-model="marking.reference" maxlength="80" class="w-full rounded border border-gray-300 px-2 py-1 text-sm" />
        <div class="mt-4 flex justify-end gap-2">
          <button class="rounded border border-gray-300 px-3 py-1.5 text-sm" @click="marking = null">Cancel</button>
          <button class="rounded bg-gray-800 px-3 py-1.5 text-sm text-white" @click="saveMark">Mark filed</button>
        </div>
      </div>
    </div>
  </div>
</template>
