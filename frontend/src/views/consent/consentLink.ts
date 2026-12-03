// The token from a practice's emailed consent link (docs/CA_CS_ADVISOR_CONSENT_PLAN.md §3.4).
//
// It arrives in the URL fragment (/consent#t=…), which browsers never send to a server or
// put in a Referer. The page moves it into sessionStorage straight away and strips it from
// the address bar, so it survives the detour through sign-in or sign-up and is not left in
// browser history. sessionStorage is per tab and cleared when the tab closes.

const KEY = "optierp.consentInvite";

export interface ConsentInvite {
  token: string;
  firmName: string;
  recipient: string;
}

export function takeTokenFromHash(): string | null {
  const match = /(?:^#|&)t=([A-Za-z0-9_-]+)/.exec(window.location.hash);
  if (!match) return null;
  window.history.replaceState(window.history.state, "", window.location.pathname + window.location.search);
  return match[1];
}

export function readConsentInvite(): ConsentInvite | null {
  try {
    const raw = sessionStorage.getItem(KEY);
    return raw ? (JSON.parse(raw) as ConsentInvite) : null;
  } catch {
    return null;
  }
}

export function saveConsentInvite(invite: ConsentInvite): void {
  sessionStorage.setItem(KEY, JSON.stringify(invite));
}

export function clearConsentInvite(): void {
  sessionStorage.removeItem(KEY);
}
