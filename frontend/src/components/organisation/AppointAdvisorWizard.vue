<script setup lang="ts">
// Appoint an advisor: services first, then the practice (docs/CA_CS_ADVISOR_CONSENT_PLAN.md §6.2).
//
// Three ways to choose the practice, shaped by the professional bodies' rules:
// * the list shows CA practices that opted in and were verified, sorted by name, with no
//   ranking, ratings or fees (ICAI);
// * exact lookup finds any practice, and is the only way to find a CS (ICSI bars listings);
// * invite by email, for a practice not on the platform yet.
// Sending emails every owner a consent letter; nothing is shared until an owner consents and
// the practice accepts.
//
// With ``amend`` (Phase 3, plan §6.7) it adds services for a practice the business already has:
// the practice is fixed, current services stay ticked, and the same consent and acceptance
// apply. Removing a service is not done here; it is a change the owner makes directly.
import { computed, onMounted, ref } from "vue";
import { api } from "@/api/client";
import { brand } from "@/brand";
import type { ErrorEnvelope } from "@/types/core";
import type { Advisor, Appointment, DirectoryEntry, PracticeKind } from "@/types/organisation";
import { SERVICE_LABEL, type Service } from "@/types/practice";

const props = defineProps<{ amend?: Advisor | null }>();
const emit = defineEmits<{ close: []; done: [Appointment] }>();
const amending = computed(() => !!props.amend);
const locked = computed<string[]>(() => props.amend?.services ?? []);

// Mirrors backend app/services/practice/advisor_text.py, the source the consent page uses.
const ACCESS: Record<Service, string> = {
  books: "Read every transaction; record, import, cancel and correct entries; maintain masters and fixed assets. Cannot delete records.",
  gst: "Read your books, and prepare your GST returns and the GSTR-2B reconciliation. Cannot record or change entries.",
  tds: "Read your books, and prepare your TDS returns (Form 26Q) and Form 16A. Cannot record or change entries.",
  itr: "Read your books, and prepare your income-tax computation and return. Cannot record or change entries.",
  secretarial: "Statutory registers, meetings and filings for your entity. No access to change your accounts.",
};
const ORDER: Service[] = ["books", "gst", "tds", "itr", "secretarial"];

const step = ref<1 | 2 | 3 | 4>(1);
const error = ref("");
const busy = ref(false);
const constitution = ref("company");
const services = ref<Service[]>([...(props.amend?.services ?? [])] as Service[]);
const banking = ref(!!props.amend?.include_banking);
const message = ref("");
const advisors = ref<Advisor[]>([]);
const sent = ref<Appointment | null>(null);

// Step 2
const tab = ref<"list" | "lookup" | "invite">("list");
const city = ref("");
const q = ref("");
const list = ref<DirectoryEntry[]>([]);
const listLoaded = ref(false);
const identifier = ref("");
const looked = ref<DirectoryEntry | null | undefined>(undefined);
const chosen = ref<DirectoryEntry | null>(null);
const invite = ref<{ name: string; email: string; kind: PracticeKind }>({ name: "", email: "", kind: "ca" });

function allowed(s: Service): boolean {
  if (s === "secretarial") return ["company", "llp"].includes(constitution.value);
  if (s === "itr") return constitution.value === "company";
  return true;
}
function toggle(s: Service): void {
  if (!allowed(s) || locked.value.includes(s)) return;
  services.value = services.value.includes(s) ? services.value.filter((x) => x !== s) : [...services.value, s];
}
const ordered = computed(() => ORDER.filter((s) => services.value.includes(s)));
// Bank statements come only with bookkeeping, the work that reconciles them (Phase 3).
const booksChosen = computed(() => services.value.includes("books"));
const missing = computed(() =>
  chosen.value ? ordered.value.filter((s) => !chosen.value!.services_offered.includes(s)) : [],
);
const firmName = computed(() =>
  props.amend ? props.amend.firm_name ?? "" : tab.value === "invite" ? invite.value.name : chosen.value?.display_name ?? "",
);
// Adding: at least one new service, or bank statements newly allowed.
const hasAddition = computed(
  () => !props.amend || ordered.value.some((s) => !locked.value.includes(s)) || (banking.value && !props.amend.include_banking && booksChosen.value),
);
const canContinue2 = computed(() =>
  tab.value === "invite"
    ? invite.value.name.trim().length >= 2 && invite.value.email.includes("@")
    : !!chosen.value && missing.value.length === 0 && chosen.value.accepting_clients,
);
const overlap = computed(() =>
  advisors.value
    .filter((a) => a.engagement_id !== props.amend?.engagement_id)
    .filter((a) => a.services.some((s) => services.value.includes(s as Service)))
    .map((a) => `${a.firm_name} already handles ${a.services.filter((s) => services.value.includes(s as Service))
      .map((s) => SERVICE_LABEL[s as Service] ?? s).join(", ")}`),
);

