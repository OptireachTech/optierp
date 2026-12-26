<script setup lang="ts">
// One meeting, end to end: the SS-1/SS-2 clock, the agenda, who turned up, the papers
// generated from that agenda, and the evidence that each director received them.
//
// It is one page rather than a wizard because a secretary works a meeting in passes —
// draft the agenda, come back, record attendance, come back — and a wizard would make
// each return trip a navigation problem.
import { computed, ref, watch } from "vue";
import { RouterLink } from "vue-router";
import { api, downloadFile, openPdf } from "@/api/client";
import type { ErrorEnvelope, ListResponse } from "@/types/core";
import type {
  AgendaDissent,
  AgendaInterest,
  AgendaItem,
  AgendaVotes,
  Appointment,
  Attendance,
  CirculationComment,
  CirculationRecipient,
  LibraryEntry,
  LibraryListing,
  Meeting,
  SecretarialDocument,
} from "@/types/secretarial";

const props = defineProps<{ id: string }>();

const meeting = ref<Meeting | null>(null);
const panel = ref<Record<string, any> | null>(null);
const agenda = ref<AgendaItem[]>([]);
const attendance = ref<Attendance[]>([]);
const appointments = ref<Appointment[]>([]);
const documents = ref<SecretarialDocument[]>([]);
const circulationId = ref<string | null>(null);
const draftId = ref<string | null>(null);
const draftComments = ref<CirculationComment[]>([]);
const recipients = ref<CirculationRecipient[]>([]);

const loading = ref(true);
const error = ref<ErrorEnvelope | null>(null);
const busy = ref("");

// Draft rows the user is editing; only written back when they press Save. Every field the server
// keeps is carried, because saving replaces the whole agenda: a field left out here is lost.
interface DraftRow {
  title: string;
  body: string;
  resolution_text: string;
  resolution_kind: string;
  business: string;
  explanatory_statement: string;
  source: string;
  pack_code: string | null;
  circular_id: string | null;
  is_passed: boolean | null;
  outcome: string;
  interests: AgendaInterest[];
  dissents: AgendaDissent[];
  votes: AgendaVotes | null;
}
const draftAgenda = ref<DraftRow[]>([]);
const VOTING_METHODS: { value: AgendaVotes["method"]; label: string }[] = [
  { value: "show_of_hands", label: "Show of hands" },
  { value: "poll", label: "Poll" },
  { value: "e_voting", label: "Remote e-voting" },
  { value: "e_voting_and_poll", label: "E-voting and voting at the meeting" },
  { value: "postal_ballot", label: "Postal ballot" },
];

function toggleVotes(row: DraftRow): void {
  row.votes = row.votes ? null : { method: "show_of_hands", votes_for: 0, votes_against: 0, invalid: 0 };
}

// The papers a general meeting's template (version 3) adds to the notice, minutes and attendance.
const PAPERS: { value: string; label: string }[] = [
  { value: "proxy_form", label: "Proxy form (MGT-11)" },
  { value: "attendance_slip", label: "Attendance slip" },
  { value: "route_map", label: "Route map" },
  { value: "evoting_notes", label: "E-voting notes (r.20)" },
  { value: "vc_notes", label: "Video-conference notes" },
  { value: "scrutinizer_report", label: "Scrutinizer's report" },
  { value: "voting_results", label: "Voting results" },
];
const PAPER_FIELDS: { key: string; label: string }[] = [
  { key: "landmark", label: "Prominent landmark near the venue" },
  { key: "evoting_agency", label: "E-voting agency and website" },
  { key: "evoting_start", label: "E-voting opens on" },
  { key: "cutoff_date", label: "Cut-off date (not earlier than 7 days before)" },
  { key: "scrutinizer_name", label: "Scrutinizer" },
  { key: "mca_circular", label: "MCA circular permitting a VC meeting" },
];
const paperPick = ref<string[]>(["proxy_form", "attendance_slip", "route_map"]);
const paperValues = ref<Record<string, string>>({});
// Board and committee minutes name interested and dissenting directors; a general meeting's do not.
const isBoardLike = computed(() => ["board", "committee"].includes(meeting.value?.meeting_type ?? ""));
const OUTCOMES: { value: string; label: string; resolution: boolean }[] = [
  { value: "passed", label: "Passed", resolution: true },
  { value: "not_passed", label: "Not passed", resolution: true },
  { value: "noted", label: "Noted", resolution: false },
  { value: "deferred", label: "Deferred", resolution: false },
  { value: "withdrawn", label: "Withdrawn", resolution: false },
];

function interestOf(row: DraftRow, personId: string): AgendaInterest | undefined {
  return row.interests.find((r) => r.person_id === personId);
}

function toggleInterest(row: DraftRow, personId: string): void {
  if (interestOf(row, personId)) {
    row.interests = row.interests.filter((r) => r.person_id !== personId);
  } else {
    // A director who withdrew takes no part in the vote, so cannot also dissent.
    row.dissents = row.dissents.filter((d) => d.person_id !== personId);
    row.interests.push({ person_id: personId, withdrew: true, nature: "" });
  }
}

function voteOf(row: DraftRow, personId: string): string {
  return row.dissents.find((d) => d.person_id === personId)?.kind ?? "";
}

function setVote(row: DraftRow, personId: string, kind: string): void {
  row.dissents = row.dissents.filter((d) => d.person_id !== personId);
  if (kind === "dissent" || kind === "abstain") row.dissents.push({ person_id: personId, kind });
}

