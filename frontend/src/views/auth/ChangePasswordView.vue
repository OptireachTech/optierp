<script setup lang="ts">
// Change your own password. Someone whose password was chosen by their owner or partner
// (added to a team, or reset) is sent here before anything else; everyone else reaches it
// from the menu. Changing it signs the account out everywhere else.
import { computed, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { brand } from "@/brand";
import { useAuthStore } from "@/stores/auth";
import type { ErrorEnvelope } from "@/types/core";

const auth = useAuthStore();
const route = useRoute();
const router = useRouter();

const forced = computed(() => auth.mustChangePassword);
const current = ref("");
const next = ref("");
const confirm = ref("");
const saving = ref(false);
const error = ref("");
const done = ref(false);

const canSave = computed(
  () => current.value.length > 0 && next.value.length >= 8 && next.value === confirm.value && !saving.value,
);

async function save(): Promise<void> {
  saving.value = true;
  error.value = "";
  try {
    await auth.changePassword(current.value, next.value);
    done.value = true;
    const redirect = (route.query.redirect as string) || "/";
    setTimeout(() => void router.replace(redirect), forced.value ? 0 : 900);
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not change the password";
  } finally {
    saving.value = false;
  }
}

async function signOut(): Promise<void> {
  await auth.logout();
  void router.push({ name: "login" });
}
</script>

<template>
  <div class="flex min-h-screen items-center justify-center bg-gray-50 px-4">
    <div class="w-full max-w-sm">
      <div class="mb-6 text-center">
        <img :src="brand.logo_url" :alt="brand.product_name" class="mx-auto h-12 w-12" />
        <h1 class="mt-4 text-xl font-semibold text-gray-900">
          {{ forced ? "Choose your own password" : "Change your password" }}
        </h1>
        <p class="mt-1 text-sm text-gray-500">
          <template v-if="forced">
            You signed in with a temporary password someone else gave you. Pick one only you know
            before you carry on.
          </template>
          <template v-else>Signs you out on every other device.</template>
        </p>
      </div>
      <form class="space-y-4 rounded-lg border border-gray-200 bg-white p-6 shadow-sm" @submit.prevent="save">
        <div>
          <label for="cur" class="form-label">{{ forced ? "Temporary password" : "Current password" }}</label>
          <input id="cur" v-model="current" type="password" autocomplete="current-password" class="form-input"
                 data-testid="current-password" />
        </div>
        <div>
          <label for="new" class="form-label">New password <span class="font-normal text-gray-400">(8+ characters)</span></label>
          <input id="new" v-model="next" type="password" autocomplete="new-password" class="form-input"
                 data-testid="new-password" />
        </div>
        <div>
          <label for="again" class="form-label">New password again</label>
          <input id="again" v-model="confirm" type="password" autocomplete="new-password" class="form-input"
                 data-testid="confirm-password" />
          <p v-if="confirm && next !== confirm" class="mt-1 text-xs text-red-600">Passwords do not match.</p>
        </div>
        <p v-if="error" class="rounded-md bg-red-50 p-3 text-sm text-red-700">{{ error }}</p>
        <p v-if="done" class="rounded-md bg-green-50 p-3 text-sm text-green-800">Password changed.</p>
        <button type="submit" class="btn-primary w-full" :disabled="!canSave" data-testid="save-password">
          {{ saving ? "Saving…" : "Save password" }}
        </button>
      </form>
      <p class="mt-4 text-center text-sm text-gray-500">
        <RouterLink v-if="!forced" to="/" class="font-medium text-primary">Cancel</RouterLink>
        <button v-else class="font-medium text-primary hover:underline" @click="signOut">Sign out</button>
      </p>
    </div>
  </div>
</template>
