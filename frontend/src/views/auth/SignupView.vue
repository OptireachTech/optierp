<script setup lang="ts">
// Self sign-up: a business, or a CA / CS practice, creates its organisation and its first
// administrator. Businesses land on Getting started; practices land on Practice.
// Opened from a practice's consent link (?invite=1), it creates the business the request is
// for, even when sign-up is otherwise closed, and goes back to the consent page.
import { computed, onMounted, reactive, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api } from "@/api/client";
import { brand } from "@/brand";
import { useAuthStore } from "@/stores/auth";
import {
  readConsentInvite,
  readPracticeInvite,
  type ConsentInvite,
  type PracticeInviteLink,
} from "@/views/consent/consentLink";
import type { ErrorEnvelope, TokenResponse } from "@/types/core";
import type { OrgType, SignupPayload } from "@/types/organisation";
import { mobileProblem } from "@/utils/mobile";
import {
  CONSTITUTION_LABEL,
  SERVICE_LABEL,
  SOURCE_SYSTEMS,
  panFromGstin,
  taxIdProblem,
  type Constitution,
  type Service,
} from "@/types/practice";

const router = useRouter();
const route = useRoute();
const auth = useAuthStore();
const invite = ref<ConsentInvite | null>(null);
const practiceInvite = ref<PracticeInviteLink | null>(null);
const step = ref<1 | 2>(1);
const loading = ref(false);
const error = ref("");
const codeRequired = ref(false);
const closed = ref(false);

const TYPES: { v: OrgType; t: string; d: string; icon: string }[] = [
  { v: "business", t: "A business", d: "Run my company's books, GST, TDS and compliance here.", icon: "🏢" },
  { v: "ca", t: "A CA practice", d: "Keep books and file returns for my clients.", icon: "📒" },
  { v: "cs", t: "A CS practice", d: "Handle meetings, registers and MCA filings for my clients.", icon: "⚖" },
  { v: "ca_cs", t: "A CA and CS practice", d: "Both, for the same or different clients.", icon: "🧾" },
];

const form = reactive<SignupPayload>({
  org_type: "business",
  org_name: "",
  first_name: "",
  last_name: null,
  email: "",
  password: "",
  mobile: "",
  constitution: "company",
  gstin: null,
  pan: null,
  services: ["books", "gst"],
  source_system: "tally",
  signup_code: null,
});
const confirm = ref("");
const isBusiness = computed(() => form.org_type === "business");

// How the business is starting decides its checklist: an import and a tie-out against
// the old system, or customers, products and opening balances for one starting fresh.
const starting = ref<"moving" | "fresh">("moving");
const MOVING_FROM = SOURCE_SYSTEMS.filter((s) => s.value !== "none");
const taxProblem = computed(() => (isBusiness.value ? taxIdProblem(form.gstin, form.pan) : ""));
const mobileError = computed(() => mobileProblem(form.mobile));
function onGstin(value: string): void {
  form.gstin = value.toUpperCase();
  const pan = panFromGstin(form.gstin);
  if (pan && !form.pan) form.pan = pan;
}

function allowed(s: Service): boolean {
  if (s === "secretarial") return ["company", "llp"].includes(form.constitution);
  if (s === "itr") return form.constitution === "company";
  return true;
}
function toggle(s: Service): void {
  if (!allowed(s)) return;
  form.services = form.services.includes(s) ? form.services.filter((x) => x !== s) : [...form.services, s];
}
function onConstitution(c: Constitution): void {
  form.constitution = c;
  form.services = form.services.filter((s) => allowed(s));
}

const canSubmit = computed(
  () =>
    form.org_name.trim().length >= 2 &&
    form.first_name.trim() &&
    form.email.includes("@") &&
    !!form.mobile?.trim() &&
    !mobileError.value &&
    form.password.length >= 8 &&
    form.password === confirm.value &&
    (!isBusiness.value || form.services.length > 0) &&
    !taxProblem.value &&
    (!codeRequired.value || !!form.signup_code),
);

async function submit(): Promise<void> {
  loading.value = true;
  error.value = "";
  try {
    const resp = await api.post<TokenResponse>("/auth/signup", {
      ...form,
      services: isBusiness.value ? form.services : [],
      source_system: isBusiness.value ? (starting.value === "fresh" ? "none" : form.source_system) : null,
    });
    auth.applyToken(resp.data);
    auth.initialized = true;
    void router.push(invite.value ? "/consent" : isBusiness.value ? "/getting-started" : "/practice");
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not create the account";
  } finally {
    loading.value = false;
  }
}

