<script setup lang="ts">
// Shown on every screen while the session is inside a practice client's books (which
// client, and the way back), and while a business is working through its own Getting
// started list (which step, and the way back). Acting in the wrong client's books is the
// mistake the first exists to prevent; getting lost half-way through setup, the second.
import { computed } from "vue";
import { useRoute, useRouter } from "vue-router";
import { usePracticeStore } from "@/stores/practice";

const practice = usePracticeStore();
const router = useRouter();
const route = useRoute();

const guide = computed(() => practice.guide);
const showSelfGuide = computed(
  () =>
    !practice.inClientBooks &&
    !!guide.value?.self &&
    !route.path.startsWith("/getting-started") &&
    !route.path.startsWith("/practice"),
);

async function back(): Promise<void> {
  const clientId = practice.visit?.clientId;
  await practice.backToFirm();
  void router.push(clientId ? `/practice/clients/${clientId}` : "/practice");
}

function backToChecklist(): void {
  const to = guide.value?.returnTo ?? "/getting-started";
  practice.clearGuide();
  void router.push(to);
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
      <span v-if="guide && guide.clientId === practice.visit.clientId" class="text-blue-700">
        · Now: {{ guide.itemTitle }}</span>
    </span>
    <button class="font-medium text-blue-800 hover:underline" :disabled="practice.switching" @click="back">
      ← Back to client checklist
    </button>
  </div>
  <div
    v-else-if="showSelfGuide && guide"
    class="mb-4 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2 text-sm"
    data-testid="guide-banner"
  >
    <span class="text-emerald-900">
      Getting started · Now: <b>{{ guide.itemTitle }}</b>
    </span>
    <button class="font-medium text-emerald-800 hover:underline" @click="backToChecklist">
      ← Back to Getting started
    </button>
  </div>
</template>
