<script setup lang="ts">
// The legal-content review queue.
//
// Engineering builds the engine; a qualified Company Secretary approves the wording
// and the applicability. Until a rule is published it cannot generate a single
// calendar row — which is exactly why the whole module could be built before any of
// this text was signed off.
import { computed, ref } from "vue";
import { api } from "@/api/client";
import type { ErrorEnvelope } from "@/types/core";
import type { ComplianceRule } from "@/types/secretarial";

// The same four-step gate covers the document templates: the wording of a notice or a resolution
// is as much a professional's judgement as a deadline.
type Tab = "rules" | "templates" | "library";
// Resolution library entries are content packs too, listed on their own tab.
const LIBRARY_EVENT = "RESOLUTION_LIBRARY";
const tab = ref<Tab>("rules");
const rules = ref<ComplianceRule[]>([]);
const counts = ref<Record<string, number>>({});
const loading = ref(false);
const error = ref<ErrorEnvelope | null>(null);
const filter = ref("");

const NEXT: Record<string, string> = {
  draft: "reviewed",
  reviewed: "approved",
  approved: "published",
};

const TONE: Record<string, string> = {
  draft: "bg-gray-100 text-gray-600",
  reviewed: "bg-blue-100 text-blue-800",
  approved: "bg-purple-100 text-purple-800",
  published: "bg-green-100 text-green-800",
  retired: "bg-gray-200 text-gray-500",
};

function switchTab(next: Tab): void {
  tab.value = next;
  filter.value = "";
  load();
}

const reviewBase = computed(() =>
  tab.value === "rules" ? "/secretarial/compliance/rules" : "/secretarial/documents/packs",
);

const shown = computed(() =>
  filter.value ? rules.value.filter((r) => r.review_status === filter.value) : rules.value,
);

const publishedCount = computed(() => counts.value.published ?? 0);

// Wording whose law has not been checked for six months is flagged for a fresh check: the Act,
// the rules and the notifications move, and a reviewer needs to see which content is behind.
const STALE_DAYS = 180;
function lawAge(rule: ComplianceRule): number | null {
  if (!rule.law_as_at) return null;
  return Math.floor((Date.now() - new Date(rule.law_as_at).getTime()) / 86_400_000);
}
const staleCount = computed(
  () => rules.value.filter((r) => !r.superseded_by_id && (lawAge(r) ?? STALE_DAYS) >= STALE_DAYS).length,
);
const totalCount = computed(() => Object.values(counts.value).reduce((a, b) => a + b, 0));

async function load(): Promise<void> {
  loading.value = true;
  error.value = null;
  try {
    if (tab.value === "rules") {
      rules.value = (await api.get<ComplianceRule[]>("/secretarial/compliance/rules")).data;
      counts.value = (await api.get<Record<string, number>>("/secretarial/compliance/rules/review-status")).data;
    } else {
      const packs = (await api.get<(ComplianceRule & { event_type?: string })[]>("/secretarial/documents/packs")).data;
      rules.value = packs.filter((p) => (p.event_type === LIBRARY_EVENT) === (tab.value === "library"));
      const tally: Record<string, number> = {};
      for (const r of rules.value) tally[r.review_status] = (tally[r.review_status] ?? 0) + 1;
      counts.value = tally;
    }
  } catch (e) {
    error.value = (e as { response?: { data: ErrorEnvelope } }).response?.data ?? (e as ErrorEnvelope);
  } finally {
    loading.value = false;
  }
}

async function advance(rule: ComplianceRule): Promise<void> {
  const target = NEXT[rule.review_status];
  if (!target) return;

  const body: Record<string, unknown> = { review_status: target };
  if (target === "published") {
    const name = window.prompt(
      (tab.value === "rules"
        ? "Publishing makes this rule generate real compliance deadlines.\n\n"
        : "Publishing makes this template produce real notices, minutes and resolutions.\n\n") +
        "Name of the Company Secretary or legal professional who reviewed this wording:",
      rule.reviewer_name ?? "",
    );
    if (!name) return;
    const credential = window.prompt("Membership number (e.g. ACS 12345), optional:", "");
    body.reviewer_name = name;
    body.reviewer_credential = credential || null;
    body.reviewed_on = new Date().toISOString().slice(0, 10);
  }

  error.value = null;
  try {
    await api.post(`${reviewBase.value}/${rule.id}/review`, body);
    await load();
  } catch (e) {
    error.value = (e as { response?: { data: ErrorEnvelope } }).response?.data ?? (e as ErrorEnvelope);
  }
}

load();
</script>

