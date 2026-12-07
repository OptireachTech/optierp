<script setup lang="ts">
// The consent page behind a practice's emailed link (docs/CA_CS_ADVISOR_CONSENT_PLAN.md §6.3, §8.2).
//
// Before sign-in it shows only who is asking. After sign-in, as the person the email was
// sent to, it shows exactly what the firm would be able to do, the terms, and two
// declarations. The owner may remove services (never add them), then authorise or decline.
// The link alone grants nothing: the server checks the signed-in account on every step.
//
// Phase 4: the same page opens from Advisors without the link (/consent/request/:id). There,
// "I authorise" emails a 6-digit code first, so consent still proves the owner's mailbox.
// And anyone holding a practice's letter can report it ("I was not expecting this"), signed
// in or not: the link from the email's "report it" opens straight on that form.
import { computed, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api } from "@/api/client";
import { brand } from "@/brand";
import { useAuthStore } from "@/stores/auth";
import type { ErrorEnvelope } from "@/types/core";
import type { CodeSent, ConsentDetails, ConsentPreview, ConsentResult, ConsentState } from "@/types/organisation";
import {
  clearConsentInvite,
  readConsentInvite,
  saveConsentInvite,
  takeTokenFromHash,
} from "@/views/consent/consentLink";

const router = useRouter();
const route = useRoute();
const auth = useAuthStore();

const token = ref<string | null>(null);
const loading = ref(true);
const error = ref("");
const wrongAccount = ref(false);
const preview = ref<ConsentPreview | null>(null);
const details = ref<ConsentDetails | null>(null);
const result = ref<ConsentResult | null>(null);

const companyId = ref<string>("");
const chosen = ref<string[]>([]);
const banking = ref(false);
const declaredAuthority = ref(false);
const agreedTerms = ref(false);
const declining = ref(false);
const reason = ref("");
const busy = ref(false);

// In the app, without the link (plan D2).
const inApp = computed(() => route.name === "consent-in-app");
const requestId = computed(() => String(route.params.id ?? ""));
const codeSent = ref<CodeSent | null>(null);
const code = ref("");

// "I was not expecting this request" (Phase 4).
const reporting = ref(false);
const reportReason = ref("");
const reported = ref(false);

const CLOSED: Record<Exclude<ConsentState, "open">, { title: string; body: string }> = {
  authorised: { title: "Already authorised", body: "This request has already been authorised. You can see the practice, and end its access, under Advisors." },
  awaiting_firm: { title: "Consent already given", body: "An owner has already given consent. The request is now with the practice to accept; you can follow it under Advisors." },
  declined: { title: "Declined by the practice", body: "The practice declined this request. No access was given. You can choose another practice under Advisors." },
  refused: { title: "Already declined", body: "This request has already been declined. No access was given." },
  withdrawn: { title: "Request withdrawn", body: "The practice withdrew this request. No access was given." },
  expired: { title: "Request expired", body: "This request was not answered within 14 days, so it has expired. Ask the practice to send a new one if you still want to give access." },
  link_expired: { title: "This link has expired", body: "Sign in and open Advisors, where you can ask for a fresh link to be emailed to you, or ask the practice to resend the request." },
  replaced: { title: "A newer link was sent", body: "A newer email was sent for this request, and this link no longer works. Use the most recent email, or sign in and open Advisors to get a fresh link." },
};

const business = computed(() => details.value?.businesses.find((b) => b.company_id === companyId.value) ?? null);
// Bank statements come only with bookkeeping, the work that reconciles them (Phase 3).
const booksChosen = computed(() => chosen.value.includes("books"));
const canAuthorise = computed(
  () => !!companyId.value && chosen.value.length > 0 && declaredAuthority.value && agreedTerms.value && !busy.value,
);

function errorOf(e: unknown, fallback: string): string {
  return (e as ErrorEnvelope).detail ?? fallback;
}

