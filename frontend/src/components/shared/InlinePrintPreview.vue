<script setup lang="ts">
// A document's print preview embedded in the page (not a modal): the themed HTML is fetched
// with auth and rendered in a sandboxed iframe that grows to the document's own height, so a
// stack of previews reads as one scrolling page. Loads only when scrolled near (`lazy`), so a
// long trail of linked documents does not fire every render at once.
import { onBeforeUnmount, onMounted, ref } from "vue";
import { fetchPrintHtml } from "@/api/client";
import type { ErrorEnvelope } from "@/types/core";

const props = withDefaults(defineProps<{ path: string; title?: string; lazy?: boolean }>(), { lazy: true });

const root = ref<HTMLElement | null>(null);
const iframeEl = ref<HTMLIFrameElement | null>(null);
const html = ref("");
const loading = ref(false);
const loaded = ref(false);
const error = ref<ErrorEnvelope | null>(null);
const height = ref(320);
let observer: IntersectionObserver | null = null;
let resizeObserver: ResizeObserver | null = null;

async function load(): Promise<void> {
  if (loaded.value || loading.value) return;
  loading.value = true;
  error.value = null;
  try {
    const raw = await fetchPrintHtml(`${props.path}?format=html`);
    // the A4 margins are @page rules (paper only); give the on-screen page the same breathing room
    html.value = raw.replace("</head>", "<style>@media screen{body{padding:24px 28px}}</style></head>");
    loaded.value = true;
  } catch (e) {
    error.value = e as ErrorEnvelope;
  } finally {
    loading.value = false;
  }
}

function fit(): void {
  const doc = iframeEl.value?.contentDocument;
  if (!doc?.documentElement) return;
  height.value = Math.max(200, doc.documentElement.scrollHeight + 8);
}

function onFrameLoad(): void {
  fit();
  const doc = iframeEl.value?.contentDocument;
  // images (logo, signature) can land after load and change the height
  resizeObserver?.disconnect();
  if (doc?.body && "ResizeObserver" in window) {
    resizeObserver = new ResizeObserver(fit);
    resizeObserver.observe(doc.body);
  }
}

function printDoc(): void {
  iframeEl.value?.contentWindow?.print();
}

onMounted(() => {
  if (!props.lazy || !("IntersectionObserver" in window)) {
    void load();
    return;
  }
  observer = new IntersectionObserver(
    (entries) => {
      if (entries.some((e) => e.isIntersecting)) {
        observer?.disconnect();
        void load();
      }
    },
    { rootMargin: "600px 0px" },
  );
  if (root.value) observer.observe(root.value);
});

onBeforeUnmount(() => {
  observer?.disconnect();
  resizeObserver?.disconnect();
});

defineExpose({ printDoc, load });
</script>

<template>
  <div ref="root" class="relative bg-gray-100">
    <div v-if="!loaded && !error" class="flex h-48 items-center justify-center text-sm text-gray-400">
      {{ loading ? "Loading preview…" : "Preview loads as you scroll" }}
    </div>
    <div v-else-if="error" class="flex h-32 items-center justify-center px-6 text-center text-sm text-red-600">
      {{ error.detail || "This preview could not be loaded." }}
    </div>
    <iframe
      v-if="loaded"
      ref="iframeEl"
      :srcdoc="html"
      :style="{ height: `${height}px` }"
      class="block w-full border-0 bg-white"
      sandbox="allow-same-origin allow-modals"
      :title="title || 'Document preview'"
      @load="onFrameLoad"
    ></iframe>
  </div>
</template>