function itemCheck(seq: number): { warnings: string[]; quorum_met: boolean } | undefined {
  return (panel.value?.items ?? []).find((i: { seq: number }) => i.seq === seq);
}
// A hand-typed board item that reads as a s.179(3) or Rule 8 matter: kept to a meeting, and MGT-14 unless private.
function powerCheck(seq: number): { note: string; mgt14: string | null } | undefined {
  return (panel.value?.board_powers ?? []).find((i: { seq: number }) => i.seq === seq);
}
const isGeneral = computed(() => ["agm", "egm"].includes(meeting.value?.meeting_type ?? ""));
const isHeld = computed(() => ["held", "minutes_draft"].includes(meeting.value?.status ?? ""));
const draftAttendance = ref<Record<string, { status: string; is_chairperson: boolean }>>({});

const FLOW = ["draft", "scheduled", "circulated", "held", "minutes_draft", "minutes_signed", "closed"];

const STATUS_TONE: Record<string, string> = {
  draft: "bg-gray-100 text-gray-600",
  scheduled: "bg-blue-100 text-blue-800",
  circulated: "bg-indigo-100 text-indigo-800",
  held: "bg-amber-100 text-amber-800",
  minutes_draft: "bg-amber-100 text-amber-800",
  minutes_signed: "bg-green-100 text-green-800",
  closed: "bg-green-100 text-green-800",
  cancelled: "bg-gray-200 text-gray-500",
};

const PANEL_TONE: Record<string, string> = {
  ok: "text-green-700",
  pending: "text-gray-600",
  breach: "text-red-700",
  short: "text-amber-700",
  overdue: "text-red-700",
};

const nextStatus = computed(() => {
  const i = FLOW.indexOf(meeting.value?.status ?? "");
  return i >= 0 && i < FLOW.length - 1 ? FLOW[i + 1] : null;
});

// Only directors and partners in office attend; a ceased one must not appear in a
// sheet that will be signed.
const eligibleAttendees = computed(() =>
  appointments.value.filter(
    (a) => !a.ceased_on && ["director", "designated_partner", "partner"].includes(a.role_type),
  ),
);

function fail(e: unknown): void {
  error.value = e as ErrorEnvelope;
}

async function loadAll(): Promise<void> {
  loading.value = true;
  error.value = null;
  try {
    meeting.value = (await api.get<Meeting>(`/secretarial/meetings/${props.id}`)).data;
    panel.value = (await api.get(`/secretarial/meetings/${props.id}/compliance`)).data;
    agenda.value = (await api.get<AgendaItem[]>(`/secretarial/meetings/${props.id}/agenda`)).data;
    attendance.value = (await api.get<Attendance[]>(`/secretarial/meetings/${props.id}/attendance`)).data;

    documents.value = (
      await api.get<ListResponse<SecretarialDocument>>("/secretarial/documents", {
        params: { source_doctype: "Secretarial Meeting", source_id: props.id, page_size: 50 },
      })
    ).data.items;

    // The endpoint returns a page ({ items }), not a bare array; reading it as an array left
    // the attendance panel permanently empty.
    const people = (
      await api.get<ListResponse<Appointment>>(
        `/secretarial/entities/${meeting.value.entity_id}/appointments`,
        { params: { page_size: 200 } },
      )
    ).data.items;
    // Set the attendees and their drafts in one tick: a render in between reads
    // draftAttendance[person_id] before it exists and throws.
    appointments.value = people;
    syncDrafts();
  } catch (e) {
    fail(e);
  } finally {
    loading.value = false;
  }
}

function syncDrafts(): void {
  draftAgenda.value = agenda.value.map((a) => ({
    title: a.title,
    body: a.body ?? "",
    resolution_text: a.resolution_text ?? "",
    resolution_kind: a.resolution_kind ?? "",
    business: a.business ?? "",
    explanatory_statement: a.explanatory_statement ?? "",
    source: a.source,
    pack_code: a.pack_code ?? null,
    circular_id: a.circular_id,
    is_passed: a.is_passed,
    outcome: a.outcome ?? (a.is_passed === true ? "passed" : a.is_passed === false ? "not_passed" : ""),
    interests: (a.interests ?? []).map((r) => ({ ...r, nature: r.nature ?? "" })),
    dissents: [...(a.dissents ?? [])],
    votes: a.votes ? { ...a.votes, invalid: a.votes.invalid ?? 0 } : null,
  }));
  const map: Record<string, { status: string; is_chairperson: boolean }> = {};
  for (const person of eligibleAttendees.value) {
    const existing = attendance.value.find((r) => r.person_id === person.person_id);
    map[person.person_id] = {
      status: existing?.status ?? "present",
      is_chairperson: existing?.is_chairperson ?? false,
    };
  }
  draftAttendance.value = map;
}

async function transition(target: string): Promise<void> {
  const body: Record<string, unknown> = { target };
  if (target === "minutes_signed") {
    const pages = window.prompt("How many pages does this minute entry occupy?", "1");
    if (!pages) return;
    body.pages = Number(pages);
  }
  busy.value = target;
  error.value = null;
  try {
    await api.post(`/secretarial/meetings/${props.id}/transition`, body);
    await loadAll();
  } catch (e) {
    fail(e);
  } finally {
    busy.value = "";
  }
}

function addAgendaRow(): void {
  draftAgenda.value.push({
    title: "", body: "", resolution_text: "", resolution_kind: isGeneral.value ? "ordinary" : "board",
    business: meeting.value?.meeting_type === "agm" ? "" : "special", explanatory_statement: "",
    source: "manual", pack_code: null, circular_id: null, is_passed: null,
    outcome: "", interests: [], dissents: [], votes: null,
  });
}

