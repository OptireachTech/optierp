<script setup lang="ts">
// Share capital: who holds what, how it moved, and the paper that proves it.
//
// Four tabs rather than four pages because they are one story read at different
// depths — the cap table is the answer, the certificates are the evidence, the
// transfers are the history, and the events are what is about to change it. Splitting
// them across routes would make the common task (check a holding, then look at the
// certificate behind it) a navigation exercise.
import { computed, ref, watch } from "vue";
import { api } from "@/api/client";
import { useSecretarialStore } from "@/stores/secretarial";
import type { ErrorEnvelope, ListResponse } from "@/types/core";
import type {
  CapitalEvent,
  CapitalEventType,
  CapTable,
  DividendCheck,
  Meeting,
  MemberRow,
  ShareCertificate,
  ShareTransfer,
} from "@/types/secretarial";

const store = useSecretarialStore();

type Tab = "cap-table" | "certificates" | "transfers" | "events";
const tab = ref<Tab>("cap-table");

const capTable = ref<CapTable | null>(null);
const certificates = ref<ShareCertificate[]>([]);
const transfers = ref<ShareTransfer[]>([]);
const events = ref<CapitalEvent[]>([]);
const members = ref<MemberRow[]>([]);
const meetings = ref<Meeting[]>([]);
const dividend = ref<DividendCheck | null>(null);

const loading = ref(false);
const busy = ref("");
const error = ref<ErrorEnvelope | null>(null);
const notice = ref("");

const certFilter = ref("issued");
const showIssue = ref(false);
const showTransfer = ref(false);
const showEvent = ref(false);

const issueForm = ref({ member_id: "", no_of_shares: "", share_class: "Equity", face_value: "", issued_on: "" });
const transferForm = ref({
  transferor_member_id: "",
  transferee_member_id: "",
  no_of_shares: "",
  consideration: "",
  stamp_duty: "",
  executed_on: "",
  depository_ref: "",
});

// Rule 9A / 9B, from the demat screen's own reading. While it is in force a transfer is made
// between demat accounts (no SH-4, no certificate) and an allotment cuts no certificate.
const dematScope = ref<{ regime: string; status: string } | null>(null);
const dematInForce = computed(
  () => dematScope.value?.status === "in_force" && ["rule_9a", "rule_9b"].includes(dematScope.value.regime),
);
const dematRule = computed(() => (dematScope.value?.regime === "rule_9a" ? "Rule 9A" : "Rule 9B"));
const eventForm = ref({
  event_type: "right_issue" as CapitalEventType,
  title: "",
  shares_offered: "",
  price_per_share: "",
  face_value: "",
  offer_on: "",
  authorised_capital: "",
  board_meeting_id: "",
  general_meeting_id: "",
});

const TRANSFER_TONE: Record<string, string> = {
  draft: "bg-gray-100 text-gray-600",
  board_approved: "bg-amber-100 text-amber-800",
  issued_posted: "bg-green-100 text-green-800",
  reverted: "bg-red-100 text-red-700",
};

const CERT_TONE: Record<string, string> = {
  issued: "bg-green-100 text-green-800",
  cancelled: "bg-gray-200 text-gray-600",
  surrendered: "bg-gray-200 text-gray-600",
};

const EVENT_TONE: Record<string, string> = {
  draft: "bg-gray-100 text-gray-600",
  approved: "bg-blue-100 text-blue-800",
  allotted: "bg-green-100 text-green-800",
  cancelled: "bg-red-100 text-red-700",
};

const EVENT_LABELS: Record<CapitalEventType, string> = {
  right_issue: "Right issue",
  private_placement: "Private placement",
  preferential_allotment: "Preferential allotment",
  esop_grant: "ESOP grant",
  esop_exercise: "ESOP exercise",
  bonus_issue: "Bonus issue",
  buyback: "Buyback",
  dividend: "Dividend",
  capital_increase: "Increase of authorised capital",
};

// The plain-English gloss on `source`. The point of showing it at all is that a
// number backed by the ledger and a number typed in by hand deserve different trust.
const SOURCE_NOTE: Record<string, string> = {
  ledger: "Backed by the share ledger in this company's books",
  register: "From the certificate register — this client's books are kept elsewhere",
  opening: "Declared opening holdings; no certificates issued yet",
  members: "From the register of members: shares are held in demat",
};

const num = (v: string | null | undefined): string =>
  v === null || v === undefined || v === "" ? "—" : Number(v).toLocaleString("en-IN");

// An exercise is recorded from the grant it arises under (the server refuses to open
// one by hand), so it is deliberately not offered when opening a new offer.
const creatableEventTypes = computed(() =>
  Object.fromEntries(
    Object.entries(EVENT_LABELS).filter(([key]) => key !== "esop_exercise"),
  ) as Record<string, string>,
);

const heldMembers = computed(() => members.value.filter((m) => !m.ceased_on));

// The resolution behind an offer: approving needs one, and the general meeting's date is what
// MGT-14 for a special resolution counts from (s.117(1)).
const meetingLabel = (m: Meeting): string =>
  `${m.meeting_type.toUpperCase()}${m.title ? ` · ${m.title}` : ""} · ${(m.held_at ?? m.scheduled_at).slice(0, 10)}` +
  (m.held_at ? "" : ` (${m.status})`);
const boardMeetings = computed(() =>
  meetings.value.filter((m) => ["board", "committee"].includes(m.meeting_type) && m.status !== "cancelled"),
);
const generalMeetings = computed(() =>
  meetings.value.filter((m) => ["agm", "egm"].includes(m.meeting_type) && m.status !== "cancelled"),
);
const SPECIAL_RESOLUTION_EVENTS = ["preferential_allotment", "private_placement", "esop_grant", "buyback"];

function fail(e: unknown): void {
  error.value = (e as { response?: { data?: ErrorEnvelope } }).response?.data ?? (e as ErrorEnvelope);
}

