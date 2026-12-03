<script setup lang="ts">
// The link from the "confirm your email address" email (Phase 4). Works signed in or not.
import { onMounted, ref } from "vue";
import { api } from "@/api/client";
import { brand } from "@/brand";
import { useAuthStore } from "@/stores/auth";
import type { ErrorEnvelope } from "@/types/core";
import { takeTokenFromHash } from "@/views/consent/consentLink";

const auth = useAuthStore();
const loading = ref(true);
const confirmed = ref("");
const error = ref("");

onMounted(async () => {
  const token = takeTokenFromHash();
  if (!token) {
    error.value = "Open the whole link from the email.";
    loading.value = false;
    return;
  }
  try {
    confirmed.value = (await api.post<{ email: string }>("/auth/verify-email", { token })).data.email;
    if (auth.isAuthenticated) await auth.fetchProfile().catch(() => undefined);
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "This link is not valid.";
  } finally {
    loading.value = false;
  }
});
</script>

<template>
  <div class="flex min-h-screen items-center justify-center bg-gray-50 px-4">
    <div class="w-full max-w-sm rounded-lg border border-gray-200 bg-white p-6 text-sm text-gray-700 shadow-sm">
      <img :src="brand.logo_url" :alt="brand.product_name" class="mb-4 h-10 w-10" />
      <p v-if="loading">Confirming…</p>
      <template v-else-if="confirmed">
        <h1 class="text-lg font-semibold text-gray-900" data-testid="verify-done">Email address confirmed</h1>
        <p class="mt-2"><b>{{ confirmed }}</b> is confirmed. Thank you.</p>
      </template>
      <template v-else>
        <h1 class="text-lg font-semibold text-gray-900">This link did not work</h1>
        <p class="mt-2" data-testid="verify-error">{{ error }}</p>
      </template>
      <RouterLink :to="auth.isAuthenticated ? '/' : '/login'" class="btn-primary mt-5 inline-block">
        {{ auth.isAuthenticated ? "Continue" : "Sign in" }}
      </RouterLink>
    </div>
  </div>
</template>
