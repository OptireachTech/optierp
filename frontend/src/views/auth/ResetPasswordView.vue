<script setup lang="ts">
// Choose a new password from the emailed link (Phase 4). The token arrives in the fragment
// (/reset-password#t=…) and is sent only in a request body.
import { onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { api } from "@/api/client";
import { brand } from "@/brand";
import { useAuthStore } from "@/stores/auth";
import type { ErrorEnvelope } from "@/types/core";
import { takeTokenFromHash } from "@/views/consent/consentLink";

const router = useRouter();
const auth = useAuthStore();
const token = ref<string | null>(null);
const email = ref("");
const loading = ref(true);
const invalid = ref("");
const password = ref("");
const confirm = ref("");
const busy = ref(false);
const error = ref("");

onMounted(async () => {
  token.value = takeTokenFromHash();
  if (!token.value) {
    invalid.value = "Open the whole link from the email. If you reloaded this page, open the link again.";
    loading.value = false;
    return;
  }
  try {
    email.value = (await api.post<{ email: string }>("/auth/reset-password/resolve", { token: token.value })).data.email;
  } catch (e) {
    invalid.value = (e as ErrorEnvelope).detail ?? "This link is not valid.";
  } finally {
    loading.value = false;
  }
});

async function submit(): Promise<void> {
  error.value = "";
  if (password.value !== confirm.value) {
    error.value = "The two passwords are not the same";
    return;
  }
  busy.value = true;
  try {
    const signedIn = (await api.post<{ email: string }>("/auth/reset-password", {
      token: token.value, new_password: password.value,
    })).data.email;
    if (auth.isAuthenticated) await auth.logout();  // every session was signed out
    void router.push({ name: "login", query: { reset: "1", email: signedIn } });
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not set the password";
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
        <h1 class="mt-4 text-xl font-semibold text-gray-900">Choose a new password</h1>
      </div>
      <p v-if="loading" class="text-center text-sm text-gray-500">Checking the link…</p>
      <div v-else-if="invalid" class="rounded-lg border border-gray-200 bg-white p-6 text-sm text-gray-700 shadow-sm"
           data-testid="reset-invalid">
        <p>{{ invalid }}</p>
        <RouterLink to="/forgot-password" class="mt-3 inline-block font-medium text-primary">Ask for a new link</RouterLink>
      </div>
      <form v-else class="space-y-4 rounded-lg border border-gray-200 bg-white p-6 shadow-sm" @submit.prevent="submit">
        <p class="text-sm text-gray-600">For <b>{{ email }}</b>. Choosing a new password signs you out on every device.</p>
        <div>
          <label for="pw" class="form-label">New password</label>
          <input id="pw" v-model="password" type="password" required minlength="8" autocomplete="new-password"
                 class="form-input" data-testid="reset-password" />
        </div>
        <div>
          <label for="pw2" class="form-label">The same again</label>
          <input id="pw2" v-model="confirm" type="password" required minlength="8" autocomplete="new-password"
                 class="form-input" data-testid="reset-confirm" />
        </div>
        <p v-if="error" class="text-sm text-red-600">{{ error }}</p>
        <button type="submit" class="btn-primary w-full" :disabled="busy" data-testid="reset-submit">
          {{ busy ? "Saving…" : "Set the new password" }}
        </button>
      </form>
    </div>
  </div>
</template>