async function load(): Promise<void> {
  if (!store.entityId) return;
  loading.value = true;
  error.value = null;
  const params = { entity_id: store.entityId, page_size: 200 };
  try {
    const [ct, cert, tr, ev, mem, mt] = await Promise.all([
      api.get<CapTable>("/secretarial/capital/cap-table", { params: { entity_id: store.entityId } }),
      api.get<ListResponse<ShareCertificate>>("/secretarial/capital/certificates", {
        params: { ...params, status: certFilter.value || undefined },
      }),
      api.get<ListResponse<ShareTransfer>>("/secretarial/capital/transfers", { params }),
      api.get<ListResponse<CapitalEvent>>("/secretarial/capital/events", { params }),
      api.get<ListResponse<MemberRow>>("/secretarial/registers/members", { params }),
      api.get<ListResponse<Meeting>>("/secretarial/meetings", { params }),
    ]);
    capTable.value = ct.data;
    try {
      dematScope.value = (
        await api.get<{ scope: { regime: string; status: string } }>(`/secretarial/entities/${store.entityId}/demat`)
      ).data.scope;
    } catch {
      dematScope.value = null;
    }
    certificates.value = cert.data.items;
    transfers.value = tr.data.items;
    events.value = ev.data.items;
    members.value = mem.data.items;
    meetings.value = mt.data.items;
  } catch (e) {
    fail(e);
  } finally {
    loading.value = false;
  }
}

async function reloadCertificates(): Promise<void> {
  if (!store.entityId) return;
  try {
    certificates.value = (
      await api.get<ListResponse<ShareCertificate>>("/secretarial/capital/certificates", {
        params: { entity_id: store.entityId, status: certFilter.value || undefined, page_size: 200 },
      })
    ).data.items;
  } catch (e) {
    fail(e);
  }
}

async function act(key: string, fn: () => Promise<void>): Promise<void> {
  busy.value = key;
  error.value = null;
  notice.value = "";
  try {
    await fn();
    await load();
  } catch (e) {
    fail(e);
  } finally {
    busy.value = "";
  }
}

function issueCertificate(): Promise<void> {
  return act("issue", async () => {
    await api.post("/secretarial/capital/certificates", {
      entity_id: store.entityId,
      member_id: issueForm.value.member_id || null,
      no_of_shares: issueForm.value.no_of_shares,
      share_class: issueForm.value.share_class,
      face_value: issueForm.value.face_value || null,
      issued_on: issueForm.value.issued_on || null,
    });
    showIssue.value = false;
    issueForm.value = { member_id: "", no_of_shares: "", share_class: "Equity", face_value: "", issued_on: "" };
    notice.value = "Certificate issued; distinctive numbers allocated from the register.";
  });
}

function cancelCertificate(cert: ShareCertificate): Promise<void> {
  const reason = window.prompt(
    `Why is certificate ${cert.certificate_no} being cancelled? This is recorded permanently.`,
  );
  if (!reason) return Promise.resolve();
  return act(`cancel-${cert.id}`, async () => {
    await api.post(`/secretarial/capital/certificates/${cert.id}/cancel`, { reason });
    notice.value = `Certificate ${cert.certificate_no} cancelled and reissued over the same distinctive numbers.`;
  });
}

function dematerialiseCertificate(cert: ShareCertificate): Promise<void> {
  const reference = window.prompt(
    `Certificate ${cert.certificate_no} (${num(cert.no_of_shares)} shares, ${cert.holder_name}) has been ` +
      "dematerialised: it will be cancelled and the shares credited to the holder's demat holding.\n\n" +
      "Demat request number (DRN) or the RTA's reference, if you have one:",
    "",
  );
  if (reference === null) return Promise.resolve();
  return act(`demat-${cert.id}`, async () => {
    await api.post(`/secretarial/capital/certificates/${cert.id}/dematerialise`, {
      reference: reference.trim() || null,
    });
    notice.value = `Certificate ${cert.certificate_no} cancelled as dematerialised; ${cert.holder_name}'s demat holding is credited.`;
  });
}

function splitCertificate(cert: ShareCertificate): Promise<void> {
  const total = Number(cert.no_of_shares);
  const answer = window.prompt(
    `Certificate ${cert.certificate_no} covers ${num(cert.no_of_shares)} shares ` +
      `(${cert.distinctive_from}–${cert.distinctive_to}).

` +
      "How many should be split off into their own certificate? The rest stay on a second one.",
  );
  if (!answer) return Promise.resolve();
  const shares = Number(answer.replace(/,/g, ""));
  if (!Number.isFinite(shares) || shares <= 0 || shares >= total) {
    error.value = {
      detail: `Enter a number between 1 and ${total - 1}. Splitting off all of it would leave nothing behind.`,
      code: "ERR_VALIDATION",
      field: "no_of_shares",
    };
    return Promise.resolve();
  }
  return act(`split-${cert.id}`, async () => {
    const resp = await api.post<{
      split_off: ShareCertificate;
      remainder: ShareCertificate;
    }>(`/secretarial/capital/certificates/${cert.id}/split`, {
      no_of_shares: String(shares),
      reason: `Split to transfer ${shares} of ${total} shares`,
    });
    const a = resp.data.split_off;
    const b = resp.data.remainder;
    notice.value =
      `Split into certificate ${a.certificate_no} (${a.distinctive_from}–${a.distinctive_to}) and ` +
      `${b.certificate_no} (${b.distinctive_from}–${b.distinctive_to}). No distinctive numbers were ` +
      "drawn or returned — the shares have not moved, only the paper.";
  });
}

