<script setup lang="ts">
// GST Settings — per-company GST configuration that the India-compliance layer reads
// (registration type, filing cadence, e-invoice / e-way-bill applicability, SEZ). The
// GSTIN + place-of-supply state are derived from the company (set the GSTIN on the Company).
import { computed, onMounted, reactive, ref } from "vue";
import { api } from "@/api/client";
import type { ErrorEnvelope } from "@/types/core";

interface GstSettings {
  registration_type: string;
  filing_cadence: string;
  composition_category: string;
  e_invoice_applicable: boolean;
  e_way_bill_applicable: boolean;
  is_sez: boolean;
  collect_gst_on_advances: boolean;
  is_ecommerce_operator: boolean;
  tcs_rate: string;
  gsp_provider: string | null;
  sales_invoice_series: string;
  gstin: string | null;
  gst_state: string | null;
  next_sales_invoice: string | null;
}

const form = reactive<GstSettings>({
  registration_type: "Regular",
  filing_cadence: "Monthly",
  composition_category: "Trader",
  e_invoice_applicable: false,
  e_way_bill_applicable: false,
  is_sez: false,
  collect_gst_on_advances: true,
  is_ecommerce_operator: false,
  tcs_rate: "0.5",
  gsp_provider: null,
  sales_invoice_series: "SINV/.FY./",
  gstin: null,
  gst_state: null,
  next_sales_invoice: null,
});

// GST Rule 46: an invoice number is at most 16 characters of letters, digits, '-' and '/'.
// This preview only guides typing; the server checks the series again when it is saved.
const GST_NUMBER_MAX = 16;
const SERIES_PRESETS = ["SINV/.FY./", "INV/.FY./", "SI-.YY.-.####"];