<template>
  <div>
    <div class="mb-4">
      <h1 class="text-xl font-semibold text-gray-900">Statutory content review</h1>
      <p class="max-w-3xl text-sm text-gray-500">
        {{ tab === "rules" ? "Every compliance rule" : tab === "library" ? "Every resolution in the library" : "Every document template" }} carries its source
        citation and moves through draft → reviewed → approved → published.
        {{ tab === "rules"
          ? "Only published rules generate deadlines, so unreviewed wording can never reach a client's calendar."
          : tab === "library"
            ? "Only published entries can be put on an agenda."
            : "Only published templates produce notices, minutes and resolutions." }}
      </p>
    </div>

    <div class="mb-3 flex gap-1.5">
      <button
        class="rounded px-3 py-1.5 text-sm"
        :class="tab === 'rules' ? 'bg-gray-800 text-white' : 'bg-gray-100 text-gray-600'"
        @click="switchTab('rules')"
      >
        Compliance rules
      </button>
      <button
        class="rounded px-3 py-1.5 text-sm"
        :class="tab === 'templates' ? 'bg-gray-800 text-white' : 'bg-gray-100 text-gray-600'"
        @click="switchTab('templates')"
      >
        Document templates
      </button>
      <button
        class="rounded px-3 py-1.5 text-sm"
        :class="tab === 'library' ? 'bg-gray-800 text-white' : 'bg-gray-100 text-gray-600'"
        @click="switchTab('library')"
      >
        Resolution library
      </button>
    </div>

    <div class="mb-4 rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
      <div class="flex flex-wrap items-center gap-4">
        <div>
          <p class="text-[11px] uppercase tracking-wide text-gray-400">Published</p>
          <p class="text-2xl font-semibold" :class="publishedCount ? 'text-green-600' : 'text-gray-400'">
            {{ publishedCount }} / {{ totalCount }}
          </p>
        </div>
        <div :title="`Law last checked ${STALE_DAYS} or more days ago, or never recorded`">
          <p class="text-[11px] uppercase tracking-wide text-gray-400">Law check due</p>
          <p class="text-2xl font-semibold" :class="staleCount ? 'text-amber-600' : 'text-gray-400'">{{ staleCount }}</p>
        </div>
        <div class="flex flex-wrap gap-1.5">
          <button
            class="rounded px-2 py-1 text-xs"
            :class="filter === '' ? 'bg-gray-800 text-white' : 'bg-gray-100 text-gray-600'"
            @click="filter = ''"
          >
            All
          </button>
          <button
            v-for="(n, status) in counts"
            :key="status"
            class="rounded px-2 py-1 text-xs"
            :class="filter === status ? 'bg-gray-800 text-white' : TONE[status]"
            @click="filter = status"
          >
            {{ status }} ({{ n }})
          </button>
        </div>
      </div>
    </div>

    <p v-if="error" class="mb-3 rounded border border-red-200 bg-red-50 p-3 text-sm text-red-700">
      {{ error.detail }}
    </p>
    <p v-if="loading" class="text-sm text-gray-500">Loading…</p>

    <div class="overflow-x-auto rounded-lg border border-gray-200 bg-white shadow-sm">
      <table class="min-w-full divide-y divide-gray-200 text-sm">
        <thead class="bg-gray-50 text-left text-xs uppercase tracking-wide text-gray-500">
          <tr>
            <th class="px-3 py-2">Code</th>
            <th class="px-3 py-2">{{ tab === "rules" ? "Obligation" : "Template" }}</th>
            <th class="px-3 py-2">Source</th>
            <th class="px-3 py-2" title="The day the law this wording states was last checked">Law as at</th>
            <th class="px-3 py-2">Reviewed by</th>
            <th class="px-3 py-2">State</th>
            <th class="px-3 py-2"></th>
          </tr>
        </thead>
        <tbody class="divide-y divide-gray-100">
          <tr v-for="rule in shown" :key="rule.id" class="hover:bg-gray-50">
            <td class="whitespace-nowrap px-3 py-2 font-mono text-xs text-gray-600">{{ rule.code }}</td>
            <td class="px-3 py-2">
              <p class="font-medium text-gray-900">{{ rule.title }}</p>
              <p class="text-xs text-gray-400">
                <template v-if="tab === 'rules'">{{ rule.act }} {{ rule.section }} · </template>version {{ rule.version }}
                <span v-if="rule.superseded_by_id" class="ml-1 rounded bg-gray-200 px-1 text-gray-600">superseded by a later version</span>
              </p>
            </td>
            <td class="px-3 py-2 text-xs text-gray-500">{{ rule.source_ref || "—" }}</td>
            <td class="whitespace-nowrap px-3 py-2 text-xs">
              <span v-if="!rule.law_as_at" class="text-amber-700">not recorded</span>
              <span v-else :class="(lawAge(rule) ?? 0) >= STALE_DAYS && !rule.superseded_by_id ? 'text-amber-700' : 'text-gray-500'">
                {{ rule.law_as_at }}
                <span v-if="(lawAge(rule) ?? 0) >= STALE_DAYS && !rule.superseded_by_id" class="block">check due</span>
              </span>
            </td>
            <td class="px-3 py-2 text-xs text-gray-500">
              {{ rule.reviewer_name || "—" }}
              <span v-if="rule.reviewed_on" class="block">{{ rule.reviewed_on }}</span>
            </td>
            <td class="px-3 py-2">
              <span class="rounded px-1.5 py-0.5 text-xs" :class="TONE[rule.review_status]">
                {{ rule.review_status }}
              </span>
            </td>
            <td class="px-3 py-2 text-right">
              <button
                v-if="NEXT[rule.review_status]"
                class="text-xs text-blue-600 hover:underline"
                @click="advance(rule)"
              >
                Mark {{ NEXT[rule.review_status] }} →
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
