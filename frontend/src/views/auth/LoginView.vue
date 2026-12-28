<script setup lang="ts">
import { ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { brand } from "@/brand";
import { useAuthStore, type OtpRequestOut } from "@/stores/auth";
import { useOrganisationStore } from "@/stores/organisation";
import type { ErrorEnvelope } from "@/types/core";

const router = useRouter();
const route = useRoute();
const auth = useAuthStore();

// Back from "choose a new password": say so, and fill in the address.
const email = ref(typeof route.query.email === "string" ? route.query.email : "");
const resetDone = route.query.reset === "1";
const password = ref("");
const loading = ref(false);
const error = ref<string | null>(null);

// Sign in by mobile number: ask for a code, then enter it. In development simulation no message is
// sent and the code comes back to be shown here (copy it into the box).
const useMobile = ref(false);
const mobile = ref("");
const code = ref("");
const sent = ref<OtpRequestOut | null>(null);
const copied = ref(false);

function switchMode(toMobile: boolean): void {
  useMobile.value = toMobile;
  error.value = null;
  sent.value = null;
  code.value = "";
}

async function afterSignIn(): Promise<void> {
  let redirect = route.query.redirect as string | undefined;
  if (!redirect) {
    // A practice works from its client list; everyone else starts at Home.
    const org = await useOrganisationStore().load(true);
    redirect = org?.is_practice && !org.acting_as_advisor ? "/practice" : "/";
  }
  void router.push(redirect);
}

async function submit(): Promise<void> {
  loading.value = true;
  error.value = null;
  try {
    await auth.login(email.value, password.value);
    await afterSignIn();
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Login failed";
  } finally {
    loading.value = false;
  }
}

async function askForCode(): Promise<void> {
  loading.value = true;
  error.value = null;
  copied.value = false;
  try {
    sent.value = await auth.requestSignInCode(mobile.value);
    code.value = "";
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not send a code";
  } finally {
    loading.value = false;
  }
}

async function submitCode(): Promise<void> {
  loading.value = true;
  error.value = null;
  try {
    await auth.loginWithCode(sent.value?.mobile ?? mobile.value, code.value);
    await afterSignIn();
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Login failed";
  } finally {
    loading.value = false;
  }
}

async function copyCode(): Promise<void> {
  if (!sent.value?.simulated_code) return;
  try {
    await navigator.clipboard.writeText(sent.value.simulated_code);
    copied.value = true;
  } catch {
    copied.value = false;
  }
}
</script>

<template>
  <div class="flex min-h-screen items-center justify-center bg-gray-50 px-4">
    <div class="w-full max-w-sm">
      <div class="mb-8 text-center">
        <img :src="brand.logo_url" :alt="brand.product_name" class="mx-auto h-14 w-14" />
        <h1 class="mt-4 text-xl font-semibold text-gray-900">{{ brand.product_name }}</h1>
        <p class="text-sm text-gray-500">{{ brand.tagline }}</p>
      </div>
      <p v-if="resetDone" class="mb-4 rounded-md bg-green-50 p-3 text-sm text-green-800" data-testid="login-reset-done">
        Your password was changed. Sign in with the new one.
      </p>
      <form
        v-if="!useMobile"
        class="space-y-4 rounded-lg border border-gray-200 bg-white p-6 shadow-sm"
        @submit.prevent="submit"
      >
        <div>
          <label for="email" class="form-label">Email</label>
          <input id="email" v-model="email" type="email" required autocomplete="email" class="form-input" />
        </div>
        <div>
          <div class="flex items-baseline justify-between">
            <label for="password" class="form-label">Password</label>
            <RouterLink to="/forgot-password" class="text-xs font-medium text-primary" data-testid="forgot-link">
              Forgot password?
            </RouterLink>
          </div>
          <input
            id="password"
            v-model="password"
            type="password"
            required
            autocomplete="current-password"
            class="form-input"
          />
        </div>
        <p v-if="error" class="text-sm text-red-600">{{ error }}</p>
        <button type="submit" class="btn-primary w-full" :disabled="loading">
          {{ loading ? "Signing in…" : "Sign in" }}
        </button>
        <button type="button" class="w-full text-center text-sm font-medium text-primary" data-testid="use-mobile" @click="switchMode(true)">
          Sign in with mobile number instead
        </button>
      </form>

      <div v-else class="space-y-4 rounded-lg border border-gray-200 bg-white p-6 shadow-sm" data-testid="mobile-login">
        <form class="space-y-2" @submit.prevent="askForCode">
          <label for="mobile" class="form-label">Mobile number</label>
          <div class="flex gap-2">
            <input
              id="mobile"
              v-model="mobile"
              type="tel"
              required
              autocomplete="tel"
              placeholder="98123 45678"
              class="form-input"
              data-testid="login-mobile"
            />
            <button type="submit" class="btn-secondary whitespace-nowrap" :disabled="loading" data-testid="send-code">
              {{ sent ? "Send again" : "Send code" }}
            </button>
          </div>
          <p class="text-xs text-gray-500">The number confirmed on your account under My reminders.</p>
        </form>

        <template v-if="sent">
          <div
            v-if="sent.simulated_code"
            class="rounded-md border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900"
            data-testid="simulated-code"
          >
            <p class="text-xs">Simulation: no message was sent. Your code is</p>
            <div class="mt-1 flex items-center gap-3">
              <span class="font-mono text-2xl font-semibold tracking-widest">{{ sent.simulated_code }}</span>
              <button type="button" class="text-xs font-medium text-primary" @click="copyCode">
                {{ copied ? "Copied" : "Copy" }}
              </button>
            </div>
          </div>
          <p v-else class="text-sm text-gray-600" data-testid="code-message">{{ sent.message }}</p>

          <form v-if="!sent.simulated || sent.simulated_code" class="space-y-2" @submit.prevent="submitCode">
            <label for="code" class="form-label">Code</label>
            <input
              id="code"
              v-model="code"
              inputmode="numeric"
              autocomplete="one-time-code"
              maxlength="6"
              required
              placeholder="6-digit code"
              class="form-input font-mono tracking-widest"
              data-testid="login-code"
            />
            <button type="submit" class="btn-primary w-full" :disabled="loading || code.trim().length < 6" data-testid="code-sign-in">
              {{ loading ? "Signing in…" : "Sign in" }}
            </button>
          </form>
        </template>

        <p v-if="error" class="text-sm text-red-600">{{ error }}</p>
        <button type="button" class="w-full text-center text-sm font-medium text-primary" @click="switchMode(false)">
          Sign in with email and password
        </button>
      </div>

      <p class="mt-4 text-center text-sm text-gray-500">
        New here? <RouterLink to="/signup" class="font-medium text-primary" data-testid="signup-link">Create an account</RouterLink>
      </p>
      <p class="mt-2 text-center text-xs text-gray-400">
        Need help? <a :href="`mailto:${brand.support_email}`" class="text-primary">{{ brand.support_email }}</a>
      </p>
    </div>
  </div>
</template>
