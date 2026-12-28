// Reminders and notifications (docs/REMINDERS_AND_NOTIFICATIONS_PLAN.md §9). Types and calls shared
// by the bell, the Notifications page, My reminders and Company settings → Reminders.
import { api } from "@/api/client";

export interface NotificationLink {
  screen?: string;
  id?: string;
  company_id?: string;
  web_path?: string;
}

export interface AppNotification {
  id: string;
  company_id: string;
  company_name: string | null;
  kind: string;
  category: string | null;
  type_label: string | null;
  priority: string;
  title: string;
  body: string | null;
  reference_doctype: string | null;
  reference_id: string | null;
  link: NotificationLink | null;
  actions: string[];
  due_on: string | null;
  due_label: string | null;
  stage: string | null;
  group: { count: number; label: string } | null;
  data: Record<string, unknown> | null;
  created_at: string;
  updated_at: string | null;
  read_at: string | null;
  resolved_at: string | null;
  resolved_reason: string | null;
  snoozed_until: string | null;
}

export interface NotificationList {
  items: AppNotification[];
  total: number;
  unread_count: number;
  page: number;
  page_size: number;
}

export interface CompanyCount {
  company_id: string;
  company_name: string;
  unread_count: number;
  active: boolean;
}

export interface GroupItem {
  record_key: string;
  title: string;
  line: string | null;
  due_label: string | null;
  link: NotificationLink | null;
  stage: string | null;
}

export interface ListParams {
  page?: number;
  page_size?: number;
  status?: "unread" | "all" | "resolved";
  category?: string | null;
  all_companies?: boolean;
  company_id?: string | null;
}

export const CATEGORY_LABELS: Record<string, string> = {
  money_in: "Money coming in",
  money_out: "Money going out",
  bank: "Bank",
  tax: "GST, TDS and income tax",
  company_law: "Company law",
  requests: "CA / CS requests and access",
  work: "Approvals, drafts and tasks",
  stock: "Stock and production",
  account: "Team and access",
};

export const CATEGORY_ICONS: Record<string, string> = {
  money_in: "₹",
  money_out: "💸",
  bank: "🏦",
  tax: "🧾",
  company_law: "⚖",
  requests: "🤝",
  work: "✅",
  stock: "📦",
  account: "👤",
};

export function iconFor(n: AppNotification): string {
  return (n.category && CATEGORY_ICONS[n.category]) || "🔔";
}

export function isOverdue(n: AppNotification): boolean {
  return !!n.stage && n.stage.startsWith("after_");
}

export function timeAgo(iso: string | null): string {
  if (!iso) return "";
  const secs = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (secs < 60) return "just now";
  if (secs < 3600) return `${Math.floor(secs / 60)} min ago`;
  if (secs < 86400) return `${Math.floor(secs / 3600)} h ago`;
  const days = Math.floor(secs / 86400);
  if (days === 1) return "yesterday";
  if (days < 7) return `${days} days ago`;
  return new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short" });
}

export async function listNotifications(params: ListParams): Promise<NotificationList> {
  const clean: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(params)) if (v !== null && v !== undefined && v !== "") clean[k] = v;
  return (await api.get<NotificationList>("/notifications", { params: clean })).data;
}

export async function companyCounts(): Promise<CompanyCount[]> {
  return (await api.get<CompanyCount[]>("/notifications/companies")).data;
}

export async function markRead(id: string): Promise<AppNotification> {
  return (await api.post<AppNotification>(`/notifications/${id}/read`)).data;
}

export async function markUnread(id: string): Promise<AppNotification> {
  return (await api.post<AppNotification>(`/notifications/${id}/unread`)).data;
}

export async function markAllRead(body: { company_id?: string; all_companies?: boolean; category?: string }): Promise<number> {
  return (await api.post<{ marked: number }>("/notifications/read-all", body)).data.marked;
}

export async function snooze(id: string, body: { preset?: string; until?: string }): Promise<AppNotification> {
  return (await api.post<AppNotification>(`/notifications/${id}/snooze`, body)).data;
}

export async function mute(id: string, thisTypeOnly = true): Promise<AppNotification> {
  return (await api.post<AppNotification>(`/notifications/${id}/mute`, { this_type_only: thisTypeOnly })).data;
}

export async function groupItems(id: string): Promise<{ notification: AppNotification; items: GroupItem[] }> {
  return (await api.get(`/notifications/${id}/group`)).data;
}

export async function why(id: string): Promise<{ why: string; type_key: string; type_label: string | null; locked: boolean; settings_path: string }> {
  return (await api.get(`/notifications/${id}/why`)).data;
}

// --- my settings ---------------------------------------------------------------------------------

export interface ChannelSupport {
  locked?: boolean;
  modes?: string[];
}

export interface TypeSetting {
  enabled: boolean;
  channels: Record<string, string>;
  scope: string;
  before_days: number[];
  after_days: number[];
  repeat_every_days: number;
}

export interface ReminderTypeOut {
  key: string;
  category: string;
  kind: string;
  label: string;
  description: string;
  locked: boolean;
  locked_reason: string | null;
  supports: {
    channels: Record<string, ChannelSupport>;
    scope: string[];
    before_days: number[];
    after_days: number[];
    repeat_every_days: number[];
  };
  setting: TypeSetting;
  source: string;
}

