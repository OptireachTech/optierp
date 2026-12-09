<script setup lang="ts">
// Where the router sends someone who opens a screen their roles do not cover (Phase 2 of
// docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md): says what is missing and who can give it.
import { computed } from "vue";
import { useRoute } from "vue-router";
import { requirementFor } from "@/config/routeAccess";
import { useAccessStore } from "@/stores/access";

const MODULE_LABELS: Record<string, string> = {
  selling: "Sales", buying: "Purchase", stock: "Inventory", manufacturing: "Manufacturing",
  accounting: "Accounting", taxation: "Taxation", secretarial: "Secretarial", data_migration: "Data Migration",
};
const ACTION_WORDS: Record<string, string> = { read: "open", create: "create", report: "run the reports for" };

const route = useRoute();
const access = useAccessStore();
const from = computed(() => (typeof route.query.from === "string" ? route.query.from : ""));
const what = computed(() => {
  const req = requirementFor(from.value, access.data?.masters);
  if (!req) return "open this page";
  if ("module" in req) return `open the ${MODULE_LABELS[req.module] ?? req.module} module`;
  if ("anyOf" in req) return "open this page";
  return `${ACTION_WORDS[req.action] ?? req.action} ${req.doctype} records`;
});
const askWhom = computed(() => {
  const names = access.owners;
  if (!names.length) return "an owner of this organisation";
  if (names.length === 1) return names[0];
  return `${names.slice(0, -1).join(", ")} or ${names[names.length - 1]}`;
});
</script>

<template>
  <div class="mx-auto mt-16 max-w-lg rounded-xl border border-gray-200 bg-white p-8 text-center shadow-sm" data-testid="no-access">
    <div class="text-4xl">🔒</div>
    <h1 class="mt-3 text-xl font-semibold text-gray-900">You don't have access to this</h1>
    <p class="mt-2 text-sm text-gray-600">Your access here does not let you {{ what }}.</p>
    <p class="mt-2 text-sm text-gray-600">If you need it, ask <b data-testid="no-access-owners">{{ askWhom }}</b> to add it for you on <b>Team</b>.</p>
    <RouterLink to="/" class="btn-primary mt-6 inline-block">Back to home</RouterLink>
  </div>
</template>