function errorOf(e: unknown, fallback: string): string {
  return (e as ErrorEnvelope).detail ?? fallback;
}

async function loadList(): Promise<void> {
  error.value = "";
  try {
    const params = new URLSearchParams();
    ordered.value.forEach((s) => params.append("services", s));
    if (city.value.trim()) params.set("city", city.value.trim());
    if (q.value.trim()) params.set("q", q.value.trim());
    list.value = (await api.get<DirectoryEntry[]>(`/organisation/advisors/directory?${params}`)).data;
    listLoaded.value = true;
  } catch (e) {
    error.value = errorOf(e, "Could not load the list");
  }
}

async function lookup(): Promise<void> {
  error.value = "";
  chosen.value = null;
  try {
    looked.value = (await api.post<DirectoryEntry | null>("/organisation/advisors/lookup", {
      identifier: identifier.value.trim(),
    })).data;
  } catch (e) {
    error.value = errorOf(e, "Could not search");
  }
}

function goStep2(): void {
  if (props.amend) {
    step.value = 3; // the practice is already chosen
    return;
  }
  step.value = 2;
  if (!listLoaded.value) void loadList();
}

async function send(): Promise<void> {
  busy.value = true;
  error.value = "";
  try {
    sent.value = (await api.post<Appointment>("/organisation/advisors/appointments", {
      services: ordered.value,
      include_banking: booksChosen.value && banking.value,
      practice_company_id: props.amend ? props.amend.firm_company_id : tab.value === "invite" ? null : chosen.value?.company_id,
      amends_engagement_id: props.amend?.engagement_id ?? null,
      invite: !props.amend && tab.value === "invite"
        ? { name: invite.value.name.trim(), email: invite.value.email.trim(), kind: invite.value.kind }
        : null,
      message: message.value.trim() || null,
    })).data;
    emit("done", sent.value);
  } catch (e) {
    error.value = errorOf(e, "Could not send the request");
  } finally {
    busy.value = false;
  }
}

function ids(p: DirectoryEntry): string {
  return [
    p.icai_frn && `FRN ${p.icai_frn}`,
    p.icai_membership_no && `ICAI M.No. ${p.icai_membership_no}`,
    p.icsi_membership_no && `ICSI ${p.icsi_membership_no}`,
    p.icsi_cop_no && `COP ${p.icsi_cop_no}`,
  ].filter(Boolean).join(" · ");
}

onMounted(async () => {
  try {
    const self = (await api.get<{ constitution: string }>("/organisation/getting-started")).data;
    constitution.value = self.constitution || "company";
  } catch {
    /* defaults to company; the server checks again */
  }
  try {
    advisors.value = (await api.get<Advisor[]>("/organisation/advisors")).data;
  } catch {
    advisors.value = [];
  }
});
</script>

