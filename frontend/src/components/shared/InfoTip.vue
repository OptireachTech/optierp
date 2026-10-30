<script setup lang="ts">
// The full business term behind a short grid header, a derived value or a
// statutory reference. Opens on hover and on keyboard focus, closes on Escape.
// No native `title` — that black browser tooltip duplicated the white tip.
//
// `floating` draws the bubble against the viewport instead of the icon, so a header inside a
// horizontally scrolling table (the report tables) is not clipped by that table's edges.

import { computed, nextTick, ref } from "vue";

const props = withDefaults(defineProps<{
  text: string;
  title?: string;
  statutoryRef?: string | null;
  size?: "sm" | "md";
  floating?: boolean;
}>(), {
  size: "sm",
  floating: false,
});

const open = ref(false);
const button = ref<HTMLElement | null>(null);
const bubble = ref<HTMLElement | null>(null);
const floatStyle = ref<Record<string, string>>({});

const buttonSize = computed(() =>
  props.size === "md" ? "h-5 w-5 text-[11px]" : "h-4 w-4 text-[10px]",
);

const BUBBLE_WIDTH = 256; // matches w-64
const GAP = 4;

async function place() {
  if (!props.floating) return;
  await nextTick();
  const anchor = button.value?.getBoundingClientRect();
  if (!anchor) return;
  const height = bubble.value?.offsetHeight ?? 0;
  const left = Math.min(Math.max(8, anchor.left + anchor.width / 2 - BUBBLE_WIDTH / 2), window.innerWidth - BUBBLE_WIDTH - 8);
  const fitsBelow = anchor.bottom + GAP + height <= window.innerHeight - 8;
  const top = fitsBelow ? anchor.bottom + GAP : Math.max(8, anchor.top - GAP - height);
  floatStyle.value = { left: `${left}px`, top: `${top}px` };
}

function show() {
  open.value = true;
  void place();
}

function toggle() {
  if (open.value) open.value = false;
  else show();
}
</script>

<template>
  <span class="relative inline-flex align-middle">
    <button
      ref="button"
      type="button"
      tabindex="0"
      data-testid="info-tip"
      class="inline-flex items-center justify-center rounded-full border border-gray-300 font-semibold leading-none text-gray-500 hover:border-primary hover:text-primary focus:outline-none focus:ring-1 focus:ring-primary"
      :class="buttonSize"
      :aria-label="title ? `${title}: ${text}` : text"
      :aria-expanded="open"
      @mouseenter="show"
      @mouseleave="open = false"
      @focus="show"
      @blur="open = false"
      @keydown.escape.stop="open = false"
      @click.prevent.stop="toggle"
    >
      i
    </button>
    <span
      v-if="open"
      ref="bubble"
      role="tooltip"
      data-testid="info-tip-text"
      class="z-40 w-64 rounded-md border border-gray-200 bg-white p-2.5 text-left text-xs font-normal normal-case tracking-normal text-gray-700 shadow-lg"
      :class="floating ? 'pointer-events-none fixed' : 'absolute left-1/2 top-full mt-1 -translate-x-1/2'"
      :style="floating ? floatStyle : undefined"
    >
      <span v-if="title" class="mb-1 block font-semibold text-gray-900">{{ title }}</span>
      <span class="block">{{ text }}</span>
      <span
        v-if="statutoryRef"
        class="mt-1.5 inline-block rounded bg-gray-100 px-1.5 py-0.5 font-mono text-[10px] text-gray-600"
      >{{ statutoryRef }}</span>
    </span>
  </span>
</template>