onMounted(async () => {
  practiceInvite.value = route.query.practice_invite ? readPracticeInvite() : null;
  if (practiceInvite.value) {
    // A business invited this practice: the link is the invitation, and the request is taken
    // into the new practice's Requests as soon as it exists.
    const kind = practiceInvite.value.invitedKind;
    form.org_type = (["ca", "cs", "ca_cs"].includes(kind) ? kind : "ca") as OrgType;
    form.practice_invite_token = practiceInvite.value.token;
    step.value = 2;
    return;
  }
  invite.value = route.query.invite ? readConsentInvite() : null;
  if (invite.value) {
    // The link is the invitation: a business, no sign-up code, straight to the details.
    form.org_type = "business";
    form.consent_token = invite.value.token;
    step.value = 2;
    return;
  }
  try {
    const opts = (await api.get<{ open: boolean; code_required: boolean }>("/auth/signup-options")).data;
    closed.value = !opts.open;
    codeRequired.value = opts.code_required;
  } catch {
    /* the form still works; the server enforces the rules */
  }
});
</script>

<template>
  <div class="flex min-h-screen items-start justify-center bg-gray-50 px-4 py-12">
    <div class="w-full max-w-2xl">
      <div class="mb-8 text-center">
        <img :src="brand.logo_url" :alt="brand.product_name" class="mx-auto h-12 w-12" />
        <h1 class="mt-4 text-xl font-semibold text-gray-900">Create your {{ brand.product_name }} account</h1>
        <p class="text-sm text-gray-500">Takes about a minute. You can import your existing data straight after.</p>
      </div>

      <div v-if="closed" class="rounded-lg border border-gray-200 bg-white p-6 text-center text-sm text-gray-700">
        Sign-up is closed right now. Write to
        <a :href="`mailto:${brand.support_email}`" class="text-primary">{{ brand.support_email }}</a> for an account.
      </div>

      <div v-else class="rounded-lg border border-gray-200 bg-white p-6 shadow-sm">
        <template v-if="step === 1">
          <h2 class="text-sm font-semibold text-gray-900">Who is this account for?</h2>
          <div class="mt-3 grid gap-3 sm:grid-cols-2">
            <button v-for="t in TYPES" :key="t.v" type="button"
                    class="rounded-lg border p-4 text-left"
                    :class="form.org_type === t.v ? 'border-primary bg-primary/5' : 'border-gray-200 hover:border-gray-300'"
                    :data-testid="`type-${t.v}`"
                    @click="form.org_type = t.v">
              <div class="text-lg">{{ t.icon }}</div>
              <div class="mt-1 text-sm font-semibold text-gray-900">{{ t.t }}</div>
              <div class="mt-1 text-xs text-gray-500">{{ t.d }}</div>
            </button>
          </div>
          <div class="mt-6 flex justify-end">
            <button class="btn-primary" data-testid="next" @click="step = 2">Continue</button>
          </div>
        </template>

        <form v-else class="space-y-4" @submit.prevent="submit">
          <div v-if="invite" class="rounded-md border border-blue-200 bg-blue-50 p-3 text-sm text-blue-900"
               data-testid="signup-invite">
            You are creating your business on {{ brand.product_name }} so you can respond to
            <b>{{ invite.firmName }}</b>'s request. Use the email address the request was sent to
            ({{ invite.recipient }}). Nothing is shared until you give consent on the next page.
          </div>
          <div v-else-if="practiceInvite" class="rounded-md border border-blue-200 bg-blue-50 p-3 text-sm text-blue-900"
               data-testid="signup-practice-invite">
            You are creating your practice's account to answer <b>{{ practiceInvite.businessName }}</b>'s invitation. Use
            the address it was sent to ({{ practiceInvite.invitedEmail }}). Their request will be waiting in Practice.
            <label class="mt-2 flex items-center gap-2">Your practice is
              <select v-model="form.org_type" class="form-input max-w-xs" data-testid="signup-practice-kind">
                <option value="ca">Chartered Accountants</option>
                <option value="cs">Company Secretaries</option>
                <option value="ca_cs">Chartered Accountants and Company Secretaries</option>
              </select>
            </label>
          </div>
          <button v-else type="button" class="text-xs text-primary hover:underline" @click="step = 1">← Change account type</button>
          <div>
            <label class="form-label" for="org">{{ isBusiness ? "Business name" : "Practice name" }} *</label>
            <input id="org" v-model="form.org_name" class="form-input" data-testid="org-name" />
          </div>

          <template v-if="isBusiness">
            <div class="grid gap-4 sm:grid-cols-3">
              <div>
                <label class="form-label">Constitution</label>
                <select class="form-input" :value="form.constitution"
                        @change="onConstitution(($event.target as HTMLSelectElement).value as Constitution)">
                  <option v-for="(label, key) in CONSTITUTION_LABEL" :key="key" :value="key">{{ label }}</option>
                </select>
              </div>
              <div>
                <label class="form-label">GSTIN</label>
                <input :value="form.gstin" maxlength="15" class="form-input uppercase" data-testid="gstin"
                       @input="onGstin(($event.target as HTMLInputElement).value)" />
              </div>
              <div>
                <label class="form-label">PAN</label>
                <input v-model="form.pan" maxlength="10" class="form-input uppercase" />
              </div>
            </div>
            <p v-if="taxProblem" class="text-xs text-red-600" data-testid="tax-id-problem">{{ taxProblem }}</p>
            <div>
              <div class="form-label">How are you starting?</div>
              <div class="grid gap-2 sm:grid-cols-2">
                <button type="button" class="rounded-md border px-3 py-2 text-left text-sm"
                        :class="starting === 'moving' ? 'border-primary bg-primary/5' : 'border-gray-200'"
                        data-testid="start-moving" @click="starting = 'moving'">
                  <span class="font-medium">Moving from other software</span>
                  <span class="block text-xs text-gray-500">Bring your ledgers, parties, stock and balances across.</span>
                </button>
                <button type="button" class="rounded-md border px-3 py-2 text-left text-sm"
                        :class="starting === 'fresh' ? 'border-primary bg-primary/5' : 'border-gray-200'"
                        data-testid="start-fresh" @click="starting = 'fresh'">
                  <span class="font-medium">Starting fresh</span>
                  <span class="block text-xs text-gray-500">New business, or no accounting software until now.</span>
                </button>
              </div>
              <div v-if="starting === 'moving'" class="mt-2">
                <label class="form-label" for="src">Moving from</label>
                <select id="src" v-model="form.source_system" class="form-input" data-testid="source-system">
                  <option v-for="s in MOVING_FROM" :key="s.value" :value="s.value">{{ s.label }}</option>
                </select>
              </div>
            </div>
            <div>
              <div class="form-label">What will you use it for?</div>
              <div class="grid gap-2 sm:grid-cols-3">
                <button v-for="(label, key) in SERVICE_LABEL" :key="key" type="button"
                        class="rounded-md border px-3 py-2 text-left text-sm"
                        :class="[form.services.includes(key) ? 'border-primary bg-primary/5' : 'border-gray-200',
                                 allowed(key) ? '' : 'cursor-not-allowed opacity-50']"
                        @click="toggle(key)">
                  {{ form.services.includes(key) ? "✓ " : "" }}{{ key === "books" ? "Accounting" : label }}
                </button>
              </div>
            </div>
          </template>

          <div class="grid gap-4 sm:grid-cols-2">
            <div>
              <label class="form-label" for="fn">Your first name *</label>
              <input id="fn" v-model="form.first_name" class="form-input" data-testid="first-name" />
            </div>
            <div>
              <label class="form-label" for="ln">Last name</label>
              <input id="ln" v-model="form.last_name" class="form-input" />
            </div>
          </div>
          <div class="grid gap-4 sm:grid-cols-2">
            <div>
              <label class="form-label" for="em">Work email *</label>
              <input id="em" v-model="form.email" type="email" autocomplete="email" class="form-input" data-testid="email" />
            </div>
            <div>
              <label class="form-label" for="mob">Mobile number *</label>
              <input id="mob" v-model="form.mobile" type="tel" inputmode="tel" autocomplete="tel" placeholder="98123 45678"
                     class="form-input" data-testid="mobile" />
              <p v-if="mobileError" class="mt-1 text-xs text-red-600" data-testid="mobile-problem">{{ mobileError }}</p>
              <p v-else class="mt-1 text-xs text-gray-500">
                Confirm it later under My reminders to sign in with a one-time code.
              </p>
            </div>
          </div>
          <div class="grid gap-4 sm:grid-cols-2">
            <div>
              <label class="form-label" for="pw">Password * <span class="font-normal text-gray-400">(8+ characters)</span></label>
              <input id="pw" v-model="form.password" type="password" autocomplete="new-password" class="form-input" data-testid="password" />
            </div>
            <div>
              <label class="form-label" for="pw2">Confirm password *</label>
              <input id="pw2" v-model="confirm" type="password" autocomplete="new-password" class="form-input" data-testid="confirm" />
            </div>
          </div>
          <div v-if="codeRequired">
            <label class="form-label" for="code">Sign-up code *</label>
            <input id="code" v-model="form.signup_code" class="form-input" />
            <p class="mt-1 text-xs text-gray-500">We send this to the firms taking part in testing.</p>
          </div>

          <p v-if="error" class="rounded-md bg-red-50 p-3 text-sm text-red-700">{{ error }}</p>
          <p v-if="form.password && confirm && form.password !== confirm" class="text-xs text-red-600">Passwords do not match.</p>
          <button type="submit" class="btn-primary w-full" :disabled="!canSubmit || loading" data-testid="create-account">
            {{ loading ? "Creating your account…" : "Create account" }}
          </button>
        </form>
      </div>
      <p class="mt-4 text-center text-sm text-gray-500">
        Already have an account? <RouterLink to="/login" class="font-medium text-primary">Sign in</RouterLink>
      </p>
    </div>
  </div>
</template>