function exerciseOptions(grant: CapitalEvent): Promise<void> {
  const who = window.prompt(`Who is exercising options under ${grant.title}?`);
  if (!who) return Promise.resolve();
  const answer = window.prompt(
    `How many options is ${who} exercising? The price is the grant's` +
      `${grant.price_per_share ? ` (${num(grant.price_per_share)} a share)` : ""}.`,
  );
  if (!answer) return Promise.resolve();
  const shares = Number(answer.replace(/,/g, ""));
  if (!Number.isFinite(shares) || shares <= 0) {
    error.value = { detail: "Enter a number of shares.", code: "ERR_VALIDATION", field: "shares" };
    return Promise.resolve();
  }
  // The exercise moves the holder's shares on the register only if it names them there. Take the
  // member whose name is exactly the one typed, when there is exactly one.
  const same = heldMembers.value.filter((m) => m.member_name.trim().toLowerCase() === who.trim().toLowerCase());
  const exercise: Record<string, string> = { name: who, shares: String(shares) };
  if (same.length === 1) exercise.member_id = same[0].id;
  return act(`exercise-${grant.id}`, async () => {
    const resp = await api.post<{ certificates: ShareCertificate[]; not_on_register?: string[] }>(
      `/secretarial/capital/events/${grant.id}/exercise`,
      {
        exercised_on: new Date().toISOString().slice(0, 10),
        exercises: [exercise],
      },
    );
    notice.value =
      resp.data.certificates.length === 0 && dematInForce.value
        ? `${who} exercised ${num(String(shares))} options. The shares are issued in demat ` +
          `(${dematRule.value}), so no certificate is cut; PAS-3 now falls due — see Filings.`
        : `${who} exercised ${num(String(shares))} options. ${resp.data.certificates.length} ` +
          "certificate(s) issued, and PAS-3 now falls due — see Filings.";
    if (resp.data.not_on_register?.length) {
      notice.value += ` ${who} is not on the register of members yet: add them under Members with these shares.`;
    }
  });
}

function lodgeTransfer(): Promise<void> {
  return act("transfer", async () => {
    await api.post("/secretarial/capital/transfers", {
      entity_id: store.entityId,
      transferor_member_id: transferForm.value.transferor_member_id || null,
      transferee_member_id: transferForm.value.transferee_member_id || null,
      no_of_shares: transferForm.value.no_of_shares,
      consideration: transferForm.value.consideration || 0,
      stamp_duty: transferForm.value.stamp_duty || null,
      executed_on: transferForm.value.executed_on,
      depository_ref: transferForm.value.depository_ref || null,
    });
    showTransfer.value = false;
    transferForm.value = {
      transferor_member_id: "",
      transferee_member_id: "",
      no_of_shares: "",
      consideration: "",
      stamp_duty: "",
      executed_on: "",
      depository_ref: "",
    };
  });
}

function approveTransfer(t: ShareTransfer): Promise<void> {
  const held = meetings.value.filter((m) => !["draft", "scheduled", "circulated", "cancelled"].includes(m.status));
  if (!held.length) {
    error.value = {
      detail:
        "No held meeting to approve this against. A transfer cannot be approved by a meeting that has not happened — hold the board meeting first.",
    } as ErrorEnvelope;
    return Promise.resolve();
  }
  return act(`approve-${t.id}`, async () => {
    await api.post(`/secretarial/capital/transfers/${t.id}/approve`, {
      board_meeting_id: held[0].id,
    });
  });
}

function postTransfer(t: ShareTransfer): Promise<void> {
  if (t.mode === "demat") {
    return act(`post-${t.id}`, async () => {
      await api.post(`/secretarial/capital/transfers/${t.id}/post`, {});
      notice.value =
        `Shares moved between demat accounts and the register of members updated. ` +
        "No certificate is cancelled or issued for a transfer in demat.";
    });
  }
  // Offer the transferor's own live certificate of the right size — the normal case,
  // and the one that makes the distinctive numbers travel with the shares.
  const candidate = certificates.value.find(
    (c) =>
      c.status === "issued" &&
      c.member_id === t.transferor_member_id &&
      Number(c.no_of_shares) === Number(t.no_of_shares),
  );
  return act(`post-${t.id}`, async () => {
    await api.post(`/secretarial/capital/transfers/${t.id}/post`, {
      surrender_certificate_id: candidate?.id ?? null,
    });
    notice.value = candidate
      ? `Shares moved. Certificate ${candidate.certificate_no} cancelled, replacement issued over the same numbers.`
      : "Shares moved and a fresh certificate issued.";
  });
}

function revertTransfer(t: ShareTransfer): Promise<void> {
  const reason = window.prompt(
    `Why is ${t.instrument_label} being reverted? The reason is stored permanently and shown on the register.`,
  );
  if (!reason) return Promise.resolve();
  return act(`revert-${t.id}`, async () => {
    await api.post(`/secretarial/capital/transfers/${t.id}/revert`, { reason });
  });
}

function createEvent(): Promise<void> {
  return act("event", async () => {
    await api.post("/secretarial/capital/events", {
      entity_id: store.entityId,
      event_type: eventForm.value.event_type,
      title: eventForm.value.title,
      shares_offered: eventForm.value.shares_offered || null,
      price_per_share: eventForm.value.price_per_share || null,
      face_value: eventForm.value.face_value || null,
      offer_on: eventForm.value.offer_on || null,
      authorised_capital: eventForm.value.authorised_capital || null,
      board_meeting_id: eventForm.value.board_meeting_id || null,
      general_meeting_id: eventForm.value.general_meeting_id || null,
      share_class: "Equity",
    });
    showEvent.value = false;
    eventForm.value = {
      event_type: "right_issue",
      title: "",
      shares_offered: "",
      price_per_share: "",
      face_value: "",
      offer_on: "",
      authorised_capital: "",
      board_meeting_id: "",
      general_meeting_id: "",
    };
  });
}

function approveEvent(e: CapitalEvent): Promise<void> {
  return act(`approve-event-${e.id}`, async () => {
    await api.post(`/secretarial/capital/events/${e.id}/approve`);
  });
}

function allotEvent(e: CapitalEvent): Promise<void> {
  return act(`allot-${e.id}`, async () => {
    const resp = await api.post<{ certificates: ShareCertificate[]; not_on_register?: string[] }>(
      `/secretarial/capital/events/${e.id}/allot`,
      { allotted_on: new Date().toISOString().slice(0, 10) },
    );
    const missing = resp.data.not_on_register ?? [];
    notice.value =
      e.event_type === "buyback"
        ? "Buy-back completed. The shares bought back are off the register of members."
        : resp.data.certificates.length === 0 && dematInForce.value
          ? `Allotted in demat (${dematRule.value}): no certificate is cut, and each allottee's demat holding on the register of members is credited.`
          : `Allotted. ${resp.data.certificates.length} certificate(s) issued and the register of members updated.`;
    if (missing.length) {
      notice.value += ` Not on the register of members yet, so their holding was not updated: ${missing.join(", ")}. Add them under Members.`;
    }
  });
}

