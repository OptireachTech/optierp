<script setup lang="ts">
// "Confirm your email address" (docs/CA_CS_ADVISOR_CONSENT_PLAN.md, Phase 4). Shown until the
// person proves they hold their mailbox, by the link sent at sign-up or by any other link or
// code we email them. A practice must have confirmed before it can email businesses.
import { computed, onMounted, ref } from "vue";
import { api } from "@/api/client";
import { useAuthStore } from "@/stores/auth";
import type { ErrorEnvelope } from "@/types/core";

const auth = useAuthStore();
const state = ref<"idle" | "sending" | "sent" | "error">("idle");
const message = ref("");

const show = computed(() => !!auth.profile && !auth.profile.email_verified_at);

onMounted(async () => {
  if (!auth.profile) {
    try {
      await auth.fetchProfile();
    } catch {
      /* the banner is a nicety; never block the shell */
    }
  }
});

async function resend(): Promise<void> {
  state.value = "sending";
  try {
    const sent = (await api.post<{ sent: boolean }>("/auth/verify-email/resend")).data.sent;
    state.value = "sent";
    message.value = sent ? "Sent. Open the link in the email to confirm." : "Your address is already confirmed.";
    if (!sent) await auth.fetchProfile();
  } catch (e) {
    state.value = "error";
    message.value = (e as ErrorEnvelope).detail ?? "Could not send the email";
  }
}
</script>

<template>
  <div v-if="show" class="mb-4 flex flex-wrap items-center gap-3 rounded-md border border-amber-200 bg-amber-50 px-4 py-2 text-sm text-amber-900"
       data-testid="verify-email-banner">
    <span>Confirm your email address, <b>{{ auth.email }}</b>, by opening the link we email you.</span>
    <button v-if="state !== 'sent'" class="font-medium text-amber-900 underline disabled:opacity-50"
            :disabled="state === 'sending'" data-testid="verify-email-resend" @click="resend">
      {{ state === "sending" ? "Sending…" : "Email me a link" }}
    </button>
    <span v-if="message" :class="state === 'error' ? 'text-red-700' : ''">{{ message }}</span>
  </div>
</template>
