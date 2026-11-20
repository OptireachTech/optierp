<script setup lang="ts">
// A business's own onboarding: its self row in the practice-client table, so it gets the
// same checklist, data migration and tie-out a practice uses for a client.
import { onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { api } from "@/api/client";
import type { ErrorEnvelope } from "@/types/core";
import type { PracticeClient } from "@/types/practice";

const router = useRouter();
const error = ref("");

onMounted(async () => {
  try {
    const self = (await api.get<PracticeClient>("/organisation/getting-started")).data;
    void router.replace(`/practice/clients/${self.id}`);
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not open Getting started";
  }
});
</script>

<template>
  <div class="mx-auto max-w-3xl">
    <p v-if="error" class="rounded-md bg-red-50 p-3 text-sm text-red-700">{{ error }}</p>
    <p v-else class="text-sm text-gray-500">Opening your checklist…</p>
  </div>
</template>