async function saveAgenda(): Promise<void> {
  busy.value = "agenda";
  error.value = null;
  try {
    // Ratification rows are inserted by the circular workflow and re-sent verbatim; the
    // server preserves them, but sending them back unchanged keeps the ordering intact.
    const payload = draftAgenda.value
      .filter((r) => r.title.trim())
      .map((r) => ({
        title: r.title,
        body: r.body || null,
        resolution_text: r.resolution_text || null,
        resolution_kind: r.resolution_kind || null,
        business: isGeneral.value ? r.business || null : null,
        explanatory_statement: isGeneral.value ? r.explanatory_statement || null : null,
        source: r.source,
        pack_code: r.pack_code,
        // The outcome carries the result; is_passed is derived from it on the server.
        outcome: r.outcome || null,
        is_passed: null,
        interests: isBoardLike.value
          ? r.interests.map((x) => ({ person_id: x.person_id, withdrew: x.withdrew, nature: x.nature || null }))
          : [],
        // A dissent stands against a resolution passed, an abstention against any result; a stale
        // one left from an earlier outcome is dropped rather than refused by the server.
        dissents: isBoardLike.value
          ? r.dissents.filter((d) =>
              d.kind === "dissent" ? r.outcome === "passed" : ["passed", "not_passed"].includes(r.outcome),
            )
          : [],
        // With votes and no outcome chosen, the server reads the result from the votes (s.114).
        votes: isGeneral.value && r.votes ? r.votes : null,
      }));
    agenda.value = (await api.put<AgendaItem[]>(`/secretarial/meetings/${props.id}/agenda`, payload)).data;
    syncDrafts();
  } catch (e) {
    fail(e);
  } finally {
    busy.value = "";
  }
}

async function saveAttendance(): Promise<void> {
  busy.value = "attendance";
  error.value = null;
  try {
    const payload = Object.entries(draftAttendance.value).map(([person_id, v]) => ({
      person_id,
      status: v.status,
      is_chairperson: v.is_chairperson,
    }));
    attendance.value = (
      await api.put<Attendance[]>(`/secretarial/meetings/${props.id}/attendance`, payload)
    ).data;
    panel.value = (await api.get(`/secretarial/meetings/${props.id}/compliance`)).data;
    meeting.value = (await api.get<Meeting>(`/secretarial/meetings/${props.id}`)).data;
  } catch (e) {
    fail(e);
  } finally {
    busy.value = "";
  }
}

const letterhead = ref("company");
const suggestedNote = ref("");

// --- The resolution library ---------------------------------------------------------
const libraryOpen = ref(false);
const library = ref<LibraryListing | null>(null);
const libraryCategory = ref("");
const libraryQuery = ref("");
const libraryPick = ref<LibraryEntry | null>(null);
const libraryValues = ref<Record<string, string>>({});
const shownLibrary = computed(() => {
  const items = library.value?.items ?? [];
  const q = libraryQuery.value.trim().toLowerCase();
  return items.filter(
    (i) =>
      (!libraryCategory.value || i.category === libraryCategory.value) &&
      (!q || i.title.toLowerCase().includes(q) || i.act_sections.some((s) => s.toLowerCase().includes(q))),
  );
});

async function openLibrary(): Promise<void> {
  libraryOpen.value = !libraryOpen.value;
  if (!libraryOpen.value || !meeting.value) return;
  error.value = null;
  try {
    library.value = (
      await api.get<LibraryListing>("/secretarial/library", {
        params: { meeting_type: meeting.value.meeting_type, entity_id: meeting.value.entity_id },
      })
    ).data;
  } catch (e) {
    fail(e);
  }
}

function pickEntry(entry: LibraryEntry): void {
  libraryPick.value = entry;
  libraryValues.value = Object.fromEntries(entry.variables.map((v) => [v.name, ""]));
}

async function insertEntry(): Promise<void> {
  const entry = libraryPick.value;
  if (!entry) return;
  busy.value = "library";
  error.value = null;
  try {
    // Save the rows on screen first, so typed edits are not lost when the server rewrites the agenda.
    await saveAgenda();
    if (error.value) return;
    agenda.value = (
      await api.post<AgendaItem[]>(`/secretarial/meetings/${props.id}/agenda/library`, {
        pack_code: entry.code,
        values: libraryValues.value,
      })
    ).data;
    syncDrafts();
    libraryPick.value = null;
    suggestedNote.value = `Added "${entry.title}" from the library. Check the filled text before the notice goes out.`;
  } catch (e) {
    fail(e);
  } finally {
    busy.value = "";
  }
}

async function suggestItems(): Promise<void> {
  busy.value = "suggest";
  error.value = null;
  suggestedNote.value = "";
  try {
    const added = (await api.post<AgendaItem[]>(`/secretarial/meetings/${props.id}/suggest-agenda`, {})).data;
    suggestedNote.value = added.length
      ? `Added ${added.length} usual item(s). Delete any that do not apply.`
      : "Nothing to add: the usual items are already there.";
    await loadAll();
  } catch (e) {
    fail(e);
  } finally {
    busy.value = "";
  }
}

async function shorterNoticeConsent(): Promise<void> {
  busy.value = "consent";
  error.value = null;
  try {
    await api.post(`/secretarial/meetings/${props.id}/shorter-notice-consent`, {});
    await loadAll();
  } catch (e) {
    fail(e);
  } finally {
    busy.value = "";
  }
}

async function getFile(kind: "summary" | "zip"): Promise<void> {
  busy.value = kind;
  error.value = null;
  try {
    if (kind === "summary") {
      await downloadFile(`/secretarial/meetings/${props.id}/summary?fmt=docx&letterhead=${letterhead.value}`, "meeting-summary.docx");
    } else {
      await downloadFile(`/secretarial/meetings/${props.id}/papers.zip?letterhead=${letterhead.value}`, "meeting-papers.zip");
    }
  } catch (e) {
    fail(e);
  } finally {
    busy.value = "";
  }
}

