<script setup lang="ts">
// A team invitation (Phase 4): the person chooses their own password and is signed in. Nobody
// else ever knew it, which is the point of inviting by link instead of handing one over.
import { onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { api } from "@/api/client";
import { brand } from "@/brand";
import { useAuthStore } from "@/stores/auth";
import { useOrganisationStore } from "@/stores/organisation";
import type { ErrorEnvelope, TokenResponse } from "@/types/core";
import { takeTokenFromHash } from "@/views/consent/consentLink";

interface InvitePreview {
  state: "open" | "accepted" | "expired";
  email: string | null;
  first_name: string | null;
  org_name: string | null;
  inviter: string | null;
}

const router = useRouter();
const auth = useAuthStore();
const token = ref<string | null>(null);
const preview = ref<InvitePreview | null>(null);
const loading = ref(true);
const invalid = ref("");
const password = ref("");
const confirm = ref("");
const busy = ref(false);
const error = ref("");

onMounted(async () => {
  token.value = takeTokenFromHash();
  if (!token.value) {
    invalid.value = "Open the whole link from the invitation email. If you reloaded this page, open the link again.";
    loading.value = false;
    return;
  }
  try {
    preview.value = (await api.post<InvitePreview>("/auth/invite/resolve", { token: token.value })).data;
  } catch (e) {
    invalid.value = (e as ErrorEnvelope).detail ?? "This invitation is not valid.";
  } finally {
    loading.value = false;
  }
});

async function accept(): Promise<void> {
  error.value = "";
  if (password.value !== confirm.value) {
    error.value = "The two passwords are not the same";
    return;
  }
  busy.value = true;
  try {
    if (auth.isAuthenticated) await auth.logout();
    const resp = await api.post<TokenResponse>("/auth/invite/accept", { token: token.value, password: password.value });
    auth.applyToken(resp.data);
    const org = await useOrganisationStore().load(true);
    void router.push(org?.is_practice && !org.acting_as_advisor ? "/practice" : "/");
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not accept the invitation";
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
        <h1 class="mt-4 text-xl font-semibold text-gray-900">Join your team on {{ brand.product_name }}</h1>
      </div>
      <p v-if="loading" class="text-center text-sm text-gray-500">Opening the invitation…</p>
      <div v-else-if="invalid || !preview || preview.state !== 'open'"
           class="rounded-lg border border-gray-200 bg-white p-6 text-sm text-gray-700 shadow-sm" data-testid="join-closed">
        <template v-if="preview?.state === 'accepted'">
          <p>This invitation has already been accepted. Sign in with your email address and the password you chose.</p>
          <RouterLink to="/login" class="mt-3 inline-block font-medium text-primary">Sign in</RouterLink>
        </template>
        <p v-else-if="preview?.state === 'expired'">
          This invitation has expired or was replaced by a newer one. Ask whoever invited you to send it again.
        </p>
        <p v-else>{{ invalid }}</p>
      </div>
      <form v-else class="space-y-4 rounded-lg border border-gray-200 bg-white p-6 shadow-sm" data-testid="join-form"
            @submit.prevent="accept">
        <p class="text-sm text-gray-700">
          <template v-if="preview.inviter"><b>{{ preview.inviter }}</b> invited you</template>
          <template v-else>You are invited</template>
          to join <b>{{ preview.org_name }}</b>. You will sign in as <b>{{ preview.email }}</b>.
        </p>
        <!-- For password managers: which account the new password belongs to. -->
        <input type="email" :value="preview.email ?? ''" autocomplete="username" readonly hidden />
        <div>
          <label for="pw" class="form-label">Choose a password</label>
          <input id="pw" v-model="password" type="password" required minlength="8" autocomplete="new-password"
                 class="form-input" data-testid="join-password" />
        </div>
        <div>
          <label for="pw2" class="form-label">The same again</label>
          <input id="pw2" v-model="confirm" type="password" required minlength="8" autocomplete="new-password"
                 class="form-input" data-testid="join-confirm" />
        </div>
        <p v-if="error" class="text-sm text-red-600">{{ error }}</p>
        <button type="submit" class="btn-primary w-full" :disabled="busy" data-testid="join-submit">
          {{ busy ? "Joining…" : "Join and sign in" }}
        </button>
      </form>
    </div>
  </div>
</template>
