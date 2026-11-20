<script setup lang="ts">
// A business's own onboarding: its self row in the practice-client table, so it gets the
// same checklist, data migration and tie-out a practice uses for a client. Rendered here
// (not redirected to /practice/clients/:id) so a business stays on its own page, with its
// own menu, and "Back to Getting started" has somewhere to come back to.
import { onMounted, ref } from "vue";
import { api } from "@/api/client";
import type { ErrorEnvelope } from "@/types/core";
import type { PracticeClient } from "@/types/practice";
import PracticeClientView from "@/views/practice/PracticeClientView.vue";

const selfId = ref<string | null>(null);
const error = ref("");

onMounted(async () => {
  try {
    selfId.value = (await api.get<PracticeClient>("/organisation/getting-started")).data.id;
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not open Getting started";
  }
});
</script>

<template>
  <PracticeClientView v-if="selfId" :client-id="selfId" />
  <div v-else class="mx-auto max-w-3xl">
    <p v-if="error" class="rounded-md bg-red-50 p-3 text-sm text-red-700">{{ error }}</p>
    <p v-else class="text-sm text-gray-500">Opening your checklist…</p>
  </div>
</template>