<template>
  <div class="fixed inset-0 z-40 flex items-center justify-center bg-black/30 p-4" @click.self="emit('close')">
    <div class="max-h-[92vh] w-full max-w-2xl overflow-y-auto rounded-xl bg-white p-6 shadow-xl" data-testid="appoint-wizard">
      <!-- Sent -->
      <template v-if="sent">
        <h2 class="text-lg font-semibold text-gray-900">Sent for consent</h2>
        <p class="mt-3 text-sm text-gray-700" data-testid="appoint-sent">
          We have emailed a consent letter to your business's owners (reference {{ sent.reference }}).
          Nothing is shared until an owner consents and <b>{{ sent.firm_name }}</b>
          {{ sent.firm_invited ? "joins and accepts" : "accepts" }}. You can follow it under <b>Your requests</b>.
        </p>
        <div class="mt-5 flex justify-end"><button class="btn-primary" @click="emit('close')">Done</button></div>
      </template>

      <template v-else>
        <div class="flex items-baseline justify-between">
          <h2 class="text-lg font-semibold text-gray-900">{{ amending ? `Add services for ${firmName}` : "Appoint an advisor" }}</h2>
          <span v-if="!amending" class="text-xs text-gray-500">Step {{ step }} of 4</span>
        </div>

        <!-- 1. Services -->
        <template v-if="step === 1">
          <p v-if="amending" class="mt-1 text-sm text-gray-500">
            What they do now stays ticked. Tick what you want to add; an owner consents by email and {{ firmName }} accepts
            before anything changes. To take something away, use <b>Change access</b> instead.
          </p>
          <p v-else class="mt-1 text-sm text-gray-500">What do you want your CA or CS to do? You choose; they can only do what you choose.</p>
          <div class="mt-4 space-y-2">
            <label v-for="s in ORDER" :key="s"
                   class="flex items-start gap-3 rounded-lg border p-3 text-sm"
                   :class="[services.includes(s) ? 'border-primary bg-primary/5' : 'border-gray-200',
                            allowed(s) ? 'cursor-pointer' : 'cursor-not-allowed opacity-50']">
              <input type="checkbox" class="mt-1" :checked="services.includes(s)" :disabled="!allowed(s) || locked.includes(s)"
                     :data-testid="`appoint-service-${s}`" @change="toggle(s)" />
              <span><b class="text-gray-900">{{ SERVICE_LABEL[s] }}</b><br /><span class="text-gray-600">{{ ACCESS[s] }}</span>
                <span v-if="!allowed(s)" class="block text-xs text-gray-500">
                  {{ s === "itr" ? "Income tax in this version covers companies (ITR-6) only." : "Applies to companies and LLPs only." }}
                </span>
              </span>
            </label>
          </div>
          <div class="mt-5 flex justify-end gap-3">
            <button class="rounded-md px-4 py-2 text-sm text-gray-700 hover:bg-gray-100" @click="emit('close')">Cancel</button>
            <button class="btn-primary" :disabled="services.length === 0 || !hasAddition" data-testid="appoint-next-1" @click="goStep2">Continue</button>
          </div>
        </template>

        <!-- 2. The practice -->
        <template v-else-if="step === 2">
          <div class="mt-3 flex gap-1 border-b border-gray-200 text-sm">
            <button v-for="t in [{ k: 'list', l: `Find on ${brand.product_name}` }, { k: 'lookup', l: 'I know my advisor' }, { k: 'invite', l: 'Invite by email' }]"
                    :key="t.k" class="-mb-px border-b-2 px-3 py-2"
                    :class="tab === t.k ? 'border-primary font-medium text-primary' : 'border-transparent text-gray-600'"
                    :data-testid="`appoint-tab-${t.k}`"
                    @click="tab = t.k as 'list' | 'lookup' | 'invite'; chosen = null">{{ t.l }}</button>
          </div>

          <!-- the CA list -->
          <div v-if="tab === 'list'" class="mt-4">
            <p class="text-xs text-gray-500">
              CA practices that chose to be listed and whose ICAI numbers we have checked, offering everything you
              picked. Sorted by name; we do not rank or rate practices.
            </p>
            <p v-if="services.includes('secretarial')" class="mt-2 rounded-md bg-blue-50 p-2 text-xs text-blue-900">
              Company Secretaries are not listed (ICSI guidelines). For secretarial work, find your CS by their ICSI number
              under <b>I know my advisor</b>, or invite them by email.
            </p>
            <div class="mt-3 flex gap-2">
              <input v-model="city" placeholder="City" class="form-input max-w-[10rem]" @keyup.enter="loadList" />
              <input v-model="q" placeholder="Practice name" class="form-input" @keyup.enter="loadList" />
              <button class="rounded-md border border-gray-300 px-3 text-sm hover:bg-gray-50" @click="loadList">Search</button>
            </div>
            <p v-if="listLoaded && list.length === 0" class="mt-3 text-sm text-gray-500">No listed practice matches.</p>
            <div class="mt-3 space-y-2">
              <label v-for="p in list" :key="p.company_id"
                     class="flex cursor-pointer items-start gap-3 rounded-lg border p-3 text-sm"
                     :class="chosen?.company_id === p.company_id ? 'border-primary bg-primary/5' : 'border-gray-200'"
                     :data-testid="`directory-${p.display_name}`">
                <input type="radio" name="practice" class="mt-1" :checked="chosen?.company_id === p.company_id" @change="chosen = p" />
                <span>
                  <b class="text-gray-900">{{ p.display_name }}</b> · {{ p.kind_label }}
                  <span v-if="p.verified" class="ml-1 rounded bg-green-100 px-1.5 py-0.5 text-xs text-green-800">ICAI numbers checked</span><br />
                  <span class="text-xs text-gray-600">{{ [p.city, p.state].filter(Boolean).join(", ") }} · {{ ids(p) }}</span><br />
                  <span class="text-xs text-gray-600">Offers: {{ p.services_offered.map((s) => SERVICE_LABEL[s as Service] ?? s).join(", ") }}</span>
                </span>
              </label>
            </div>
            <p class="mt-4 text-xs text-gray-500">
              Looking for a CA? ICAI's own listing,
              <a href="https://caconnect.icai.org" target="_blank" rel="noopener noreferrer" class="text-primary underline">CA Connect</a>,
              lists verified firms by city and service.
            </p>
          </div>

          <!-- exact lookup -->
          <div v-else-if="tab === 'lookup'" class="mt-4">
            <p class="text-xs text-gray-500">
              Enter one of: ICAI FRN or membership number, ICSI membership or COP number, or the email your advisor signs in
              with. We show an exact match only.
            </p>
            <div class="mt-3 flex gap-2">
              <input v-model="identifier" class="form-input" placeholder="e.g. 012345W, A12345 or partner@firm.in"
                     data-testid="appoint-lookup" @keyup.enter="lookup" />
              <button class="rounded-md border border-gray-300 px-3 text-sm hover:bg-gray-50" :disabled="identifier.trim().length < 3"
                      data-testid="appoint-lookup-go" @click="lookup">Find</button>
            </div>
            <p v-if="looked === null" class="mt-3 text-sm text-gray-600" data-testid="appoint-lookup-none">
              No practice on {{ brand.product_name }} matches. <button class="text-primary underline" @click="tab = 'invite'">Invite them by email</button> instead.
            </p>
            <label v-else-if="looked" class="mt-3 flex cursor-pointer items-start gap-3 rounded-lg border p-3 text-sm"
                   :class="chosen?.company_id === looked.company_id ? 'border-primary bg-primary/5' : 'border-gray-200'"
                   data-testid="appoint-lookup-result">
              <input type="radio" name="practice" class="mt-1" :checked="chosen?.company_id === looked.company_id" @change="chosen = looked" />
              <span>
                <b class="text-gray-900">{{ looked.display_name }}</b> · {{ looked.kind_label }}<br />
                <span class="text-xs text-gray-600">{{ [looked.city, looked.state].filter(Boolean).join(", ") }} · {{ ids(looked) }}</span><br />
                <span class="text-xs text-gray-600">Offers: {{ looked.services_offered.map((s) => SERVICE_LABEL[s as Service] ?? s).join(", ") }}</span>
              </span>
            </label>
          </div>

          <!-- invite -->
          <div v-else class="mt-4 space-y-3 text-sm">
            <p class="text-xs text-gray-500">
              Your advisor is not on {{ brand.product_name }} yet. After an owner of your business consents, we email them an
              invitation to join and accept. Access starts only if they do.
            </p>
            <label class="block"><span class="font-medium text-gray-700">Practice name *</span>
              <input v-model="invite.name" class="form-input mt-1" data-testid="appoint-invite-name" /></label>
            <label class="block"><span class="font-medium text-gray-700">Their email *</span>
              <input v-model="invite.email" type="email" class="form-input mt-1" data-testid="appoint-invite-email" /></label>
            <label class="block"><span class="font-medium text-gray-700">They are</span>
              <select v-model="invite.kind" class="form-input mt-1">
                <option value="ca">Chartered Accountants</option>
                <option value="cs">Company Secretaries</option>
                <option value="ca_cs">Chartered Accountants and Company Secretaries</option>
              </select></label>
          </div>

          <p v-if="chosen && missing.length" class="mt-3 rounded-md bg-amber-50 p-2 text-sm text-amber-900">
            {{ chosen.display_name }} does not offer: {{ missing.map((s) => SERVICE_LABEL[s]).join(", ") }}. Choose another
            practice, or go back and change the services.
          </p>
          <p v-if="chosen && !chosen.accepting_clients" class="mt-3 rounded-md bg-amber-50 p-2 text-sm text-amber-900">
            {{ chosen.display_name }} is not taking new clients right now.
          </p>
          <div class="mt-5 flex justify-between gap-3">
            <button class="text-sm text-gray-600 hover:underline" @click="step = 1">← Back</button>
            <button class="btn-primary" :disabled="!canContinue2" data-testid="appoint-next-2" @click="step = 3">Continue</button>
          </div>
        </template>

        <!-- 3. Access details -->
        <template v-else-if="step === 3">
          <p class="mt-1 text-sm text-gray-500">This is what {{ firmName }} will be able to do once an owner consents and they accept.</p>
          <ul class="mt-3 space-y-2 text-sm">
            <li v-for="s in ordered" :key="s"><b>{{ SERVICE_LABEL[s] }}</b>: <span class="text-gray-700">{{ ACCESS[s] }}</span></li>
          </ul>
          <label v-if="booksChosen" class="mt-3 flex items-start gap-2 text-sm">
            <input v-model="banking" type="checkbox" class="mt-0.5" :disabled="!!amend?.include_banking" data-testid="appoint-banking" />
            <span>Also allow bank statements and payment details (needed for bank reconciliation). Off unless you tick it.</span>
          </label>
          <p v-for="o in overlap" :key="o" class="mt-3 rounded-md bg-blue-50 p-2 text-sm text-blue-900">{{ o }}. Both will have access.</p>
          <label class="mt-4 block text-sm"><span class="font-medium text-gray-700">Message to {{ firmName }} (optional)</span>
            <textarea v-model="message" rows="2" class="form-input mt-1" data-testid="appoint-message" /></label>
          <div class="mt-5 flex justify-between gap-3">
            <button class="text-sm text-gray-600 hover:underline" @click="step = amending ? 1 : 2">← Back</button>
            <button class="btn-primary" :disabled="!hasAddition" data-testid="appoint-next-3" @click="step = 4">Continue</button>
          </div>
        </template>

        <!-- 4. Review -->
        <template v-else>
          <div class="mt-3 space-y-2 rounded-lg border border-gray-200 p-4 text-sm">
            <div><span class="text-gray-500">Practice:</span> <b>{{ firmName }}</b>
              <span v-if="tab === 'invite'" class="text-gray-500"> (invited: {{ invite.email }})</span></div>
            <div><span class="text-gray-500">Services:</span> {{ ordered.map((s) => SERVICE_LABEL[s]).join(", ") }}</div>
            <div v-if="booksChosen"><span class="text-gray-500">Bank statements:</span> {{ banking ? "included" : "excluded" }}</div>
          </div>
          <p class="mt-3 text-sm text-gray-700">
            Next, every owner of your business gets a consent letter by email. Nothing is shared until an owner consents
            and the practice accepts. Owners can still remove services when they consent.
          </p>
          <p v-if="error" class="mt-3 rounded-md bg-red-50 p-3 text-sm text-red-700">{{ error }}</p>
          <div class="mt-5 flex justify-between gap-3">
            <button class="text-sm text-gray-600 hover:underline" @click="step = 3">← Back</button>
            <button class="btn-primary" :disabled="busy" data-testid="appoint-send" @click="send">
              {{ busy ? "Sending…" : "Send for consent" }}
            </button>
          </div>
        </template>
        <p v-if="error && step !== 4" class="mt-3 rounded-md bg-red-50 p-3 text-sm text-red-700">{{ error }}</p>
      </template>
    </div>
  </div>
</template>