// The check's own inputs and error. Errors used to go to the banner at the top of the
// page, which is off-screen when you are down at this panel, so a refused check (no
// permission, no company picked) looked like a button that did nothing.
const divFy = ref("");
const divProposed = ref("");
const divError = ref("");

async function runDividendCheck(): Promise<void> {
  divError.value = "";
  if (!store.entityId) {
    divError.value = "Pick a company under Working on (top left) first.";
    return;
  }
  const proposed = divProposed.value.replace(/,/g, "").trim();
  if (proposed && !(Number(proposed) > 0)) {
    divError.value = "Enter the proposed dividend as an amount in rupees, for example 500000.";
    return;
  }
  busy.value = "dividend";
  try {
    dividend.value = (
      await api.get<DividendCheck>("/secretarial/capital/dividend-check", {
        params: {
          entity_id: store.entityId,
          fy: divFy.value.trim() || undefined,
          proposed: proposed || undefined,
        },
      })
    ).data;
  } catch (e) {
    dividend.value = null;
    const env = (e as { response?: { data?: ErrorEnvelope } }).response?.data;
    divError.value = env?.detail ?? "The check could not be run.";
  } finally {
    busy.value = "";
  }
}

const posFy = ref(defaultPosFy());
const position = ref<{
  period_end: string; closing_shares: string; opening_shares: string; allotted_in_year: string;
  bought_back_in_year: string; events: { title: string; date: string; shares: string }[]; warnings: string[];
} | null>(null);

function defaultPosFy(): string {
  const now = new Date();
  const start = now.getMonth() >= 3 ? now.getFullYear() - 1 : now.getFullYear() - 2; // the year just closed
  return `${start}-${String(start + 1).slice(-2)}`;
}

async function loadPosition(): Promise<void> {
  if (!store.entityId) return;
  try {
    position.value = (
      await api.get("/secretarial/capital/position", { params: { entity_id: store.entityId, fy: posFy.value } })
    ).data;
  } catch (e) {
    fail(e);
  }
}

watch(() => store.entityId, load);
watch(certFilter, reloadCertificates);
store.load().then(load);
</script>