async function loadDetails(): Promise<void> {
  if (!token.value && !inApp.value) return;
  try {
    const d = inApp.value
      ? (await api.get<ConsentDetails>(`/consent/app/${requestId.value}`)).data
      : (await api.post<ConsentDetails>("/consent/details", { token: token.value })).data;
    details.value = d;
    chosen.value = d.services.map((s) => s.key);
    banking.value = d.include_banking;
    companyId.value = d.businesses.length === 1 ? d.businesses[0].company_id : "";
  } catch (e) {
    const env = e as ErrorEnvelope;
    wrongAccount.value = env.code === "ERR_CONSENT_WRONG_ACCOUNT";
    error.value = errorOf(e, "Could not open the request");
  }
}

async function signInAgain(): Promise<void> {
  await auth.logout();
  void router.push({ name: "login", query: { redirect: "/consent" } });
}

function toggle(key: string): void {
  chosen.value = chosen.value.includes(key) ? chosen.value.filter((s) => s !== key) : [...chosen.value, key];
}

function answer(decision: "authorise" | "decline") {
  return {
    decision,
        company_id: companyId.value || null,
        services: chosen.value,
        include_banking: banking.value && booksChosen.value,
        declared_authority: declaredAuthority.value,
        agreed_terms: agreedTerms.value,
    reason: decision === "decline" ? reason.value.trim() || null : null,
  };
}

async function decide(decision: "authorise" | "decline"): Promise<void> {
  if (!token.value && !inApp.value) return;
  // In the app, authorising needs the emailed code: send it first, then ask for it.
  if (inApp.value && decision === "authorise" && !codeSent.value) {
    await sendCode();
    return;
  }
  busy.value = true;
  error.value = "";
  try {
    result.value = inApp.value
      ? (await api.post<ConsentResult>(`/consent/app/${requestId.value}/decide`, {
          ...answer(decision), code: decision === "authorise" ? code.value.trim() : null,
        })).data
      : (await api.post<ConsentResult>("/consent/decide", { token: token.value, ...answer(decision) })).data;
    clearConsentInvite();
  } catch (e) {
    error.value = errorOf(e, "Could not record your answer");
  } finally {
    busy.value = false;
  }
}

async function sendCode(): Promise<void> {
  busy.value = true;
  error.value = "";
  try {
    codeSent.value = (await api.post<CodeSent>(`/consent/app/${requestId.value}/code`)).data;
    code.value = "";
  } catch (e) {
    error.value = errorOf(e, "Could not email the code");
  } finally {
    busy.value = false;
  }
}

async function report(): Promise<void> {
  if (!token.value) return;
  busy.value = true;
  error.value = "";
  try {
    await api.post("/consent/report", { token: token.value, reason: reportReason.value.trim() || null });
    reported.value = true;
    clearConsentInvite();
  } catch (e) {
    error.value = errorOf(e, "Could not send the report");
  } finally {
    busy.value = false;
  }
}

