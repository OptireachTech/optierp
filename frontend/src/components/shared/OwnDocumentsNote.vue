<script setup lang="ts">
// Own documents only (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §20): on a list of documents the
// signed-in person sees only partly, say so, so nobody thinks the rest were lost. The database
// does the limiting; this only explains it.
import { computed } from "vue";
import { useAccessStore } from "@/stores/access";
import type { DocumentArea } from "@/types/organisation";

const props = defineProps<{ area: DocumentArea }>();
const access = useAccessStore();
const shown = computed(() => !!access.data?.own_documents?.includes(props.area));
</script>

<template>
  <p v-if="shown" class="mb-3 rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-800" data-testid="own-documents-note">
    Showing only the documents you raised. Your organisation's owner set this on Team.
  </p>
</template>
