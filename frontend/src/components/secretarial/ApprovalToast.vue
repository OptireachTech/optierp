<script setup lang="ts">
// "Submitted for approval" — said out loud, wherever you happen to be.
//
// A guarded action that needs a second signature comes back from the API as a 202
// (it was filed, not refused), which api/client.ts turns into an error envelope and
// broadcasts as `secretarial:approval-required`. Views already render that envelope's
// `detail`, but each in its own corner and colour, usually red. This is the one
// consistent, non-alarming place it also appears: someone who is allowed to do the
// thing and has just done the first half of it should not be shown a warning.
import { onBeforeUnmount, onMounted, ref } from "vue";
import { useRouter } from "vue-router";

const router = useRouter();
const shown = ref(false);
const message = ref("");
let timer: ReturnType<typeof setTimeout> | undefined;

function onApproval(event: Event): void {
  const detail = (event as CustomEvent<{ detail?: string }>).detail;
  message.value =
    detail?.detail ?? "Submitted for approval. Someone else has to approve it before it takes effect.";
  shown.value = true;
  clearTimeout(timer);
  timer = setTimeout(() => (shown.value = false), 9000);
}

onMounted(() => window.addEventListener("secretarial:approval-required", onApproval));
onBeforeUnmount(() => {
  window.removeEventListener("secretarial:approval-required", onApproval);
  clearTimeout(timer);
});
</script>

<template>
  <Transition
    enter-active-class="transition duration-200"
    enter-from-class="translate-y-2 opacity-0"
    leave-active-class="transition duration-150"
    leave-to-class="opacity-0"
  >
    <div
      v-if="shown"
      role="status"
      class="fixed bottom-4 right-4 z-50 max-w-sm rounded-lg border border-blue-200 bg-white p-4 shadow-lg"
    >
      <p class="text-sm font-medium text-gray-900">Waiting for a second approver</p>
      <p class="mt-1 text-sm text-gray-600">{{ message }}</p>
      <div class="mt-3 flex gap-3 text-sm">
        <button
          class="text-blue-700 hover:underline"
          @click="
            shown = false;
            router.push('/secretarial/approvals');
          "
        >
          See the queue
        </button>
        <button class="text-gray-500 hover:underline" @click="shown = false">Dismiss</button>
      </div>
    </div>
  </Transition>
</template>