<template>
  <div>
    <div class="mb-4">
      <h1 class="text-xl font-semibold text-gray-900">Share capital</h1>
      <p class="max-w-3xl text-sm text-gray-500">
        The cap table, the certificates behind it, the instruments that moved the shares, and the
        offers that are about to change it.
      </p>
    </div>

    <p v-if="error" class="mb-3 rounded border border-red-200 bg-red-50 p-3 text-sm text-red-700">
      {{ error.detail }}
    </p>
    <p v-if="notice" class="mb-3 rounded border border-green-200 bg-green-50 p-3 text-sm text-green-800">
      {{ notice }}
    </p>

    <section class="mb-4 rounded-lg border border-gray-200 bg-white p-3 text-sm shadow-sm">
      <div class="flex flex-wrap items-end gap-2">
        <div>
          <label class="block text-xs text-gray-500">Position at the close of financial year</label>
          <input v-model="posFy" class="w-28 rounded border border-gray-300 px-2 py-1.5 text-sm" />
        </div>
        <button class="rounded bg-gray-800 px-3 py-1.5 text-sm text-white hover:bg-gray-700" @click="loadPosition">Show</button>
        <p class="pb-1.5 text-xs text-gray-500">The figure MGT-7 reports: shares in issue on the last day of the year.</p>
      </div>
      <div v-if="position" class="mt-2">
        <p>
          <strong>{{ Number(position.closing_shares).toLocaleString("en-IN") }}</strong> shares at
          {{ position.period_end }}; {{ Number(position.opening_shares).toLocaleString("en-IN") }} at the start;
          {{ Number(position.allotted_in_year).toLocaleString("en-IN") }} allotted
          <span v-if="Number(position.bought_back_in_year)">, {{ Number(position.bought_back_in_year).toLocaleString("en-IN") }} bought back</span>
          during the year.
        </p>
        <ul v-if="position.events.length" class="ml-4 list-disc text-xs text-gray-600">
          <li v-for="e in position.events" :key="e.title + e.date">{{ e.date }} — {{ e.title }} ({{ Number(e.shares).toLocaleString("en-IN") }})</li>
        </ul>
        <p v-for="w in position.warnings" :key="w" class="mt-1 text-xs text-amber-700">{{ w }}</p>
      </div>
    </section>

    <nav class="mb-4 flex gap-1 border-b border-gray-200 text-sm">
      <button
        v-for="t in (['cap-table', 'certificates', 'transfers', 'events'] as Tab[])"
        :key="t"
        class="-mb-px border-b-2 px-3 py-2 capitalize"
        :class="tab === t ? 'border-gray-900 font-medium text-gray-900' : 'border-transparent text-gray-500 hover:text-gray-700'"
        @click="tab = t"
      >
        {{ t.replace("-", " ") }}
      </button>
    </nav>

    <p v-if="loading" class="text-sm text-gray-500">Loading…</p>

    <!-- Cap table ------------------------------------------------------------- -->
    <section v-else-if="tab === 'cap-table'">
      <div v-if="capTable" class="mb-3 rounded border border-blue-200 bg-blue-50 p-3 text-xs text-blue-900">
        <strong>{{ SOURCE_NOTE[capTable.source] }}.</strong>
        <span v-if="capTable.unissued_from">
          Next unissued distinctive number: {{ capTable.unissued_from }}.
        </span>
        <p v-for="(n, i) in capTable.notes" :key="i" class="mt-1">{{ n }}</p>
      </div>

      <div class="overflow-x-auto rounded-lg border border-gray-200 bg-white shadow-sm">
        <table class="min-w-full divide-y divide-gray-200 text-sm">
          <thead class="bg-gray-50 text-left text-xs uppercase tracking-wide text-gray-500">
            <tr>
              <th class="px-3 py-2">Holder</th>
              <th class="px-3 py-2">Folio</th>
              <th class="px-3 py-2">Class</th>
              <th class="px-3 py-2 text-right">Shares</th>
              <th v-if="capTable?.source === 'members'" class="px-3 py-2 text-right">In demat</th>
              <th class="px-3 py-2 text-right">%</th>
              <th class="px-3 py-2">Distinctive numbers</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-gray-100">
            <tr v-for="(r, i) in capTable?.rows ?? []" :key="i" class="hover:bg-gray-50">
              <td class="px-3 py-2 font-medium text-gray-900">{{ r.holder_name }}</td>
              <td class="px-3 py-2 text-xs text-gray-500">{{ r.folio_no || "—" }}</td>
              <td class="px-3 py-2 text-xs text-gray-500">{{ r.share_class }}</td>
              <td class="px-3 py-2 text-right font-mono">{{ num(r.shares) }}</td>
              <td v-if="capTable?.source === 'members'" class="px-3 py-2 text-right font-mono text-gray-600">
                {{ r.demat_shares == null ? "not recorded" : num(r.demat_shares) }}
              </td>
              <td class="px-3 py-2 text-right text-xs text-gray-600">{{ r.pct ?? "—" }}</td>
              <td class="px-3 py-2 font-mono text-xs text-gray-500">
                {{ r.distinctive_ranges.join(", ") || "—" }}
              </td>
            </tr>
            <tr v-if="!capTable?.rows.length">
              <td :colspan="capTable?.source === 'members' ? 7 : 6" class="px-3 py-8 text-center text-sm text-gray-400">
                No holdings recorded yet.
              </td>
            </tr>
          </tbody>
          <tfoot v-if="capTable?.rows.length" class="bg-gray-50 text-sm font-medium">
            <tr>
              <td class="px-3 py-2" colspan="3">Total issued</td>
              <td class="px-3 py-2 text-right font-mono">{{ num(capTable.total_shares) }}</td>
              <td :colspan="capTable.source === 'members' ? 3 : 2"></td>
            </tr>
          </tfoot>
        </table>
      </div>

      <div class="mt-5 rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
        <div class="flex items-start justify-between gap-3">
          <div>
            <h2 class="text-sm font-semibold text-gray-900">Dividend — distributable profit (s.123)</h2>
            <p class="text-xs text-gray-500">
              Profit for the year plus accumulated profits, less accumulated losses.
            </p>
          </div>
        </div>

        <div class="mt-3 flex flex-wrap items-end gap-2">
          <div>
            <label class="block text-xs text-gray-500">Financial year</label>
            <input v-model="divFy" placeholder="current" class="w-28 rounded border border-gray-300 px-2 py-1.5 text-sm" />
          </div>
          <div>
            <label class="block text-xs text-gray-500">Proposed dividend (₹)</label>
            <input
              v-model="divProposed"
              inputmode="decimal"
              placeholder="e.g. 500000"
              class="w-40 rounded border border-gray-300 px-2 py-1.5 text-sm"
              @keyup.enter="runDividendCheck"
            />
          </div>
          <button
            class="rounded border border-gray-300 px-3 py-1.5 text-sm hover:bg-gray-50 disabled:opacity-50"
            :disabled="busy === 'dividend'"
            @click="runDividendCheck"
          >
            {{ busy === "dividend" ? "Checking…" : "Run the check" }}
          </button>
        </div>
        <p v-if="divError" class="mt-2 rounded border border-red-200 bg-red-50 p-2 text-xs text-red-700">{{ divError }}</p>

        <div v-if="dividend" class="mt-3 text-sm">
          <p class="mb-2 text-xs text-gray-500">Financial year {{ dividend.fy }} · figures from {{ dividend.source }}</p>
          <div class="flex flex-wrap gap-4">
            <div><span class="text-xs text-gray-500">Profit for the year</span><br />{{ num(dividend.current_profit) }}</div>
            <div><span class="text-xs text-gray-500">Accumulated profits</span><br />{{ num(dividend.accumulated_profit) }}</div>
            <div><span class="text-xs text-gray-500">Distributable</span><br /><strong>{{ num(dividend.distributable) }}</strong></div>
            <div v-if="dividend.proposed"><span class="text-xs text-gray-500">Proposed</span><br />{{ num(dividend.proposed) }}</div>
            <div>
              <span class="text-xs text-gray-500">Verdict</span><br />
              <span
                class="rounded px-1.5 py-0.5 text-xs"
                :class="{
                  'bg-green-100 text-green-800': dividend.verdict === 'ok',
                  'bg-red-100 text-red-700': dividend.verdict === 'exceeded',
                  'bg-amber-100 text-amber-800': dividend.verdict === 'unknown',
                }"
              >{{ dividend.verdict }}</span>
            </div>
          </div>
          <ul class="mt-2 space-y-0.5">
            <li v-for="(r, i) in dividend.reasons" :key="i" class="text-xs text-gray-600">• {{ r }}</li>
          </ul>
        </div>
      </div>
    </section>

    <!-- Certificates ---------------------------------------------------------- -->
    <section v-else-if="tab === 'certificates'">
      <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
        <select v-model="certFilter" class="rounded border border-gray-300 px-2 py-1 text-sm">
          <option value="issued">Live certificates</option>
          <option value="cancelled">Cancelled</option>
          <option value="">All</option>
        </select>
        <button
          class="rounded bg-gray-900 px-3 py-2 text-sm font-medium text-white hover:bg-gray-800"
          @click="showIssue = !showIssue"
        >
          {{ showIssue ? "Cancel" : "Issue a certificate" }}
        </button>
      </div>

      <form
        v-if="showIssue"
        class="mb-4 grid gap-3 rounded-lg border border-gray-200 bg-white p-4 shadow-sm sm:grid-cols-2 lg:grid-cols-6"
        @submit.prevent="issueCertificate"
      >
        <label class="text-xs text-gray-500">
          Member
          <select v-model="issueForm.member_id" required class="mt-1 w-full rounded border border-gray-300 px-2 py-1.5 text-sm">
            <option value="">Choose…</option>
            <option v-for="m in heldMembers" :key="m.id" :value="m.id">
              {{ m.member_name }} ({{ m.folio_no }})
            </option>
          </select>
        </label>
        <label class="text-xs text-gray-500">
          Shares
          <input v-model="issueForm.no_of_shares" required type="number" min="1" class="mt-1 w-full rounded border border-gray-300 px-2 py-1.5 text-sm" />
        </label>
        <label class="text-xs text-gray-500">
          Class
          <input v-model="issueForm.share_class" class="mt-1 w-full rounded border border-gray-300 px-2 py-1.5 text-sm" />
        </label>
        <label class="text-xs text-gray-500">
          Face value
          <input v-model="issueForm.face_value" type="number" step="0.01" class="mt-1 w-full rounded border border-gray-300 px-2 py-1.5 text-sm" />
        </label>
        <label class="text-xs text-gray-500">
          Issued on
          <input
            v-model="issueForm.issued_on"
            :required="dematInForce"
            type="date"
            class="mt-1 w-full rounded border border-gray-300 px-2 py-1.5 text-sm"
          />
        </label>
        <div class="flex items-end">
          <button class="w-full rounded bg-gray-900 px-3 py-2 text-sm text-white hover:bg-gray-800 disabled:opacity-50" :disabled="busy !== ''">
            Issue
          </button>
        </div>
        <p class="col-span-full text-xs text-gray-500">
          Distinctive numbers are allocated by the server from a locked counter — two certificates
          claiming the same numbers would mean two people hold paper for the same shares.
        </p>
        <p v-if="dematInForce" class="col-span-full text-xs text-amber-700">
          {{ dematRule }} is in force, so this company issues shares only in demat and no new
          certificate can be issued. Use this only to record a certificate issued before the rule
          applied, with its date. A lost or defaced certificate is replaced with Cancel &amp; reissue.
        </p>
      </form>

      <div class="overflow-x-auto rounded-lg border border-gray-200 bg-white shadow-sm">
        <table class="min-w-full divide-y divide-gray-200 text-sm">
          <thead class="bg-gray-50 text-left text-xs uppercase tracking-wide text-gray-500">
            <tr>
              <th class="px-3 py-2">No.</th>
              <th class="px-3 py-2">Holder</th>
              <th class="px-3 py-2 text-right">Shares</th>
              <th class="px-3 py-2">Distinctive</th>
              <th class="px-3 py-2">Type</th>
              <th class="px-3 py-2">Issued</th>
              <th class="px-3 py-2">State</th>
              <th class="px-3 py-2"></th>
            </tr>
          </thead>
          <tbody class="divide-y divide-gray-100">
            <tr v-for="c in certificates" :key="c.id" class="hover:bg-gray-50">
              <td class="px-3 py-2 font-mono text-xs">{{ c.certificate_no }}</td>
              <td class="px-3 py-2 font-medium text-gray-900">
                {{ c.holder_name }}
                <span v-if="c.folio_no" class="text-xs text-gray-400">· {{ c.folio_no }}</span>
              </td>
              <td class="px-3 py-2 text-right font-mono">{{ num(c.no_of_shares) }}</td>
              <td class="px-3 py-2 font-mono text-xs text-gray-600">
                {{ c.distinctive_from }}–{{ c.distinctive_to }}
              </td>
              <td class="px-3 py-2 text-xs text-gray-500">{{ c.issue_type }}</td>
              <td class="whitespace-nowrap px-3 py-2 text-xs text-gray-500">{{ c.issued_on || "deferred" }}</td>
              <td class="px-3 py-2">
                <span class="rounded px-1.5 py-0.5 text-xs" :class="CERT_TONE[c.status]">{{ c.status }}</span>
                <p v-if="c.cancelled_reason" class="mt-0.5 max-w-xs text-xs text-gray-400">
                  {{ c.cancelled_reason }}
                </p>
              </td>
              <td class="px-3 py-2 text-right">
                <button
                  v-if="c.status === 'issued'"
                  class="text-xs text-red-600 hover:underline disabled:opacity-50"
                  :disabled="busy !== ''"
                  @click="cancelCertificate(c)"
                >
                  Cancel &amp; reissue
                </button>
                <button
                  v-if="c.status === 'issued' && c.member_id && dematScope && dematScope.status !== 'not_applicable'"
                  class="ml-3 text-xs text-blue-600 hover:underline disabled:opacity-50"
                  :disabled="busy !== ''"
                  title="The depository has confirmed the demat request: cancel this certificate and credit the shares to the holder's demat holding"
                  @click="dematerialiseCertificate(c)"
                >
                  Dematerialised
                </button>
                <button
                  v-if="c.status === 'issued' && Number(c.no_of_shares) > 1"
                  class="ml-3 text-xs text-blue-600 hover:underline disabled:opacity-50"
                  :disabled="busy !== ''"
                  title="Divide this certificate so part of the holding can be transferred"
                  @click="splitCertificate(c)"
                >
                  Split
                </button>
              </td>
            </tr>
            <tr v-if="!certificates.length">
              <td colspan="8" class="px-3 py-8 text-center text-sm text-gray-400">
                No certificates in this view.
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- Transfers ------------------------------------------------------------- -->
    <section v-else-if="tab === 'transfers'">
      <div class="mb-3 flex justify-end">
        <button
          class="rounded bg-gray-900 px-3 py-2 text-sm font-medium text-white hover:bg-gray-800"
          @click="showTransfer = !showTransfer"
        >
          {{ showTransfer ? "Cancel" : dematInForce ? "Record a transfer in demat" : "Lodge an SH-4" }}
        </button>
      </div>

      <form
        v-if="showTransfer"
        class="mb-4 grid gap-3 rounded-lg border border-gray-200 bg-white p-4 shadow-sm sm:grid-cols-3 lg:grid-cols-6"
        @submit.prevent="lodgeTransfer"
      >
        <label class="text-xs text-gray-500">
          Transferor
          <select v-model="transferForm.transferor_member_id" required class="mt-1 w-full rounded border border-gray-300 px-2 py-1.5 text-sm">
            <option value="">Choose…</option>
            <option v-for="m in heldMembers" :key="m.id" :value="m.id">{{ m.member_name }}</option>
          </select>
        </label>
        <label class="text-xs text-gray-500">
          Transferee
          <select v-model="transferForm.transferee_member_id" required class="mt-1 w-full rounded border border-gray-300 px-2 py-1.5 text-sm">
            <option value="">Choose…</option>
            <option v-for="m in heldMembers" :key="m.id" :value="m.id">{{ m.member_name }}</option>
          </select>
        </label>
        <label class="text-xs text-gray-500">
          Shares
          <input v-model="transferForm.no_of_shares" required type="number" min="1" class="mt-1 w-full rounded border border-gray-300 px-2 py-1.5 text-sm" />
        </label>
        <label class="text-xs text-gray-500">
          Consideration
          <input v-model="transferForm.consideration" type="number" step="0.01" class="mt-1 w-full rounded border border-gray-300 px-2 py-1.5 text-sm" />
        </label>
        <label class="text-xs text-gray-500">
          {{ dematInForce ? "Date of transfer" : "Executed on" }}
          <input v-model="transferForm.executed_on" required type="date" class="mt-1 w-full rounded border border-gray-300 px-2 py-1.5 text-sm" />
        </label>
        <label v-if="dematInForce" class="text-xs text-gray-500">
          Depository reference
          <input
            v-model="transferForm.depository_ref"
            placeholder="DIS or transaction no."
            class="mt-1 w-full rounded border border-gray-300 px-2 py-1.5 text-sm"
          />
        </label>
        <div class="flex items-end">
          <button class="w-full rounded bg-gray-900 px-3 py-2 text-sm text-white hover:bg-gray-800 disabled:opacity-50" :disabled="busy !== ''">
            {{ dematInForce ? "Record" : "Lodge" }}
          </button>
        </div>
        <p v-if="dematInForce" class="col-span-full text-xs text-gray-500">
          {{ dematRule }} is in force, so the shares move between demat accounts through the depository:
          there is no SH-4 (s.56(1)) and no certificate to cancel or issue. Any stamp duty (0.015% of the
          consideration) is collected by the depository.
        </p>
      </form>

      <div class="overflow-x-auto rounded-lg border border-gray-200 bg-white shadow-sm">
        <table class="min-w-full divide-y divide-gray-200 text-sm">
          <thead class="bg-gray-50 text-left text-xs uppercase tracking-wide text-gray-500">
            <tr>
              <th class="px-3 py-2">Instrument</th>
              <th class="px-3 py-2">From → To</th>
              <th class="px-3 py-2 text-right">Shares</th>
              <th class="px-3 py-2">Distinctive</th>
              <th class="px-3 py-2">Executed</th>
              <th class="px-3 py-2">State</th>
              <th class="px-3 py-2 text-right">Next step</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-gray-100">
            <tr v-for="t in transfers" :key="t.id" class="hover:bg-gray-50">
              <td class="px-3 py-2 font-mono text-xs">
                {{ t.instrument_label }}
                <p v-if="t.depository_ref" class="font-sans text-gray-400">{{ t.depository_ref }}</p>
              </td>
              <td class="px-3 py-2">
                <span class="font-medium text-gray-900">{{ t.transferor_name }}</span>
                <span class="text-gray-400"> → </span>
                <span class="font-medium text-gray-900">{{ t.transferee_name }}</span>
              </td>
              <td class="px-3 py-2 text-right font-mono">{{ num(t.no_of_shares) }}</td>
              <td class="px-3 py-2 font-mono text-xs text-gray-600">
                {{ t.distinctive_from ? `${t.distinctive_from}–${t.distinctive_to}` : "—" }}
              </td>
              <td class="whitespace-nowrap px-3 py-2 text-xs text-gray-500">{{ t.executed_on }}</td>
              <td class="px-3 py-2">
                <span class="rounded px-1.5 py-0.5 text-xs" :class="TRANSFER_TONE[t.status]">{{ t.status }}</span>
                <p v-if="t.reverted_reason" class="mt-0.5 max-w-xs text-xs text-red-600">
                  {{ t.reverted_reason }}
                </p>
              </td>
              <td class="whitespace-nowrap px-3 py-2 text-right">
                <button
                  v-if="t.status === 'draft'"
                  class="text-xs text-blue-600 hover:underline disabled:opacity-50"
                  :disabled="busy !== ''"
                  @click="approveTransfer(t)"
                >
                  Board approval
                </button>
                <button
                  v-else-if="t.status === 'board_approved'"
                  class="text-xs text-blue-600 hover:underline disabled:opacity-50"
                  :disabled="busy !== ''"
                  @click="postTransfer(t)"
                >
                  Move the shares
                </button>
                <button
                  v-else-if="t.status === 'issued_posted'"
                  class="text-xs text-red-600 hover:underline disabled:opacity-50"
                  :disabled="busy !== ''"
                  @click="revertTransfer(t)"
                >
                  Revert
                </button>
                <span v-else class="text-xs text-gray-400">—</span>
              </td>
            </tr>
            <tr v-if="!transfers.length">
              <td colspan="7" class="px-3 py-8 text-center text-sm text-gray-400">
                No transfers lodged yet.
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- Capital events -------------------------------------------------------- -->
    <section v-else>
      <div class="mb-3 flex justify-end">
        <button
          class="rounded bg-gray-900 px-3 py-2 text-sm font-medium text-white hover:bg-gray-800"
          @click="showEvent = !showEvent"
        >
          {{ showEvent ? "Cancel" : "Open an offer" }}
        </button>
      </div>

      <form
        v-if="showEvent"
        class="mb-4 grid gap-3 rounded-lg border border-gray-200 bg-white p-4 shadow-sm sm:grid-cols-3 lg:grid-cols-7"
        @submit.prevent="createEvent"
      >
        <label class="text-xs text-gray-500">
          Type
          <select v-model="eventForm.event_type" class="mt-1 w-full rounded border border-gray-300 px-2 py-1.5 text-sm">
            <option v-for="(label, key) in creatableEventTypes" :key="key" :value="key">{{ label }}</option>
          </select>
        </label>
        <label class="text-xs text-gray-500 lg:col-span-2">
          Title
          <input v-model="eventForm.title" required class="mt-1 w-full rounded border border-gray-300 px-2 py-1.5 text-sm" />
        </label>
        <label class="text-xs text-gray-500">
          Shares offered
          <input v-model="eventForm.shares_offered" type="number" class="mt-1 w-full rounded border border-gray-300 px-2 py-1.5 text-sm" />
        </label>
        <label class="text-xs text-gray-500">
          Price / share
          <input v-model="eventForm.price_per_share" type="number" step="0.01" class="mt-1 w-full rounded border border-gray-300 px-2 py-1.5 text-sm" />
        </label>
        <!-- The fee estimate on every annual form needs it (Annexure, Table A): an increase records the
             new figure, an issue the authorised capital it is made within. -->
        <label class="text-xs text-gray-500">
          {{ eventForm.event_type === "capital_increase" ? "New authorised capital (Rs)" : "Authorised capital (Rs)" }}
          <input
            v-model="eventForm.authorised_capital"
            type="number"
            min="0"
            :required="eventForm.event_type === 'capital_increase'"
            class="mt-1 w-full rounded border border-gray-300 px-2 py-1.5 text-sm"
          />
        </label>
        <label class="text-xs text-gray-500 lg:col-span-2">
          Board or committee meeting
          <select v-model="eventForm.board_meeting_id" class="mt-1 w-full rounded border border-gray-300 px-2 py-1.5 text-sm">
            <option value="">None</option>
            <option v-for="m in boardMeetings" :key="m.id" :value="m.id">{{ meetingLabel(m) }}</option>
          </select>
        </label>
        <label class="text-xs text-gray-500 lg:col-span-2">
          General meeting
          <select v-model="eventForm.general_meeting_id" class="mt-1 w-full rounded border border-gray-300 px-2 py-1.5 text-sm">
            <option value="">None</option>
            <option v-for="m in generalMeetings" :key="m.id" :value="m.id">{{ meetingLabel(m) }}</option>
          </select>
        </label>
        <p v-if="SPECIAL_RESOLUTION_EVENTS.includes(eventForm.event_type)" class="text-xs text-gray-500 sm:col-span-3 lg:col-span-3">
          Rests on a special resolution of the members{{ eventForm.event_type === "buyback" ? " above ten per cent (s.68(2)(b))" : "" }}{{ eventForm.event_type === "esop_grant" ? " (a private company may pass it as ordinary, which is not filed)" : "" }}.
          Pick the general meeting that passed it: MGT-14 is prepared due thirty days from that meeting (s.117(1)) and is linked to the
          calendar row its signed minutes raise.
        </p>
        <div class="flex items-end">
          <button class="w-full rounded bg-gray-900 px-3 py-2 text-sm text-white hover:bg-gray-800 disabled:opacity-50" :disabled="busy !== ''">
            Create
          </button>
        </div>
      </form>

      <div class="space-y-3">
        <article
          v-for="e in events"
          :key="e.id"
          class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm"
        >
          <div class="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h3 class="font-medium text-gray-900">{{ e.title }}</h3>
              <p class="text-xs text-gray-500">
                {{ EVENT_LABELS[e.event_type] }}
                <span v-if="e.shares_offered"> · {{ num(e.shares_offered) }} shares offered</span>
                <span v-if="e.price_per_share"> at {{ num(e.price_per_share) }}</span>
                <span v-if="e.authorised_capital"> · authorised capital {{ num(e.authorised_capital) }}</span>
                <span v-if="e.allotted_on"> · allotted {{ e.allotted_on }}</span>
              </p>
            </div>
            <div class="flex items-center gap-2">
              <span class="rounded px-1.5 py-0.5 text-xs" :class="EVENT_TONE[e.status]">{{ e.status }}</span>
              <button
                v-if="e.status === 'draft'"
                class="text-xs text-blue-600 hover:underline disabled:opacity-50"
                :disabled="busy !== ''"
                @click="approveEvent(e)"
              >
                Approve
              </button>
              <button
                v-else-if="e.status === 'approved' && !['esop_grant', 'capital_increase'].includes(e.event_type)"
                class="text-xs text-blue-600 hover:underline disabled:opacity-50"
                :disabled="busy !== ''"
                @click="allotEvent(e)"
              >
                Allot &amp; cut certificates
              </button>
              <button
                v-if="e.event_type === 'esop_grant' && e.status !== 'draft' && e.status !== 'cancelled'"
                class="text-xs text-blue-600 hover:underline disabled:opacity-50"
                :disabled="busy !== ''"
                title="Turn granted options into shares — this is where PAS-3 falls due"
                @click="exerciseOptions(e)"
              >
                Exercise options
              </button>
            </div>
          </div>

          <ul v-if="e.allottees?.length" class="mt-2 space-y-0.5 text-xs text-gray-600">
            <li v-for="(a, i) in e.allottees" :key="i">
              • {{ (a as Record<string, string>).name }} — {{ num(String((a as Record<string, string>).shares)) }} shares
            </li>
          </ul>

          <p v-if="e.solvency_check" class="mt-2 rounded bg-gray-50 p-2 text-xs text-gray-600">
            s.123 check at approval: {{ (e.solvency_check as Record<string, string>).verdict }} —
            distributable {{ (e.solvency_check as Record<string, string>).distributable }}
          </p>
        </article>

        <p v-if="!events.length" class="rounded-lg border border-dashed border-gray-300 px-3 py-8 text-center text-sm text-gray-400">
          No capital events yet.
        </p>
      </div>
    </section>
  </div>
</template>
