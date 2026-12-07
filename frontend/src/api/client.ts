// Typed API client: bearer token injection + one-shot refresh on 401 +
// uniform error envelope normalisation.

import axios, { AxiosError, type InternalAxiosRequestConfig } from "axios";
import type { ErrorEnvelope, TokenResponse } from "@/types/core";

export const api = axios.create({
  baseURL: "/api/v1",
  withCredentials: true, // refresh token cookie
});

let accessToken: string | null = null;
// The company the user is working in right now. Kept here, beside the token, because a
// silent refresh below has to know it and this module cannot import the auth store.
let activeCompanyId: string | null = null;

export function setAccessToken(token: string | null): void {
  accessToken = token;
}

export function setActiveCompany(companyId: string | null): void {
  activeCompanyId = companyId;
}

api.interceptors.request.use((config: InternalAxiosRequestConfig) => {
  if (accessToken && config.headers) {
    config.headers.Authorization = `Bearer ${accessToken}`;
  }
  return config;
});

let refreshPromise: Promise<string> | null = null;

// Refreshed, but back in the user's own company: the grant behind a client visit has ended.
// The request that triggered the refresh must not be retried, or it would run against the
// user's own company (a save meant for the client landing in the firm's own books).
class CompanyAccessEnded extends Error {}

async function refreshAccessToken(): Promise<string> {
  refreshPromise ??= (async () => {
    const resp = await axios.post<TokenResponse>("/api/v1/auth/refresh", null, {
      withCredentials: true,
    });
    let token = resp.data;
    // /auth/refresh always re-issues against the user's default company. Access tokens
    // last 15 minutes, so someone working inside a client's account (a delegated visit)
    // would be thrown back to their own firm mid-session while the screen still showed
    // the client's records — and every request after that fails as "not found". Step
    // back into the company they were in; the server re-checks the grant as it does for
    // any switch.
    if (activeCompanyId && token.company_id !== activeCompanyId) {
      try {
        const switched = await axios.post<TokenResponse>(
          "/api/v1/auth/switch-company",
          { company_id: activeCompanyId },
          {
            withCredentials: true,
            headers: { Authorization: `Bearer ${token.access_token}` },
          },
        );
        token = switched.data;
      } catch {
        // The grant behind the visit is gone (ended, paused or revoked): the user really is
        // back in their own company, and the app has to say so rather than guess.
        setAccessToken(token.access_token);
        window.dispatchEvent(new CustomEvent("auth:company-changed", { detail: token }));
        throw new CompanyAccessEnded();
      }
    }
    setAccessToken(token.access_token);
    return token.access_token;
  })().finally(() => {
    refreshPromise = null;
  });
  return refreshPromise;
}

api.interceptors.response.use(
  (resp) => {
    // A guarded action that needs a second signature comes back as 202, not an error:
    // it was *filed*, not refused (see app/main.py's ApprovalRequired handler). Left as
    // a plain success, every caller would carry on as though the action had happened —
    // the calendar row would still read "upcoming" with no explanation. So it is
    // surfaced through the one channel every view already renders (the error
    // envelope's `detail`), which reads correctly here because the server wrote it as
    // "Submitted for approval…", and broadcast so a shell-level toast can say it too.
    if (resp.status === 202 && (resp.data as { code?: string } | undefined)?.code === "ERR_APPROVAL_REQUIRED") {
      const data = resp.data as { detail: string; code: string; approval_id?: string; action?: string };
      window.dispatchEvent(new CustomEvent("secretarial:approval-required", { detail: data }));
      return Promise.reject({
        detail: data.detail,
        code: data.code,
        field: null,
        approval_id: data.approval_id,
        action: data.action,
      } as ErrorEnvelope);
    }
    return resp;
  },
  async (error: AxiosError<ErrorEnvelope>) => {
    const original = error.config as (InternalAxiosRequestConfig & { _retried?: boolean }) | undefined;
    const isAuthCall = original?.url?.includes("/auth/");
    if (error.response?.status === 401 && original && !original._retried && !isAuthCall) {
      try {
        original._retried = true;
        await refreshAccessToken();
        return api.request(original);
      } catch (e) {
        if (e instanceof CompanyAccessEnded) {
          return Promise.reject({
            detail: "Your access to this organisation has ended. You are back in your own.",
            code: "ERR_COMPANY_ACCESS_ENDED",
            field: null,
          } as ErrorEnvelope);
        }
        // fall through: session expired — surface the original error
        window.dispatchEvent(new CustomEvent("auth:expired"));
      }
    }
    // A request made for a binary (a PDF) gets its JSON error body as a Blob too.
    const body: unknown = error.response?.data;
    if (body instanceof Blob && body.type.includes("json")) {
      try {
        error.response!.data = JSON.parse(await body.text()) as ErrorEnvelope;
      } catch {
        /* not JSON after all: fall back to the HTTP message below */
      }
    }
    const rawDetail = error.response?.data?.detail;
    // FastAPI request-validation failures send detail as an array of objects
    const detail = Array.isArray(rawDetail)
      ? rawDetail.map((d: { msg?: string }) => d.msg ?? JSON.stringify(d)).join("; ")
      : rawDetail;
    const envelope: ErrorEnvelope = detail
      ? { ...error.response!.data, detail }
      : { detail: error.message, code: "ERR_NETWORK", field: null };
    return Promise.reject(envelope);
  },
);

/** Fetch a protected binary (e.g. invoice PDF) with auth and open it in a new tab. */
export async function openPdf(path: string): Promise<void> {
  const resp = await api.get<Blob>(path, { responseType: "blob" });
  const url = URL.createObjectURL(resp.data);
  window.open(url, "_blank");
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

/** Fetch a protected binary with auth and save it under `filename`.
 *  A plain <a href> cannot be used for these: the access token lives in memory and
 *  rides an Authorization header, so a raw document navigation sends no
 *  credentials and the API answers 401. */
export async function downloadFile(path: string, filename: string): Promise<void> {
  const resp = await api.get<Blob>(path, { responseType: "blob" });
  const url = URL.createObjectURL(resp.data);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

/** Fetch protected HTML (a document preview) with auth, as a string for an iframe srcdoc.
 *  The bearer token can't ride a raw iframe navigation, so we fetch then inject. */
export async function fetchPrintHtml(path: string): Promise<string> {
  const resp = await api.get(path, { responseType: "text", transformResponse: (d) => d });
  return resp.data as string;
}