async function init(): Promise<void> {
  loading.value = true;
  error.value = "";
  wrongAccount.value = false;
  preview.value = null;
  details.value = null;
  result.value = null;
  declaredAuthority.value = false;
  agreedTerms.value = false;
  declining.value = false;
  reason.value = "";
  codeSent.value = null;
  code.value = "";
  reported.value = false;
  reportReason.value = "";
  if (inApp.value) {
    token.value = null;
    await loadDetails();
    // Read through a cast: TS narrowed details to null at the reset above and cannot see loadDetails set it.
    const d = details.value as ConsentDetails | null;
    if (d) {
      preview.value = { state: "open", firm_name: d.firm_name, firm_kind: d.firm_kind,
                        recipient: d.recipient, flow: d.flow, business_name: null };
    } else {
      preview.value = { state: "open", firm_name: "", firm_kind: "", recipient: "", flow: "practice_request",
                        business_name: null };
    }
    loading.value = false;
    return;
  }
  reporting.value = /(?:^#|&)r=1(?:&|$)/.test(window.location.hash);
  const fromHash = takeTokenFromHash();
  const saved = readConsentInvite();
  token.value = fromHash ?? saved?.token ?? null;
  if (!token.value) {
    loading.value = false;
    return;
  }
  try {
    preview.value = (await api.post<ConsentPreview>("/consent/resolve", { token: token.value })).data;
    saveConsentInvite({ token: token.value, firmName: preview.value.firm_name, recipient: preview.value.recipient });
    if (preview.value.state !== "open") clearConsentInvite();
    else if (auth.isAuthenticated) await loadDetails();
  } catch (e) {
    clearConsentInvite();
    error.value = errorOf(e, "This link is not valid.");
  } finally {
    loading.value = false;
  }
}

onMounted(init);
watch(() => route.params.id, () => { if (inApp.value) void init(); });
// A second link opened in the same tab changes only the fragment, which does not remount
// the page: start again whenever a new token arrives.
watch(
  () => route.hash,
  (hash) => {
    if (/(?:^#|&)t=/.test(hash)) void init();
  },
);
</script>

<template>
  <div class="min-h-screen bg-gray-50 px-4 py-10">
    <div class="mx-auto w-full max-w-3xl">
      <div class="mb-6 flex items-center gap-3">
        <img :src="brand.logo_url" :alt="brand.product_name" class="h-9 w-9" />
        <div class="text-sm font-semibold text-gray-700">{{ brand.product_name }}</div>
      </div>

      <p v-if="loading" class="text-sm text-gray-500">Opening the request…</p>

      <!-- No link at all -->
      <div v-else-if="!token && !inApp" class="rounded-xl border border-gray-200 bg-white p-6 text-sm text-gray-700">
        This page opens from the link in an email from {{ brand.product_name }} asking for your consent. If you are
        looking for a request, sign in and open <b>Advisors</b>.
      </div>

      <!-- Done -->
      <div v-else-if="result" class="rounded-xl border border-gray-200 bg-white p-6" data-testid="consent-result">
        <template v-if="result.state === 'awaiting_firm'">
          <h1 class="text-xl font-semibold text-gray-900">Consent given</h1>
          <p class="mt-2 text-sm text-gray-700">
            We have asked <b>{{ result.firm_name }}</b> to accept. Access to <b>{{ result.client_name }}</b>'s records
            starts only when they do. Consent reference <span class="font-mono">{{ result.reference }}</span>.
          </p>
          <p class="mt-2 text-sm text-gray-700">You can follow the request, or withdraw it before they accept, under Advisors.</p>
        </template>
        <template v-else-if="result.state === 'authorised'">
          <h1 class="text-xl font-semibold text-gray-900">Access given</h1>
          <p class="mt-2 text-sm text-gray-700">
            <b>{{ result.firm_name }}</b> can now work on the records of <b>{{ result.client_name }}</b>, with the access
            you approved. We have emailed you a confirmation (consent reference
            <span class="font-mono">{{ result.reference }}</span>).
          </p>
          <p class="mt-2 text-sm text-gray-700">
            Under Advisors you can download the certificate of consent, see who from the firm has access, and end it at
            any time.
          </p>
        </template>
        <template v-else>
          <h1 class="text-xl font-semibold text-gray-900">Request declined</h1>
          <p class="mt-2 text-sm text-gray-700">No access was given. {{ result.firm_name }} has been told.</p>
        </template>
        <RouterLink to="/advisors" class="btn-primary mt-5 inline-block">Go to Advisors</RouterLink>
      </div>

      <!-- Link invalid, or the request is closed -->
      <div v-else-if="!preview" class="rounded-xl border border-gray-200 bg-white p-6 text-sm text-gray-700"
           data-testid="consent-invalid">
        <h1 class="text-lg font-semibold text-gray-900">This link is not valid</h1>
        <p class="mt-2">{{ error || "Check that you opened the whole link from the email." }}</p>
      </div>
      <!-- "I was not expecting this request" -->
      <div v-else-if="reporting && preview.flow === 'practice_request'"
           class="rounded-xl border border-gray-200 bg-white p-6 text-sm text-gray-700" data-testid="consent-report">
        <template v-if="reported">
          <h1 class="text-lg font-semibold text-gray-900">Thank you. We have recorded your report.</h1>
          <p class="mt-2">
            No access was given. If the request was still open it has been declined; {{ preview.firm_name }} is told only
            that it was declined, not that you reported it. Our team reviews every report.
          </p>
        </template>
        <template v-else>
          <h1 class="text-lg font-semibold text-gray-900">Report a request you were not expecting</h1>
          <p class="mt-2">
            <b>{{ preview.firm_name }}</b> sent a request for access to <b>{{ preview.recipient }}</b>. If you do not know
            them, or did not expect this, tell us. The request will be declined and nothing will be shared.
          </p>
          <label class="mt-4 block"><span class="font-medium text-gray-700">What happened? (optional)</span>
            <textarea v-model="reportReason" rows="3" maxlength="1000" class="form-input mt-1" data-testid="consent-report-reason" /></label>
          <p v-if="error" class="mt-3 rounded-md bg-red-50 p-3 text-red-700">{{ error }}</p>
          <div class="mt-4 flex flex-wrap gap-3">
            <button class="rounded-md bg-red-600 px-4 py-2 text-sm font-medium text-white disabled:opacity-50" :disabled="busy"
                    data-testid="consent-report-send" @click="report">Report and decline</button>
            <button class="text-sm text-gray-600 hover:underline" @click="reporting = false">Back</button>
          </div>
        </template>
      </div>
      <div v-else-if="preview.state !== 'open'" class="rounded-xl border border-gray-200 bg-white p-6 text-sm text-gray-700"
           data-testid="consent-closed">
        <h1 class="text-lg font-semibold text-gray-900">{{ CLOSED[preview.state].title }}</h1>
        <p class="mt-2">{{ CLOSED[preview.state].body }}</p>
        <RouterLink :to="auth.isAuthenticated ? '/advisors' : { name: 'login', query: { redirect: '/advisors' } }"
                    class="mt-4 inline-block text-sm font-medium text-primary">Open Advisors →</RouterLink>
      </div>

      <!-- Open, not signed in: who is asking, and how to respond -->
      <div v-else-if="!auth.isAuthenticated" class="rounded-xl border border-gray-200 bg-white p-6" data-testid="consent-signin">
        <h1 class="text-xl font-semibold text-gray-900">
          {{ preview.flow === "practice_request" ? "Request for access to your business records" : "Your consent is needed" }}
        </h1>
        <p v-if="preview.flow === 'practice_request'" class="mt-2 text-sm text-gray-700">
          <b>{{ preview.firm_name }}</b>, {{ preview.firm_kind }}, ask for access to your business records on
          {{ brand.product_name }}. This request was sent to <b>{{ preview.recipient }}</b>.
        </p>
        <p v-else class="mt-2 text-sm text-gray-700">
          <b>{{ preview.business_name }}</b> has set up the appointment of <b>{{ preview.firm_name }}</b>,
          {{ preview.firm_kind }}, as its advisor on {{ brand.product_name }}. As an owner, your consent is needed. This
          request was sent to <b>{{ preview.recipient }}</b>.
        </p>
        <p class="mt-2 text-sm text-gray-700">
          Sign in with that account to see exactly what they would be able to do, and to give or refuse consent.
          Nothing is shared until you consent.
        </p>
        <div class="mt-5 flex flex-wrap gap-3">
          <RouterLink :to="{ name: 'login', query: { redirect: '/consent' } }" class="btn-primary" data-testid="consent-login">
            Sign in to review
          </RouterLink>
          <RouterLink :to="{ name: 'signup', query: { invite: '1' } }"
                      class="rounded-md border border-gray-300 px-4 py-2 text-sm hover:bg-gray-50" data-testid="consent-signup">
            New to {{ brand.product_name }}? Create your business
          </RouterLink>
        </div>
        <p class="mt-5 text-xs text-gray-500">
          {{ brand.product_name }} never asks for your password by email. Sign in only on this site.
          <button v-if="preview.flow === 'practice_request'" class="ml-1 underline" data-testid="consent-report-link"
                  @click="reporting = true">Not expecting this? Report it.</button>
        </p>
      </div>

      <!-- Signed in, but as someone else (or another problem opening it) -->
      <div v-else-if="!details" class="rounded-xl border border-gray-200 bg-white p-6 text-sm text-gray-700">
        <h1 class="text-lg font-semibold text-gray-900">{{ wrongAccount ? "Signed in as someone else" : "Could not open the request" }}</h1>
        <p class="mt-2" data-testid="consent-error">{{ error }}</p>
        <button v-if="wrongAccount" class="btn-primary mt-4" @click="signInAgain">Sign out and sign in as that account</button>
        <RouterLink v-if="inApp" to="/advisors" class="mt-4 inline-block text-sm font-medium text-primary">Back to Advisors →</RouterLink>
      </div>

      <!-- The consent page -->
      <div v-else class="rounded-xl border border-gray-200 bg-white shadow-sm" data-testid="consent-page">
        <div class="flex flex-wrap items-baseline justify-between gap-2 border-b border-gray-200 px-6 py-4">
          <h1 class="text-lg font-semibold text-gray-900">Authorisation of professional access</h1>
          <span class="font-mono text-xs text-gray-500">{{ details.request_reference }}</span>
        </div>

        <div class="space-y-2 border-b border-gray-200 px-6 py-4 text-sm">
          <div class="grid grid-cols-[7rem_1fr] gap-2">
            <span class="text-gray-500">Practice</span>
            <span><b>{{ details.firm_name }}</b> · {{ details.firm_kind }}</span>
          </div>
          <div class="grid grid-cols-[7rem_1fr] items-center gap-2">
            <span class="text-gray-500">Business</span>
            <span v-if="details.businesses.length === 1">
              <b>{{ details.businesses[0].name }}</b>
              <template v-if="details.businesses[0].gstin"> · GSTIN {{ details.businesses[0].gstin }}</template>
            </span>
            <select v-else-if="details.businesses.length > 1" v-model="companyId" class="form-input max-w-sm"
                    data-testid="consent-business">
              <option value="" disabled>Choose the business</option>
              <option v-for="b in details.businesses" :key="b.company_id" :value="b.company_id">
                {{ b.name }}{{ b.gstin ? ` · ${b.gstin}` : "" }}
              </option>
            </select>
            <span v-else class="text-red-700">
              Your account is not the owner of a business on {{ brand.product_name }}. Only the owner can give consent.
            </span>
          </div>
          <div v-if="details.requested_by" class="grid grid-cols-[7rem_1fr] gap-2">
            <span class="text-gray-500">Set up by</span>
            <span>{{ details.requested_by }}, for your business</span>
          </div>
          <p v-if="details.firm_invited" class="rounded-md bg-blue-50 p-3 text-blue-900">
            {{ details.firm_name }} is not on {{ brand.product_name }} yet. After you consent we invite them to join; access
            starts only if they accept.
          </p>
          <p v-else-if="details.flow !== 'practice_request'" class="rounded-md bg-blue-50 p-3 text-blue-900">
            After you consent, {{ details.firm_name }} is asked to accept. Access starts only when they do.
          </p>
          <p v-if="details.message" class="rounded-md bg-gray-50 p-3 italic text-gray-700">"{{ details.message }}"</p>
        </div>

        <div class="border-b border-gray-200 px-6 py-4">
          <h2 class="text-xs font-semibold uppercase tracking-wide text-gray-500">Services and access</h2>
          <p class="mt-1 text-xs text-gray-500">Untick anything you do not want to allow.</p>
          <label v-for="s in details.services" :key="s.key" class="mt-3 flex items-start gap-3 text-sm">
            <input type="checkbox" class="mt-1" :checked="chosen.includes(s.key)" :data-testid="`consent-service-${s.key}`"
                   @change="toggle(s.key)" />
            <span><b class="text-gray-900">{{ s.label }}</b><br /><span class="text-gray-700">{{ s.access }}</span></span>
          </label>
          <label v-if="booksChosen && details.include_banking" class="mt-3 flex items-start gap-3 text-sm">
            <input v-model="banking" type="checkbox" class="mt-1" data-testid="consent-banking" />
            <span><b class="text-gray-900">Bank statements and payment details</b><br />
              <span class="text-gray-700">Needed for bank reconciliation. Untick to keep them out.</span></span>
          </label>
          <p v-else-if="booksChosen" class="mt-3 text-sm text-gray-700">{{ details.banking_excluded }}</p>
        </div>

        <div class="space-y-2 border-b border-gray-200 px-6 py-4 text-sm text-gray-700">
          <div><span class="font-medium text-gray-900">Not included:</span> {{ details.always_excluded.join(" · ") }}</div>
          <div><span class="font-medium text-gray-900">Period:</span> {{ details.period }}</div>
          <div>
            <span class="font-medium text-gray-900">Your data:</span> the firm works on your behalf, keeps your
            information confidential, and loses access the moment you end it. Every action is logged and visible to you.
          </div>
        </div>

        <div class="border-b border-gray-200 px-6 py-4">
          <h2 class="text-xs font-semibold uppercase tracking-wide text-gray-500">Terms · version {{ details.terms_version }}</h2>
          <pre class="mt-2 max-h-64 overflow-y-auto whitespace-pre-wrap rounded-md border border-gray-200 bg-gray-50 p-3 font-sans text-xs leading-relaxed text-gray-700"
               data-testid="consent-terms">{{ details.terms_text }}</pre>
        </div>

        <div class="space-y-3 px-6 py-4 text-sm">
          <label class="flex items-start gap-3">
            <input v-model="declaredAuthority" type="checkbox" class="mt-1" data-testid="consent-authority" />
            <span>I am authorised to give this consent on behalf of <b>{{ business?.name ?? "the business" }}</b>.</span>
          </label>
          <label class="flex items-start gap-3">
            <input v-model="agreedTerms" type="checkbox" class="mt-1" data-testid="consent-terms-agree" />
            <span>I have read and agree to the terms above.</span>
          </label>

          <p v-if="error" class="rounded-md bg-red-50 p-3 text-red-700">{{ error }}</p>

          <div v-if="codeSent && !declining" class="rounded-md border border-blue-200 bg-blue-50 p-4" data-testid="consent-code-panel">
            <p class="text-blue-900">
              We emailed a 6-digit code to <b>{{ codeSent.sent_to }}</b>. Enter it to confirm your consent. It is valid
              for 10 minutes.
            </p>
            <div class="mt-3 flex flex-wrap items-center gap-3">
              <input v-model="code" inputmode="numeric" autocomplete="one-time-code" maxlength="7" placeholder="123456"
                     class="form-input w-32 font-mono tracking-widest" data-testid="consent-code" />
              <button class="btn-primary" :disabled="!canAuthorise || code.trim().length < 6" data-testid="consent-code-confirm"
                      @click="decide('authorise')">{{ busy ? "Recording…" : "Confirm and authorise" }}</button>
              <button class="text-sm text-gray-600 hover:underline" :disabled="busy" data-testid="consent-code-resend"
                      @click="sendCode">Send a new code</button>
            </div>
          </div>
          <div v-else-if="!declining" class="flex flex-wrap items-center gap-3 pt-2">
            <button class="btn-primary" :disabled="!canAuthorise" data-testid="consent-authorise" @click="decide('authorise')">
              {{ busy ? (inApp ? "Sending the code…" : "Recording…") : "I authorise" }}
            </button>
            <button class="text-sm text-gray-600 hover:underline" data-testid="consent-decline" @click="declining = true">Decline</button>
            <span class="text-xs text-gray-500">Open until {{ new Date(details.expires_at).toLocaleDateString("en-IN") }}</span>
            <span v-if="inApp" class="basis-full text-xs text-gray-500">
              To confirm it is you, we will email a 6-digit code to your address before your consent is recorded.
            </span>
            <button v-if="!inApp && details.flow === 'practice_request'" class="basis-full text-left text-xs text-gray-500 underline"
                    data-testid="consent-report-link-page" @click="reporting = true">Not expecting this request? Report it.</button>
          </div>
          <div v-else class="rounded-md border border-gray-200 p-3">
            <label class="block text-sm"><span class="font-medium text-gray-700">Reason (optional, shared with the firm)</span>
              <textarea v-model="reason" rows="2" class="form-input mt-1" data-testid="consent-reason" /></label>
            <div class="mt-3 flex gap-3">
              <button class="rounded-md bg-red-600 px-4 py-2 text-sm font-medium text-white disabled:opacity-50" :disabled="busy"
                      data-testid="consent-decline-confirm" @click="decide('decline')">Decline the request</button>
              <button class="text-sm text-gray-600 hover:underline" @click="declining = false">Back</button>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