async function generatePack(): Promise<void> {
  busy.value = "pack";
  error.value = null;
  try {
    documents.value = (
      await api.post<SecretarialDocument[]>(`/secretarial/meetings/${props.id}/generate-pack`, {})
    ).data;
  } catch (e) {
    fail(e);
  } finally {
    busy.value = "";
  }
}

async function generatePapers(): Promise<void> {
  busy.value = "papers";
  error.value = null;
  try {
    const values = Object.fromEntries(Object.entries(paperValues.value).filter(([, v]) => v.trim()));
    const made = (
      await api.post<SecretarialDocument[]>(`/secretarial/meetings/${props.id}/generate-pack`, {
        fragments: paperPick.value,
        values,
      })
    ).data;
    documents.value = [...documents.value, ...made];
  } catch (e) {
    fail(e);
  } finally {
    busy.value = "";
  }
}

async function circulate(): Promise<void> {
  busy.value = "circulate";
  error.value = null;
  try {
    const resp = await api.post<{ id: string }>(`/secretarial/meetings/${props.id}/circulate`, {
      document_ids: documents.value.map((d) => d.id),
      send_email: true,
    });
    circulationId.value = resp.data.id;
    await loadRecipients();
    await loadAll();
  } catch (e) {
    fail(e);
  } finally {
    busy.value = "";
  }
}

async function circulateDraft(): Promise<void> {
  busy.value = "draft";
  error.value = null;
  try {
    const resp = await api.post<{ id: string }>(`/secretarial/meetings/${props.id}/circulate`, {
      document_ids: documents.value.map((d) => d.id),
      send_email: true,
      invites_comments: true,
    });
    draftId.value = resp.data.id;
    await loadDraftComments();
  } catch (e) {
    fail(e);
  } finally {
    busy.value = "";
  }
}

async function loadDraftComments(): Promise<void> {
  if (!draftId.value) return;
  try {
    draftComments.value = (
      await api.get<CirculationComment[]>(
        `/secretarial/meetings/circulations/${draftId.value}/comments`,
      )
    ).data;
  } catch (e) {
    fail(e);
  }
}

async function loadRecipients(): Promise<void> {
  if (!circulationId.value) return;
  try {
    recipients.value = (
      await api.get<CirculationRecipient[]>(
        `/secretarial/meetings/circulations/${circulationId.value}/recipients`,
      )
    ).data;
  } catch (e) {
    fail(e);
  }
}

async function exportAudit(): Promise<void> {
  if (!circulationId.value) return;
  const resp = await api.get(
    `/secretarial/meetings/circulations/${circulationId.value}/audit-export`,
    { responseType: "blob" },
  );
  const url = URL.createObjectURL(resp.data as Blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "circulation-evidence.csv";
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 30_000);
}

watch(() => props.id, loadAll, { immediate: true });
</script>

