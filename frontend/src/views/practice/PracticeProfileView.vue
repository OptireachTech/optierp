<script setup lang="ts">
// What a practice shows businesses (docs/CA_CS_ADVISOR_CONSENT_PLAN.md §6.1). Factual fields
// only: ICAI allows no ratings, reviews or fees on a listing, and ICSI allows no listing of a
// CS firm at all, so the "list us" switch exists for CA practices only.
import { computed, onMounted, reactive, ref } from "vue";
import { api } from "@/api/client";
import { brand } from "@/brand";
import type { ErrorEnvelope } from "@/types/core";
import type { PracticeProfile } from "@/types/organisation";
import { SERVICE_LABEL, type Service } from "@/types/practice";

const profile = ref<PracticeProfile | null>(null);
const error = ref("");
const saved = ref("");
const busy = ref(false);
const form = reactive({
  city: "", state: "", icai_frn: "", icai_membership_no: "", icsi_membership_no: "", icsi_cop_no: "",
  services_offered: [] as Service[], accepting_clients: true, listed: false,
});
const ORDER: Service[] = ["books", "gst", "tds", "itr", "secretarial"];
const isCa = computed(() => profile.value?.kind !== "cs");
const isCs = computed(() => profile.value?.kind !== "ca");

function fill(p: PracticeProfile): void {
  profile.value = p;
  Object.assign(form, {
    city: p.city ?? "", state: p.state ?? "", icai_frn: p.icai_frn ?? "", icai_membership_no: p.icai_membership_no ?? "",
    icsi_membership_no: p.icsi_membership_no ?? "", icsi_cop_no: p.icsi_cop_no ?? "",
    services_offered: [...p.services_offered] as Service[], accepting_clients: p.accepting_clients, listed: p.listed,
  });
}

function toggle(s: Service): void {
  form.services_offered = form.services_offered.includes(s)
    ? form.services_offered.filter((x) => x !== s) : [...form.services_offered, s];
}

async function save(): Promise<void> {
  busy.value = true;
  error.value = "";
  saved.value = "";
  try {
    fill((await api.put<PracticeProfile>("/practice/profile", {
      ...form, listed: isCa.value && form.listed,
      city: form.city || null, state: form.state || null, icai_frn: form.icai_frn || null,
      icai_membership_no: form.icai_membership_no || null, icsi_membership_no: form.icsi_membership_no || null,
      icsi_cop_no: form.icsi_cop_no || null,
    })).data);
    saved.value = "Saved.";
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not save";
  } finally {
    busy.value = false;
  }
}

onMounted(async () => {
  try {
    fill((await api.get<PracticeProfile>("/practice/profile")).data);
  } catch (e) {
    error.value = (e as ErrorEnvelope).detail ?? "Could not load the profile";
  }
});
</script>

<template>
  <div class="mx-auto max-w-3xl">
    <RouterLink to="/practice" class="text-xs text-primary hover:underline">← Practice</RouterLink>
    <h1 class="mt-2 text-2xl font-semibold text-gray-900">Practice profile</h1>
    <p class="mt-1 text-sm text-gray-500">
      What businesses on {{ brand.product_name }} see about your practice when they look for an advisor. Factual details
      only: no ratings, reviews or fees are ever shown.
    </p>
    <p v-if="error" class="mt-4 rounded-md bg-red-50 p-3 text-sm text-red-700">{{ error }}</p>

    <div v-if="profile" class="mt-6 space-y-5 rounded-xl border border-gray-200 bg-white p-6 text-sm" data-testid="practice-profile">
      <div>
        <div class="font-semibold text-gray-900">{{ profile.display_name }}</div>
        <div class="text-xs text-gray-500">{{ profile.kind_label }}</div>
      </div>
      <div class="grid gap-4 sm:grid-cols-2">
        <label class="block"><span class="font-medium text-gray-700">City</span>
          <input v-model="form.city" class="form-input mt-1" data-testid="profile-city" /></label>
        <label class="block"><span class="font-medium text-gray-700">State</span>
          <input v-model="form.state" class="form-input mt-1" /></label>
        <template v-if="isCa">
          <label class="block"><span class="font-medium text-gray-700">ICAI firm registration no. (FRN)</span>
            <input v-model="form.icai_frn" class="form-input mt-1 uppercase" placeholder="012345W" data-testid="profile-frn" /></label>
          <label class="block"><span class="font-medium text-gray-700">ICAI membership no. (partner)</span>
            <input v-model="form.icai_membership_no" class="form-input mt-1" /></label>
        </template>
        <template v-if="isCs">
          <label class="block"><span class="font-medium text-gray-700">ICSI membership no.</span>
            <input v-model="form.icsi_membership_no" class="form-input mt-1 uppercase" placeholder="A12345" data-testid="profile-icsi" /></label>
          <label class="block"><span class="font-medium text-gray-700">Certificate of practice (COP) no.</span>
            <input v-model="form.icsi_cop_no" class="form-input mt-1" /></label>
        </template>
      </div>

      <div>
        <div class="font-medium text-gray-700">Services you offer</div>
        <div class="mt-2 flex flex-wrap gap-2">
          <button v-for="s in ORDER" :key="s" type="button" class="rounded-md border px-3 py-1.5"
                  :class="form.services_offered.includes(s) ? 'border-primary bg-primary/5' : 'border-gray-200'"
                  :data-testid="`profile-service-${s}`" @click="toggle(s)">
            {{ form.services_offered.includes(s) ? "✓ " : "" }}{{ SERVICE_LABEL[s] }}
          </button>
        </div>
        <p class="mt-1 text-xs text-gray-500">Audit, tax audit and certification work are not offered here.</p>
      </div>

      <label class="flex items-start gap-2">
        <input v-model="form.accepting_clients" type="checkbox" class="mt-0.5" />
        <span>Accepting new clients</span>
      </label>

      <div v-if="profile.can_be_listed" class="rounded-lg border border-gray-200 p-4">
        <label class="flex items-start gap-2">
          <input v-model="form.listed" type="checkbox" class="mt-0.5" data-testid="profile-listed" />
          <span><b>Let businesses on {{ brand.product_name }} find us in the list of CA practices.</b><br />
            <span class="text-xs text-gray-600">
              For non-exclusive services only (no audit or certification), as ICAI's guidelines allow. You appear once we
              have checked your ICAI numbers. Changing a number later means we check again.
            </span></span>
        </label>
        <p class="mt-2 text-xs" :class="profile.verified ? 'text-green-700' : 'text-gray-500'" data-testid="profile-verified">
          {{ profile.verified ? "✓ ICAI numbers checked." : "Not checked yet." }}
          <template v-if="profile.listed && !profile.verified"> You will appear in the list once they are checked.</template>
        </p>
      </div>
      <p v-else class="rounded-lg bg-blue-50 p-3 text-xs text-blue-900">
        Company Secretary practices are not listed: the ICSI guidelines (2023, para 6.4(v)) do not allow listing on
        aggregators. Businesses can still find you by your ICSI membership or COP number, or the email you sign in with,
        and can invite you by email.
      </p>

      <div class="flex items-center gap-3">
        <button class="btn-primary" :disabled="busy" data-testid="profile-save" @click="save">{{ busy ? "Saving…" : "Save" }}</button>
        <span v-if="saved" class="text-sm text-green-700">{{ saved }}</span>
      </div>
    </div>
  </div>
</template>
