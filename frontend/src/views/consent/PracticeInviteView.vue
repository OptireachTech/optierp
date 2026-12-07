<script setup lang="ts">
// A business's emailed invitation to a practice not yet on the platform (plan §6.6).
// Before sign-in it says who is asking and for what. A partner signed in with the invited
// address takes the request into the practice's Requests inbox, where it is accepted or
// declined like any other. Someone new creates their practice from here.
import { onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api } from "@/api/client";
import { brand } from "@/brand";
import { useAuthStore } from "@/stores/auth";
import type { ErrorEnvelope } from "@/types/core";
import type { PracticeInvitePreview } from "@/types/organisation";
import {
  clearPracticeInvite,
  readPracticeInvite,
  savePracticeInvite,
  takeTokenFromHash,
} from "@/views/consent/consentLink";

const route = useRoute();
const router = useRouter();
const auth = useAuthStore();
const token = ref<string | null>(null);
const preview = ref<PracticeInvitePreview | null>(null);
const loading = ref(true);
const error = ref("");
const wrongAccount = ref(false);
const claimed = ref(false);
const busy = ref(false);

async function init(): Promise<void> {
  loading.value = true;
  error.value = "";
  preview.value = null;
  claimed.value = false;
  token.value = takeTokenFromHash() ?? readPracticeInvite()?.token ?? null;
  if (!token.value) {
    loading.value = false;
    return;
  }
  try {
    const p = (await api.post<PracticeInvitePreview>("/practice-invites/resolve", { token: token.value })).data;
    preview.value = p;
    if (p.state === "open") {
      savePracticeInvite({ token: token.value, businessName: p.business_name, invitedEmail: p.invited_email,
                           invitedKind: p.invited_kind });
    } else {
      clearPracticeInvite();
    }
  } catch (e) {
    clearPracticeInvite();
    error.value = (e as ErrorEnvelope).detail ?? "This link is not valid.";
  } finally {
    loading.value = false;
  }
}

async function claim(): Promise<void> {
  if (!token.value) return;
  busy.value = true;
  error.value = "";
  try {
    await api.post("/practice-invites/claim", { token: token.value });
    claimed.value = true;
    clearPracticeInvite();
  } catch (e) {
    const env = e as ErrorEnvelope;
    wrongAccount.value = env.code === "ERR_INVITE_WRONG_ACCOUNT";
    error.value = env.detail ?? "Could not take the request";
  } finally {
    busy.value = false;
  }
}

async function signInAgain(): Promise<void> {
  await auth.logout();
  void router.push({ name: "login", query: { redirect: "/practice-invite" } });
}

onMounted(init);
watch(() => route.hash, (h) => { if (/(?:^#|&)t=/.test(h)) void init(); });
</script>

<template>
  <div class="min-h-screen bg-gray-50 px-4 py-10">
    <div class="mx-auto w-full max-w-2xl">
      <div class="mb-6 flex items-center gap-3">
        <img :src="brand.logo_url" :alt="brand.product_name" class="h-9 w-9" />
        <div class="text-sm font-semibold text-gray-700">{{ brand.product_name }}</div>
      </div>
      <p v-if="loading" class="text-sm text-gray-500">Opening the invitation…</p>
      <div v-else-if="!token || !preview" class="rounded-xl border border-gray-200 bg-white p-6 text-sm text-gray-700">
        <h1 class="text-lg font-semibold text-gray-900">This link is not valid</h1>
        <p class="mt-2">{{ error || "This page opens from the link in an invitation email." }}</p>
      </div>
      <div v-else-if="claimed" class="rounded-xl border border-gray-200 bg-white p-6 text-sm text-gray-700" data-testid="invite-claimed">
        <h1 class="text-lg font-semibold text-gray-900">The request is in your Requests</h1>
        <p class="mt-2"><b>{{ preview.business_name }}</b>'s request is now in <b>Practice → Requests from businesses</b>. Accept it there to start, or decline it.</p>
        <RouterLink to="/practice" class="btn-primary mt-5 inline-block">Go to Practice</RouterLink>
      </div>
      <div v-else-if="preview.state !== 'open'" class="rounded-xl border border-gray-200 bg-white p-6 text-sm text-gray-700" data-testid="invite-closed">
        <h1 class="text-lg font-semibold text-gray-900">
          {{ preview.state === "claimed" ? "Already taken" : preview.state === "link_expired" ? "This link has expired" : "This invitation is closed" }}
        </h1>
        <p class="mt-2">
          {{ preview.state === "claimed"
            ? `This invitation from ${preview.business_name} is already in a practice's Requests. If that is yours, open Practice.`
            : `The invitation from ${preview.business_name} was withdrawn, answered or has expired. They can send a new one.` }}
        </p>
        <RouterLink v-if="preview.state === 'claimed'" to="/practice" class="mt-4 inline-block text-sm font-medium text-primary">Open Practice →</RouterLink>
      </div>
      <div v-else class="rounded-xl border border-gray-200 bg-white p-6" data-testid="invite-open">
        <h1 class="text-xl font-semibold text-gray-900">{{ preview.business_name }} would like you as their advisor</h1>
        <p class="mt-2 text-sm text-gray-700">
          They use {{ brand.product_name }} for their accounts and compliance, and an owner has already consented to give
          your practice access for: <b>{{ preview.services.join(", ") }}</b>. This invitation was sent to
          <b>{{ preview.invited_email }}</b>.
        </p>
        <template v-if="auth.isAuthenticated">
          <p class="mt-3 text-sm text-gray-700">Take the request into your practice's Requests to accept or decline it.</p>
          <p v-if="error" class="mt-3 rounded-md bg-red-50 p-3 text-sm text-red-700" data-testid="invite-error">{{ error }}</p>
          <div class="mt-5 flex flex-wrap gap-3">
            <button class="btn-primary" :disabled="busy" data-testid="invite-claim" @click="claim">Take this request</button>
            <button v-if="wrongAccount" class="rounded-md border border-gray-300 px-4 py-2 text-sm" @click="signInAgain">Sign in as that address</button>
          </div>
        </template>
        <template v-else>
          <p class="mt-3 text-sm text-gray-700">
            Sign in if your practice is already on {{ brand.product_name }}, or create its account (the address above
            becomes your sign-in). Nothing is shared with you until you accept.
          </p>
          <div class="mt-5 flex flex-wrap gap-3">
            <RouterLink :to="{ name: 'login', query: { redirect: '/practice-invite' } }" class="btn-primary" data-testid="invite-login">Sign in</RouterLink>
            <RouterLink :to="{ name: 'signup', query: { practice_invite: '1' } }"
                        class="rounded-md border border-gray-300 px-4 py-2 text-sm hover:bg-gray-50" data-testid="invite-signup">
              Create your practice's account
            </RouterLink>
          </div>
          <p class="mt-5 text-xs text-gray-500">
            {{ brand.product_name }} is the business's software. It is not a party to your professional engagement and takes
            no fee or commission for it.
          </p>
        </template>
      </div>
    </div>
  </div>
</template>