export interface MyReminders {
  applies_to: { company_id: string | null; company_name: string | null; all_companies: boolean };
  companies: { company_id: string; company_name: string }[];
  channels: { key: string; label: string }[];
  general: {
    paused_until: string | null;
    digest: { enabled: boolean; time: string };
    time_zone: string;
    quiet_hours?: { from: string; to: string };
    /** ``codes``: how a confirmation code reaches the person: "simulated" (shown on screen,
     *  development only), "whatsapp", or null (none can be sent). */
    mobile?: { number: string | null; verified: boolean; opted_in: boolean; codes: string | null };
  };
  categories: { key: string; label: string; enabled_count: number; total: number }[];
  types: ReminderTypeOut[];
}

export interface Mute {
  id: string;
  company_id: string;
  company_name: string | null;
  type_key: string | null;
  type_label: string | null;
  label: string | null;
  record_key: string;
  until: string | null;
  created_at: string;
}

export async function myReminders(params: { company_id?: string | null; all_companies?: boolean }): Promise<MyReminders> {
  const clean: Record<string, unknown> = {};
  if (params.all_companies) clean.all_companies = true;
  else if (params.company_id) clean.company_id = params.company_id;
  return (await api.get<MyReminders>("/me/reminders", { params: clean })).data;
}

export async function updateType(key: string, body: Record<string, unknown>): Promise<ReminderTypeOut> {
  return (await api.put<ReminderTypeOut>(`/me/reminders/types/${key}`, body)).data;
}

export async function resetType(key: string, params: { for: string; company_id?: string | null }): Promise<ReminderTypeOut> {
  const clean: Record<string, unknown> = { for: params.for };
  if (params.company_id) clean.company_id = params.company_id;
  return (await api.delete<ReminderTypeOut>(`/me/reminders/types/${key}`, { params: clean })).data;
}

export async function updateGeneral(body: Record<string, unknown>): Promise<MyReminders["general"]> {
  return (await api.put<MyReminders["general"]>("/me/reminders/general", body)).data;
}

export interface MobileOut {
  number: string | null;
  verified: boolean;
  code_sent: boolean;
  note: string | null;
  /** Development simulation only: the code itself, because no message is sent. */
  simulated_code: string | null;
}

export async function saveMobile(mobile: string): Promise<MobileOut> {
  return (await api.put<MobileOut>("/me/mobile", { mobile })).data;
}

export async function confirmMobile(code: string): Promise<MobileOut> {
  return (await api.post<MobileOut>("/me/mobile/verify", { code })).data;
}

export async function listMutes(): Promise<Mute[]> {
  return (await api.get<Mute[]>("/me/reminders/mutes")).data;
}

export async function unmute(id: string): Promise<void> {
  await api.delete(`/me/reminders/mutes/${id}`);
}

// --- company -------------------------------------------------------------------------------------

export interface CompanyReminderSettings {
  compulsory: Record<string, string[]>;
  request_schedule: { enabled: boolean; before_days: number[]; every_days: number; max_reminders: number; tell_firm_after: number };
  types: { key: string; label: string; category: string; category_label: string; kind: string }[];
  roles: { role: string; members: number; eligible_types: string[] }[];
}

export interface PreviewRow {
  type_key: string;
  type_label: string;
  category: string;
  title: string;
  record_key: string;
  stage: string;
  due_on: string | null;
  user_id: string;
  user_name: string;
  email: string;
  why: string;
  already_sent: boolean;
}

export interface Preview {
  on: string;
  rows: PreviewRow[];
  nobody: { type_key: string; type_label: string; title: string; record_key: string }[];
  errors: string[];
}

export interface LogRow {
  id: string;
  at: string;
  sent_on: string;
  type_key: string;
  type_label: string;
  record_key: string;
  stage: string;
  recipient: string;
  channel: string;
  status: string;
  reason: string | null;
}

export interface ReturnRow {
  obligation_key: string;
  kind: string;
  form: string;
  period: string;
  due_on: string;
  days_left: number;
  filed: boolean;
  mark_id: string | null;
  filed_on: string | null;
  reference: string | null;
}

export async function companySettings(): Promise<CompanyReminderSettings> {
  return (await api.get<CompanyReminderSettings>("/settings/reminders")).data;
}

export async function saveCompanySettings(body: Partial<Pick<CompanyReminderSettings, "compulsory" | "request_schedule">>): Promise<CompanyReminderSettings> {
  return (await api.put<CompanyReminderSettings>("/settings/reminders", body)).data;
}

export async function preview(on: string): Promise<Preview> {
  return (await api.get<Preview>("/settings/reminders/preview", { params: { on } })).data;
}

export async function sendingLog(params: { page?: number; status?: string; type_key?: string; channel?: string }): Promise<{ items: LogRow[]; total: number; page: number; page_size: number }> {
  const clean: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(params)) if (v) clean[k] = v;
  return (await api.get("/settings/reminders/log", { params: clean })).data;
}

export async function returnsFiled(): Promise<ReturnRow[]> {
  return (await api.get<ReturnRow[]>("/compliance/returns-filed")).data;
}

export async function markFiled(body: { obligation_key: string; filed_on: string; reference?: string | null }): Promise<void> {
  await api.post("/compliance/filing-marks", body);
}

export async function unmarkFiled(markId: string): Promise<void> {
  await api.delete(`/compliance/filing-marks/${markId}`);
}

export function errorText(e: unknown): string {
  // The API client's interceptor rejects with the error envelope itself ({detail, code, field});
  // a raw axios error (one the interceptor passed through) still carries it under response.data.
  const envelope = e as { detail?: unknown; response?: { data?: { detail?: unknown } } } | null;
  const detail = envelope?.detail ?? envelope?.response?.data?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && detail.length) return String((detail[0] as { msg?: string }).msg ?? "Something went wrong");
  return (e as Error)?.message || "Something went wrong";
}