function expandSeries(pattern: string, on: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  const fyStart = on.getMonth() >= 3 ? on.getFullYear() : on.getFullYear() - 1;
  const tokens: Record<string, string> = {
    YYYY: String(on.getFullYear()),
    YY: pad(on.getFullYear() % 100),
    MM: pad(on.getMonth() + 1),
    DD: pad(on.getDate()),
    FY: `${pad(fyStart % 100)}-${pad((fyStart + 1) % 100)}`,
  };
  let digits = 5;
  let out = "";
  for (const part of pattern.trim().split(".")) {
    if (part in tokens) out += tokens[part];
    else if (/^#+$/.test(part)) digits = part.length;
    else out += part;
  }
  return out + "1".padStart(digits, "0");
}

const seriesSample = computed(() => expandSeries(form.sales_invoice_series || "", new Date()));
const seriesProblem = computed<string | null>(() => {
  const literals = (form.sales_invoice_series || "").trim().split(".")
    .filter((p) => !["YYYY", "YY", "MM", "DD", "FY"].includes(p) && !/^#+$/.test(p));
  if (!form.sales_invoice_series?.trim()) return "Enter a numbering series.";
  if (literals.some((p) => !/^[A-Za-z0-9/-]*$/.test(p))) return "Only letters, digits, '-' and '/' are allowed.";
  if (seriesSample.value.length > GST_NUMBER_MAX)
    return `Numbers would be ${seriesSample.value.length} characters — GST allows at most ${GST_NUMBER_MAX}.`;
  return null;
});
const loading = ref(false);
const saving = ref(false);
const error = ref<ErrorEnvelope | null>(null);
const notice = ref<string | null>(null);

async function load(): Promise<void> {
  loading.value = true;
  error.value = null;
  try {
    Object.assign(form, (await api.get<GstSettings>("/gst-settings")).data);
  } catch (e) {
    error.value = e as ErrorEnvelope;
  } finally {
    loading.value = false;
  }
}

async function save(): Promise<void> {
  saving.value = true;
  error.value = null;
  notice.value = null;
  try {
    Object.assign(form, (await api.put<GstSettings>("/gst-settings", form)).data);
    notice.value = "GST settings saved.";
    setTimeout(() => (notice.value = null), 2500);
  } catch (e) {
    error.value = e as ErrorEnvelope;
  } finally {
    saving.value = false;
  }
}

onMounted(load);
</script>

<template>
  <div class="max-w-2xl space-y-6">
    <div>
      <h1 class="text-xl font-semibold text-gray-900">GST Settings</h1>
      <p class="text-sm text-gray-500">
        How this company is registered under GST. The rest of the compliance layer (invoices, returns,
        e-invoice, e-way bill) reads these.
      </p>
    </div>

    <p v-if="notice" class="rounded bg-green-50 px-3 py-2 text-sm text-green-700">{{ notice }}</p>
    <p v-if="error" class="rounded bg-red-50 px-3 py-2 text-sm text-red-600">{{ error.detail }}</p>

    <section class="rounded-lg border border-gray-200 bg-white p-6 shadow-sm">
      <h2 class="mb-3 text-sm font-semibold text-gray-900">Registration</h2>
      <dl class="mb-4 grid grid-cols-2 gap-3 text-sm">
        <div>
          <dt class="text-gray-500">GSTIN</dt>
          <dd class="font-mono font-medium">{{ form.gstin || "— not set —" }}</dd>
        </div>
        <div>
          <dt class="text-gray-500">Registered state (GST)</dt>
          <dd class="font-medium">{{ form.gst_state || "—" }}</dd>
        </div>
      </dl>
      <p v-if="!form.gstin" class="mb-4 text-xs text-amber-600">
        No GSTIN on the company yet — set it on the
        <RouterLink to="/companies" class="text-blue-600 hover:underline">Company</RouterLink>
        (its first 2 digits decide your state and intra/inter-state GST).
      </p>

      <div class="grid grid-cols-2 gap-4">
        <div>
          <label class="form-label">Registration type</label>
          <select v-model="form.registration_type" class="form-input">
            <option value="Regular">Regular</option>
            <option value="Composition">Composition</option>
          </select>
        </div>
        <div>
          <label class="form-label">Filing cadence</label>
          <select v-model="form.filing_cadence" class="form-input" :disabled="form.registration_type === 'Composition'">
            <option value="Monthly">Monthly (GSTR-1 + 3B)</option>
            <option value="QRMP">QRMP (quarterly + IFF)</option>
          </select>
        </div>
        <div v-if="form.registration_type === 'Composition'">
          <label class="form-label">Composition category</label>
          <select v-model="form.composition_category" class="form-input">
            <option value="Trader">Trader (1%)</option>
            <option value="Manufacturer">Manufacturer (1%)</option>
            <option value="Restaurant">Restaurant (5%)</option>
            <option value="Service Provider">Service Provider (6%)</option>
          </select>
        </div>
      </div>
      <p v-if="form.registration_type === 'Composition'" class="mt-3 text-xs text-gray-500">
        Composition dealers issue a Bill of Supply (no output GST), pay a flat composite tax on turnover,
        and file <strong>CMP-08</strong> (quarterly) + <strong>GSTR-4</strong> (annual) — not GSTR-1/3B.
      </p>
    </section>

    <section class="rounded-lg border border-gray-200 bg-white p-6 shadow-sm">
      <h2 class="mb-3 text-sm font-semibold text-gray-900">Compliance options</h2>
      <div class="space-y-3 text-sm">
        <label class="flex items-start gap-3">
          <input v-model="form.e_invoice_applicable" type="checkbox" class="mt-0.5 rounded border-gray-300" />
          <span>
            <span class="font-medium text-gray-800">E-Invoice applicable</span>
            <span class="block text-xs text-gray-500">Generate an e-invoice (IRN + QR) for B2B sales. Required above the turnover threshold.</span>
          </span>
        </label>
        <label class="flex items-start gap-3">
          <input v-model="form.e_way_bill_applicable" type="checkbox" class="mt-0.5 rounded border-gray-300" />
          <span>
            <span class="font-medium text-gray-800">E-Way Bill applicable</span>
            <span class="block text-xs text-gray-500">Generate e-way bills when transporting goods over ₹50,000.</span>
          </span>
        </label>
        <label class="flex items-start gap-3">
          <input v-model="form.is_sez" type="checkbox" class="mt-0.5 rounded border-gray-300" />
          <span>
            <span class="font-medium text-gray-800">SEZ unit</span>
            <span class="block text-xs text-gray-500">This company operates in a Special Economic Zone (affects place-of-supply / tax treatment).</span>
          </span>
        </label>
        <label v-if="form.registration_type !== 'Composition'" class="flex items-start gap-3">
          <input v-model="form.collect_gst_on_advances" type="checkbox" class="mt-0.5 rounded border-gray-300" />
          <span>
            <span class="font-medium text-gray-800">GST on advances (services)</span>
            <span class="block text-xs text-gray-500">Book output GST when a service advance is received (reported in GSTR-1 Table 11 + 3B 3.1a). Goods advances are exempt.</span>
          </span>
        </label>
        <label class="flex items-start gap-3">
          <input v-model="form.is_ecommerce_operator" type="checkbox" class="mt-0.5 rounded border-gray-300" />
          <span>
            <span class="font-medium text-gray-800">E-commerce operator (TCS u/s 52)</span>
            <span class="block text-xs text-gray-500">This company is a marketplace that collects TCS from sellers and files GSTR-8.</span>
          </span>
        </label>
        <div v-if="form.is_ecommerce_operator" class="ml-7 max-w-[10rem]">
          <label class="form-label">TCS rate %</label>
          <input v-model="form.tcs_rate" type="number" step="0.01" class="form-input" />
        </div>
      </div>
      <div class="mt-4 max-w-sm">
        <label class="form-label">GSP / IRP provider (for live push)</label>
        <input
          v-model="form.gsp_provider"
          class="form-input"
          placeholder="none (JSON export only)"
        />
        <p class="mt-1 text-xs text-gray-500">
          Name of the GST Suvidha Provider used to push e-invoices / e-way bills / returns. Leave
          blank for JSON-only (download &amp; upload on the portal). Credentials are held securely,
          not here.
        </p>
      </div>
    </section>

    <section class="rounded-lg border border-gray-200 bg-white p-6 shadow-sm" data-testid="invoice-numbering">
      <h2 class="mb-1 text-sm font-semibold text-gray-900">Invoice numbering</h2>
      <p class="mb-3 text-xs text-gray-500">
        How sales invoices and credit notes are numbered. GST allows at most 16 characters — letters,
        digits, <code>-</code> and <code>/</code> — unique within the financial year. Use
        <code>.FY.</code> for the financial year (26-27); <code>.YYYY.</code>, <code>.YY.</code> or
        <code>.MM.</code> for dates; and <code>.####.</code> to set how many digits the counter has (5 by default).
      </p>
      <div class="grid grid-cols-2 gap-4">
        <div>
          <label class="form-label" for="sales-invoice-series">Sales invoice series</label>
          <input
            id="sales-invoice-series"
            v-model="form.sales_invoice_series"
            class="form-input font-mono"
            :class="seriesProblem ? 'border-red-400' : ''"
            placeholder="SINV/.FY./"
          />
          <div class="mt-1 flex flex-wrap gap-1">
            <button
              v-for="p in SERIES_PRESETS"
              :key="p"
              type="button"
              class="rounded border border-gray-200 px-1.5 py-0.5 font-mono text-[11px] text-gray-600 hover:bg-gray-50"
              @click="form.sales_invoice_series = p"
            >{{ p }}</button>
          </div>
        </div>
        <div class="text-sm">
          <p class="text-gray-500">Looks like</p>
          <p class="font-mono font-medium" data-testid="series-sample">
            {{ seriesSample }}
            <span class="text-xs font-normal" :class="seriesProblem ? 'text-red-600' : 'text-gray-400'">
              ({{ seriesSample.length }} characters)
            </span>
          </p>
          <p v-if="form.next_sales_invoice" class="mt-1 text-xs text-gray-500">
            Next invoice with the saved series: <span class="font-mono">{{ form.next_sales_invoice }}</span>
          </p>
        </div>
      </div>
      <p v-if="seriesProblem" class="mt-2 text-xs text-red-600">{{ seriesProblem }}</p>
      <p class="mt-2 text-xs text-gray-500">
        Changing the series affects new invoices only; numbers already issued stay as they are.
      </p>
    </section>

    <div class="flex justify-end">
      <button class="btn-primary" :disabled="saving || loading || !!seriesProblem" @click="save">
        {{ saving ? "Saving…" : "Save GST settings" }}
      </button>
    </div>
  </div>
</template>