<template>
  <div v-if="meeting">
    <RouterLink to="/secretarial/meetings" class="text-xs text-gray-400 hover:underline">← Meetings</RouterLink>

    <div class="mb-4 mt-1 flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 class="text-xl font-semibold text-gray-900">
          {{ meeting.title || meeting.meeting_type }}
          <span v-if="meeting.serial_no" class="text-gray-400">#{{ meeting.serial_no }}</span>
        </h1>
        <p class="text-sm text-gray-500">
          {{ new Date(meeting.scheduled_at).toLocaleString() }}
          <span v-if="meeting.venue"> · {{ meeting.venue }}</span> · FY {{ meeting.fy }}
        </p>
      </div>
      <div class="flex items-center gap-2">
        <span class="rounded px-2 py-1 text-xs" :class="STATUS_TONE[meeting.status]">
          {{ meeting.status.replace("_", " ") }}
        </span>
        <button
          v-if="nextStatus"
          class="rounded bg-gray-900 px-3 py-2 text-sm text-white hover:bg-gray-800 disabled:opacity-50"
          :disabled="busy !== ''"
          @click="transition(nextStatus)"
        >
          {{ busy === nextStatus ? "Working…" : "Mark " + nextStatus.replace("_", " ") }}
        </button>
      </div>
    </div>

    <p v-if="error" class="mb-3 rounded border border-red-200 bg-red-50 p-3 text-sm text-red-700">
      {{ error.detail }}
    </p>

    <!-- SS-1 / SS-2 panel: the statutory clock, computed rather than remembered. -->
    <div v-if="panel" class="mb-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
      <div class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
        <p class="text-[11px] uppercase tracking-wide text-gray-400">Notice</p>
        <p class="text-sm font-medium" :class="PANEL_TONE[panel.notice?.status] ?? 'text-gray-700'">
          {{ panel.notice?.status }}
        </p>
        <p class="mt-1 text-xs text-gray-500">{{ panel.notice?.message }}</p>
      </div>
      <div class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
        <p class="text-[11px] uppercase tracking-wide text-gray-400">Minutes</p>
        <p class="text-sm font-medium" :class="PANEL_TONE[panel.minutes?.status] ?? 'text-gray-700'">
          {{ panel.minutes?.status }}
        </p>
        <p class="mt-1 text-xs text-gray-500">{{ panel.minutes?.message }}</p>
      </div>
      <div class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
        <p class="text-[11px] uppercase tracking-wide text-gray-400">Minutes book</p>
        <p class="text-sm font-medium text-gray-700">
          <span v-if="panel.minutes_book?.allocated_entry_no">
            Entry {{ panel.minutes_book.allocated_entry_no }} · pp. {{ panel.minutes_book.allocated_pages }}
          </span>
          <span v-else class="text-gray-400">not allocated</span>
        </p>
        <p class="mt-1 text-xs text-gray-500">
          Next free: entry {{ panel.minutes_book?.next_entry_no }}, page {{ panel.minutes_book?.next_page_no }}
        </p>
      </div>
      <div class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
        <p class="text-[11px] uppercase tracking-wide text-gray-400">Quorum</p>
        <p
          class="text-sm font-medium"
          :class="panel.quorum?.met === true ? 'text-green-700' : panel.quorum?.met === false ? 'text-red-700' : 'text-gray-400'"
        >
          {{ panel.quorum?.met === null ? "not recorded" : panel.quorum?.met ? "met" : "not met" }}
        </p>
        <p v-if="panel.gap_warning" class="mt-1 text-xs text-amber-700">{{ panel.gap_warning }}</p>
      </div>
    </div>

    <div class="grid gap-4 lg:grid-cols-2">
      <!-- Agenda -->
      <section class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
        <div class="mb-3 flex items-center justify-between">
          <h2 class="text-sm font-semibold text-gray-900">Agenda</h2>
          <div class="flex gap-2">
            <button
              class="text-xs text-blue-600 hover:underline disabled:opacity-50"
              :disabled="busy !== ''"
              title="Adds what normally belongs on this kind of meeting (saves the agenda first; unsaved edits are not kept)"
              @click="suggestItems"
            >
              {{ busy === "suggest" ? "Adding…" : "Add the usual items" }}
            </button>
            <button class="text-xs text-blue-600 hover:underline" @click="openLibrary">
              {{ libraryOpen ? "Close library" : "From the library" }}
            </button>
            <button class="text-xs text-blue-600 hover:underline" @click="addAgendaRow">+ Add item</button>
            <button
              class="rounded bg-gray-900 px-2 py-1 text-xs text-white disabled:opacity-50"
              :disabled="busy !== ''"
              @click="saveAgenda"
            >
              {{ busy === "agenda" ? "Saving…" : "Save agenda" }}
            </button>
          </div>
        </div>

        <p v-if="suggestedNote" class="mb-2 rounded bg-blue-50 px-2 py-1 text-xs text-blue-800">{{ suggestedNote }}</p>

        <div v-if="libraryOpen" class="mb-3 rounded border border-blue-100 bg-blue-50/40 p-3">
          <div class="flex flex-wrap items-center gap-2">
            <select v-model="libraryCategory" class="rounded border border-gray-300 px-2 py-1 text-xs">
              <option value="">All categories</option>
              <option v-for="c in library?.categories ?? []" :key="c" :value="c">{{ c }}</option>
            </select>
            <input v-model="libraryQuery" placeholder="Search title or section" class="flex-1 rounded border border-gray-300 px-2 py-1 text-xs" />
          </div>
          <p v-if="library && library.awaiting_review" class="mt-2 text-[11px] text-amber-700">
            {{ library.awaiting_review }} library entr{{ library.awaiting_review === 1 ? "y awaits" : "ies await" }} review by a Company Secretary
            and cannot be used yet (<RouterLink to="/secretarial/rules" class="underline">review</RouterLink>).
          </p>
          <p v-if="library && !library.items.length" class="mt-2 text-xs text-gray-500">
            No published entries yet. Entries are drafts until a named CS reviews and publishes them.
          </p>
          <ul v-if="!libraryPick" class="mt-2 max-h-64 overflow-y-auto text-xs">
            <li v-for="e in shownLibrary" :key="e.code" class="flex items-start justify-between gap-2 border-b border-gray-100 py-1">
              <div class="min-w-0">
                <p :class="e.does_not_fit ? 'text-gray-400' : 'text-gray-900'">{{ e.title }}</p>
                <p class="text-[11px] text-gray-500">
                  {{ e.category }} · {{ e.resolution_kind }} resolution
                  <span v-if="e.act_sections.length"> · s.{{ e.act_sections.join(", s.") }}</span>
                  <span v-if="e.triggered_filings.length"> · files {{ e.triggered_filings.join(", ") }}</span>
                  <span v-if="e.circulation === false"> · at a meeting only</span>
                </p>
                <p v-if="e.does_not_fit" class="text-[11px] text-amber-700">Not here: {{ e.does_not_fit }}</p>
              </div>
              <button
                class="shrink-0 text-blue-600 hover:underline disabled:text-gray-300 disabled:no-underline"
                :disabled="!!e.does_not_fit"
                @click="pickEntry(e)"
              >
                Use
              </button>
            </li>
          </ul>
          <div v-else class="mt-2 text-xs">
            <p class="font-semibold text-gray-900">{{ libraryPick.title }}</p>
            <p class="text-[11px] text-gray-500">
              {{ libraryPick.source_ref }}<span v-if="libraryPick.law_as_at"> · law as at {{ libraryPick.law_as_at }}</span>
              <span v-if="libraryPick.reviewer_name"> · reviewed by {{ libraryPick.reviewer_name }}</span>
            </p>
            <label v-for="v in libraryPick.variables" :key="v.name" class="mt-1 block">
              <span class="text-gray-600">{{ v.label }}{{ v.required ? "" : " (optional)" }}</span>
              <input v-model="libraryValues[v.name]" class="mt-0.5 w-full rounded border border-gray-300 px-2 py-1" />
            </label>
            <div class="mt-2 flex gap-2">
              <button
                class="rounded bg-gray-900 px-2 py-1 text-white disabled:opacity-50"
                :disabled="busy !== ''"
                @click="insertEntry"
              >
                {{ busy === "library" ? "Adding…" : "Add to the agenda" }}
              </button>
              <button class="text-gray-500 hover:underline" @click="libraryPick = null">Back</button>
            </div>
          </div>
        </div>
        <p v-if="!draftAgenda.length" class="py-6 text-center text-sm text-gray-400">
          No items yet. The notice, minutes and attendance sheet all render from this list.
        </p>

        <div v-for="(row, i) in draftAgenda" :key="i" class="mb-3 border-b border-gray-100 pb-3 last:border-0">
          <div class="flex items-start gap-2">
            <span class="mt-2 w-5 shrink-0 text-xs text-gray-400">{{ i + 1 }}.</span>
            <div class="min-w-0 flex-1">
              <input
                v-model="row.title"
                placeholder="Item title"
                class="w-full rounded border border-gray-300 px-2 py-1 text-sm"
                :readonly="row.source === 'ratification'"
              />
              <div class="mt-1 flex flex-wrap gap-2 text-[11px] text-gray-600">
                <label>
                  Kind
                  <select v-model="row.resolution_kind" class="ml-1 rounded border border-gray-200 px-1 py-0.5">
                    <option value="">No resolution</option>
                    <option v-if="!isGeneral" value="board">Board</option>
                    <option v-if="isGeneral" value="ordinary">Ordinary</option>
                    <option v-if="isGeneral" value="special">Special (files MGT-14)</option>
                  </select>
                </label>
                <label v-if="meeting?.meeting_type === 'agm'" title="Ordinary business at an AGM is only the accounts, a dividend, directors retiring and the auditors (s.102(2)(a))">
                  Business
                  <select v-model="row.business" class="ml-1 rounded border border-gray-200 px-1 py-0.5">
                    <option value="">Not set (taken as special)</option>
                    <option value="ordinary">Ordinary</option>
                    <option value="special">Special</option>
                  </select>
                </label>
                <label v-if="isHeld" title="What became of the item. A resolution that was deferred or withdrawn is not quoted in the minutes and raises no MGT-14.">
                  Outcome
                  <select v-model="row.outcome" class="ml-1 rounded border border-gray-200 px-1 py-0.5" data-testid="agenda-outcome">
                    <option value="">Not recorded</option>
                    <option
                      v-for="o in OUTCOMES.filter((x) => !x.resolution || row.resolution_kind || row.resolution_text)"
                      :key="o.value"
                      :value="o.value"
                    >
                      {{ o.label }}
                    </option>
                  </select>
                </label>
                <template v-if="isGeneral && isHeld && (row.resolution_kind || row.resolution_text)">
                  <label title="Record the votes; with no outcome chosen the result is read from them (s.114)">
                    <input type="checkbox" :checked="!!row.votes" data-testid="agenda-votes" @change="toggleVotes(row)" />
                    Votes
                  </label>
                  <template v-if="row.votes">
                    <select v-model="row.votes.method" class="rounded border border-gray-200 px-1 py-0.5">
                      <option v-for="m in VOTING_METHODS" :key="m.value" :value="m.value">{{ m.label }}</option>
                    </select>
                    <label>For <input v-model.number="row.votes.votes_for" type="number" min="0" class="w-20 rounded border border-gray-200 px-1 py-0.5" /></label>
                    <label>Against <input v-model.number="row.votes.votes_against" type="number" min="0" class="w-20 rounded border border-gray-200 px-1 py-0.5" /></label>
                    <label>Invalid <input v-model.number="row.votes.invalid" type="number" min="0" class="w-16 rounded border border-gray-200 px-1 py-0.5" /></label>
                  </template>
                </template>
                <span v-if="row.source === 'library'" class="text-blue-700">From the library</span>
              </div>
              <textarea
                v-model="row.resolution_text"
                rows="2"
                placeholder="Resolution text (optional)"
                class="mt-1 w-full rounded border border-gray-200 px-2 py-1 text-xs"
              ></textarea>
              <textarea
                v-model="row.body"
                rows="2"
                :placeholder="isGeneral ? 'Note (shown in the minutes, optional)' : 'Note on agenda (sent with the notice and shown in the minutes, optional)'"
                class="mt-1 w-full rounded border border-gray-200 px-2 py-1 text-xs"
              ></textarea>
              <textarea
                v-if="isGeneral && row.business !== 'ordinary'"
                v-model="row.explanatory_statement"
                rows="3"
                placeholder="Explanatory statement under s.102: material facts and the interest of directors, KMP and their relatives (required for special business)"
                class="mt-1 w-full rounded border px-2 py-1 text-xs"
                :class="row.explanatory_statement ? 'border-gray-200' : 'border-amber-300'"
              ></textarea>
              <details
                v-if="isBoardLike && eligibleAttendees.length"
                class="mt-1 text-[11px] text-gray-600"
                :open="row.interests.length > 0 || row.dissents.length > 0"
                data-testid="agenda-people"
              >
                <summary class="cursor-pointer select-none">
                  Interested and dissenting directors
                  <span v-if="row.interests.length" class="text-amber-700">· {{ row.interests.length }} interested</span>
                  <span v-if="row.dissents.length" class="text-gray-500">· {{ row.dissents.length }} dissent or abstention</span>
                </summary>
                <table class="mt-1 w-full">
                  <tbody>
                    <tr v-for="a in eligibleAttendees" :key="a.person_id" class="align-top">
                      <td class="py-0.5 pr-2">{{ a.person_name }}</td>
                      <td class="py-0.5 pr-2">
                        <label title="Interested in this item (s.184(2)): recorded in the minutes, and not counted for the item's quorum if they withdrew">
                          <input type="checkbox" :checked="!!interestOf(row, a.person_id)" @change="toggleInterest(row, a.person_id)" />
                          Interested
                        </label>
                        <template v-if="interestOf(row, a.person_id)">
                          <label class="ml-2" title="Left the meeting for the discussion and the vote. A private company may let an interested director take part after disclosure (G.S.R. 464(E)).">
                            <input v-model="interestOf(row, a.person_id)!.withdrew" type="checkbox" />
                            Withdrew
                          </label>
                          <input
                            v-model="interestOf(row, a.person_id)!.nature"
                            placeholder="Nature of interest (optional)"
                            class="ml-2 w-48 rounded border border-gray-200 px-1 py-0.5"
                          />
                        </template>
                      </td>
                      <td class="py-0.5">
                        <select
                          v-if="isHeld && ['passed', 'not_passed'].includes(row.outcome) && !interestOf(row, a.person_id)?.withdrew"
                          :value="voteOf(row, a.person_id)"
                          class="rounded border border-gray-200 px-1 py-0.5"
                          title="Board minutes name the directors who dissented from a resolution passed (s.118(4)(b))"
                          @change="setVote(row, a.person_id, ($event.target as HTMLSelectElement).value)"
                        >
                          <option value="">Voted with the majority</option>
                          <option v-if="row.outcome === 'passed'" value="dissent">Dissented</option>
                          <option value="abstain">Abstained</option>
                        </select>
                      </td>
                    </tr>
                  </tbody>
                </table>
              </details>
              <p
                v-for="w in itemCheck(i + 1)?.warnings ?? []"
                :key="w"
                class="mt-1 text-[11px]"
                :class="itemCheck(i + 1)?.quorum_met === false ? 'text-red-700' : 'text-amber-700'"
              >
                {{ w }}
              </p>
              <p v-if="powerCheck(i + 1)" class="mt-1 text-[11px] text-amber-700">
                {{ powerCheck(i + 1)?.note }}
              </p>
              <p v-if="row.source === 'ratification'" class="mt-1 text-[11px] text-indigo-600">
                Added automatically to ratify a circular resolution — kept even if you rewrite the agenda.
              </p>
            </div>
            <button
              v-if="row.source !== 'ratification'"
              class="mt-2 shrink-0 text-xs text-gray-400 hover:text-red-600"
              @click="draftAgenda.splice(i, 1)"
            >
              ✕
            </button>
          </div>
        </div>
      </section>

      <!-- Attendance -->
      <section class="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
        <div class="mb-3 flex items-center justify-between">
          <h2 class="text-sm font-semibold text-gray-900">Attendance</h2>
          <button
            class="rounded bg-gray-900 px-2 py-1 text-xs text-white disabled:opacity-50"
            :disabled="busy !== ''"
            @click="saveAttendance"
          >
            {{ busy === "attendance" ? "Saving…" : "Save attendance" }}
          </button>
        </div>

        <p v-if="!eligibleAttendees.length" class="py-6 text-center text-sm text-gray-400">
          No directors or partners in office for this entity.
        </p>

        <table v-else class="min-w-full text-sm">
          <tbody class="divide-y divide-gray-100">
            <tr v-for="a in eligibleAttendees" :key="a.person_id">
              <td class="py-2 pr-2">
                <p class="text-gray-900">{{ a.person_name }}</p>
                <p class="text-xs text-gray-400">{{ a.role_type.replace("_", " ") }}</p>
              </td>
              <td class="py-2">
                <select
                  v-model="draftAttendance[a.person_id].status"
                  class="rounded border border-gray-300 px-2 py-1 text-xs"
                >
                  <option value="present">Present</option>
                  <option value="video">Via video</option>
                  <option value="leave_of_absence">Leave of absence</option>
                  <option value="absent">Absent</option>
                </select>
              </td>
              <td class="py-2 pl-2 text-xs text-gray-500">
                <label class="flex items-center gap-1">
                  <input v-model="draftAttendance[a.person_id].is_chairperson" type="checkbox" />
                  chair
                </label>
              </td>
            </tr>
          </tbody>
        </table>
      </section>
    </div>

    <!-- Papers and evidence -->
    <section class="mt-4 rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
      <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 class="text-sm font-semibold text-gray-900">Papers</h2>
          <p class="text-xs text-gray-500">
            Notice, minutes and the attendance sheet all render from the agenda above, which is
            what keeps their wording and numbering identical.
          </p>
        </div>
        <div class="flex flex-wrap items-center gap-2">
          <select v-model="letterhead" class="rounded border border-gray-300 px-2 py-1.5 text-xs" title="Letterhead on the Word files">
            <option value="company">Company letterhead</option>
            <option value="firm">Firm letterhead</option>
            <option value="none">Blank letterhead</option>
          </select>
          <button
            class="rounded border border-gray-300 px-3 py-1.5 text-sm text-gray-700 hover:bg-gray-50 disabled:opacity-50"
            :disabled="busy !== ''"
            title="Consent of the directors to a meeting called at less than seven clear days' notice"
            @click="shorterNoticeConsent"
          >
            Shorter-notice consent
          </button>
          <button
            class="rounded border border-gray-300 px-3 py-1.5 text-sm text-gray-700 hover:bg-gray-50 disabled:opacity-50"
            :disabled="busy !== ''"
            @click="getFile('summary')"
          >
            One-page summary
          </button>
          <button
            class="rounded border border-gray-300 px-3 py-1.5 text-sm text-gray-700 hover:bg-gray-50 disabled:opacity-50"
            :disabled="busy !== '' || !documents.length"
            title="Every paper as Word, plus the summary, in one zip"
            @click="getFile('zip')"
          >
            All papers (zip)
          </button>
          <button
            class="rounded border border-gray-300 px-3 py-1.5 text-sm text-gray-700 hover:bg-gray-50 disabled:opacity-50"
            :disabled="busy !== ''"
            @click="generatePack"
          >
            {{ busy === "pack" ? "Generating…" : "Generate pack" }}
          </button>
          <button
            class="rounded border border-gray-300 px-3 py-1.5 text-sm text-gray-700 hover:bg-gray-50 disabled:opacity-50"
            :disabled="busy !== '' || !documents.length"
            title="Send the draft for the directors' comments. It is not the notice and does not start the notice period."
            data-testid="circulate-draft"
            @click="circulateDraft"
          >
            {{ busy === "draft" ? "Sending…" : "Circulate draft for comments" }}
          </button>
          <button
            class="rounded bg-gray-900 px-3 py-1.5 text-sm text-white hover:bg-gray-800 disabled:opacity-50"
            :disabled="busy !== '' || !documents.length"
            @click="circulate"
          >
            {{ busy === "circulate" ? "Sending…" : "Circulate to participants" }}
          </button>
        </div>
      </div>

      <details v-if="isGeneral" class="mb-3 rounded border border-gray-100 p-3 text-xs text-gray-600" data-testid="general-papers">
        <summary class="cursor-pointer select-none text-sm text-gray-800">General meeting papers</summary>
        <p class="mt-1 text-gray-500">
          Rendered from the same agenda as the notice. Blanks left empty show on the paper as a visible gap.
          The template must be published (version 3 for an AGM, 2 for an EGM).
        </p>
        <div class="mt-2 flex flex-wrap gap-3">
          <label v-for="p in PAPERS" :key="p.value">
            <input v-model="paperPick" type="checkbox" :value="p.value" />
            {{ p.label }}
          </label>
        </div>
        <div class="mt-2 grid gap-2 sm:grid-cols-2">
          <label v-for="f in PAPER_FIELDS" :key="f.key" class="flex flex-col">
            {{ f.label }}
            <input v-model="paperValues[f.key]" class="mt-0.5 rounded border border-gray-200 px-2 py-1" />
          </label>
        </div>
        <button
          class="mt-2 rounded bg-gray-900 px-3 py-1.5 text-sm text-white disabled:opacity-50"
          :disabled="busy !== '' || !paperPick.length"
          @click="generatePapers"
        >
          {{ busy === "papers" ? "Generating…" : "Generate the selected papers" }}
        </button>
      </details>
      <ul v-if="documents.length" class="divide-y divide-gray-100">
        <li v-for="d in documents" :key="d.id" class="flex items-center justify-between py-2">
          <div>
            <p class="text-sm text-gray-900">{{ d.title }}</p>
            <p class="text-xs text-gray-400">
              {{ d.document_type }} · v{{ d.version }} · {{ d.status }}
            </p>
          </div>
          <button
            class="text-xs text-blue-600 hover:underline"
            @click="openPdf(`/secretarial/documents/${d.id}/download?fmt=pdf`)"
          >
            PDF
          </button>
        </li>
      </ul>
      <p v-else class="py-4 text-center text-sm text-gray-400">Nothing generated yet.</p>

      <div v-if="draftId" class="mt-4 rounded border border-indigo-100 bg-indigo-50 p-3" data-testid="draft-panel">
        <div class="mb-2 flex items-center justify-between">
          <h3 class="text-xs uppercase tracking-wide text-indigo-700">
            Directors' comments on the draft ({{ draftComments.length }})
          </h3>
          <button class="text-xs text-blue-600 hover:underline" @click="loadDraftComments">Refresh</button>
        </div>
        <p v-if="!draftComments.length" class="text-sm text-gray-500">
          Sent. Nobody has commented yet.
        </p>
        <ul v-else class="space-y-2">
          <li v-for="c in draftComments" :key="c.id" class="rounded bg-white p-2 text-sm">
            <p class="font-medium text-gray-900">{{ c.person_name }}</p>
            <p class="whitespace-pre-line text-gray-700">{{ c.comment }}</p>
            <p class="text-xs text-gray-400">{{ c.created_at }}</p>
          </li>
        </ul>
      </div>

      <div v-if="recipients.length" class="mt-4">
        <div class="mb-2 flex items-center justify-between">
          <h3 class="text-xs uppercase tracking-wide text-gray-400">Who has opened the papers</h3>
          <button class="text-xs text-blue-600 hover:underline" @click="exportAudit">Export evidence CSV</button>
        </div>
        <table class="min-w-full text-sm">
          <tbody class="divide-y divide-gray-100">
            <tr v-for="r in recipients" :key="r.id">
              <td class="py-2 text-gray-900">{{ r.person_name }}</td>
              <td class="py-2 text-xs text-gray-500">{{ r.email || "no email on record" }}</td>
              <td class="py-2 text-xs">
                <span
                  class="rounded px-1.5 py-0.5"
                  :class="
                    r.status === 'acknowledged'
                      ? 'bg-green-100 text-green-800'
                      : r.status === 'viewed'
                        ? 'bg-blue-100 text-blue-800'
                        : 'bg-gray-100 text-gray-600'
                  "
                >
                  {{ r.status }}
                </span>
              </td>
              <td class="py-2 text-xs text-gray-400">
                {{ r.acknowledged_at || r.viewed_at || r.sent_at || "" }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  </div>

  <p v-else-if="loading" class="text-sm text-gray-500">Loading…</p>
  <p v-else class="rounded border border-red-200 bg-red-50 p-3 text-sm text-red-700">
    {{ error?.detail ?? "Meeting not found." }}
  </p>
</template>
