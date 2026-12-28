// Mobile numbers, checked by the same rules as the server (services/reminders/my_settings.normalise_mobile):
// an Indian 10-digit number gets +91; anything else must already carry its country code.

const MOBILE_RE = /^\+?[0-9]{10,15}$/;

/** "" when the number is fine or empty; otherwise what to say under the field. */
export function mobileProblem(raw: string | null | undefined): string {
  const digits = (raw ?? "").replace(/[\s\-()]/g, "");
  if (!digits) return "";
  if (!MOBILE_RE.test(digits)) return "Enter a mobile number, e.g. 98123 45678 or +91 98123 45678";
  if (digits.startsWith("+") || digits.length === 10 || (digits.length === 12 && digits.startsWith("91"))) return "";
  return "Add the country code, e.g. +91";
}
