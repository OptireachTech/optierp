<script setup lang="ts">
// Shown on every screen while the session is inside a practice client's books: which
// client you are working in, and the way back. Acting in the wrong client's books is the
// mistake this exists to prevent.
import { useRouter } from "vue-router";
import { usePracticeStore } from "@/stores/practice";

const practice = usePracticeStore();
const router = useRouter();

async function back(): Promise<void> {
  const clientId = practice.visit?.clientId;
  await practice.backToFirm();
  void router.push(clientId ? `/practice/clients/${clientId}` : "/practice");
}
</script>

<template>
  <div
    v-if="practice.inClientBooks && practice.visit"
    class="mb-4 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-blue-200 bg-blue-50 px-4 py-2 text-sm"
    data-testid="practice-banner"
  >
    <span class="text-blue-900">
      Working in <b>{{ practice.visit.clientName }}</b>'s records
      <span v-if="practice.visit.firmName" class="text-blue-700">· for {{ practice.visit.firmName }}</span>
    </span>
    <button class="font-medium text-blue-800 hover:underline" :disabled="practice.switching" @click="back">
      ← Back to client checklist
    </button>
  </div>
</template>
