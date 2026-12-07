<script setup lang="ts">
// "Forgot password?" (docs/CA_CS_ADVISOR_CONSENT_PLAN.md, Phase 4). The answer is the same
// whether or not the address has an account, so this page cannot be used to find out.
import { ref } from "vue";
import { api } from "@/api/client";
import { brand } from "@/brand";
import type { ErrorEnvelope } from "@/types/core";

const email = ref("");
const busy = ref(false);
const done = ref("");
const error = ref("");

async function submit(): Promise<void> {
  busy.value = true;
  error.value = "";
  try {
    done.value = (await api.post<{ message: string }>("/auth/forgot-password", { email: email.value })).data.message;
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not send the email. Try again in a minute.";
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <div class="flex min-h-screen items-center justify-center bg-gray-50 px-4">
    <div class="w-full max-w-sm">
      <div class="mb-8 text-center">
        <img :src="brand.logo_url" :alt="brand.product_name" class="mx-auto h-14 w-14" />
        <h1 class="mt-4 text-xl font-semibold text-gray-900">Reset your password</h1>
      </div>
      <div v-if="done" class="rounded-lg border border-gray-200 bg-white p-6 text-sm text-gray-700 shadow-sm"
           data-testid="forgot-done">
        <p>{{ done }}</p>
        <p class="mt-2">The link works once, for one hour. Check your spam folder if it has not arrived in a few minutes.</p>
      </div>
      <form v-else class="space-y-4 rounded-lg border border-gray-200 bg-white p-6 shadow-sm" @submit.prevent="submit">
        <p class="text-sm text-gray-600">Enter the email address you sign in with. We will email you a link to choose a new password.</p>
        <div>
          <label for="email" class="form-label">Email</label>
          <input id="email" v-model="email" type="email" required autocomplete="email" class="form-input"
                 data-testid="forgot-email" />
        </div>
        <p v-if="error" class="text-sm text-red-600">{{ error }}</p>
        <button type="submit" class="btn-primary w-full" :disabled="busy" data-testid="forgot-submit">
          {{ busy ? "Sending…" : "Email me a link" }}
        </button>
      </form>
      <p class="mt-4 text-center text-sm text-gray-500">
        <RouterLink to="/login" class="font-medium text-primary">Back to sign in</RouterLink>
      </p>
    </div>
  </div>
</template>
