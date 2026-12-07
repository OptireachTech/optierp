# CA / CS Client Onboarding — pilot build brief

**Date:** 2026-11-20 · **Branch:** `develop` → `feat/practice-onboarding` (to create) · **Status:** confirmed, not started

> Living doc: [`docs/CA_CS_CLIENT_ONBOARDING_PLAN.md`](../CA_CS_CLIENT_ONBOARDING_PLAN.md). It holds the
> analysis (§3), the structural finding (§4), the design (§6), the validation matrix (§7) and the
> decisions (§10). This file is the build order only.

## Settled decisions

- **D1** Income tax in the pilot = companies only (ITR-6). ITR-3 / ITR-5 lead the next phase.
- **D2** Firm staff reach firm-created client companies through a **firm-managed engagement**
  (reuse `services/secretarial/engagement.py` projection; keep the ad966e8 confinement).
- **D3** Tie-out source side: **both** the closing balances in the Tally export and an uploaded source
  TB / outstanding / stock report; the upload wins when given.
- **D4** Pilot data is **kept**, so the pilot environment is built to become production.
- **D5** Testers talk to us directly, so there is a "Copy diagnostics" action instead of an in-app feedback pipeline.

## Build order

| # | Phase | Contents | Est. | Done when |
|---|---|---|---|---|
| 1 | P0-a Security & environment | H1 SSRF in PDF rendering, H2 client IP behind nginx, M1 default-credential guard, TOTP MFA for firm users, email invite + set-password, tenant export + tested restore, nightly backups | 2 wk | Each fix proven by a failing test + a live repro, as for C1–C3 |
| 2 | P0-b Practice Client + staff | `practice_clients` (extend `PracticeClientIndex`), add-client wizard (books company and/or secretarial entity), `firm_managed` engagement kind, roster covers books companies | 2 wk | tests/rls: firm staff see only assigned clients; another tenant's admin still can't reach them |
| 3 | P0-c Migration tie-out | Source TB / outstanding / stock intake via workbook adapter; Tally closing-balance fallback; matcher (TB, parties, stock, GST by month, voucher counts); screen with drill-down to staging row and document; PDF certificate | 2.5 wk | Sample Tally and Zoho dumps in `docs/migration/` tie out green; a planted difference shows red and drills down |
| 4 | P0-d Onboarding tracker | `onboarding_runs` / `onboarding_steps`, templates by constitution × scope, completion probes, practice dashboard, partner sign-off via `approvals` bound to the tie-out snapshot | 1.5 wk | One client goes from "added" to "signed off" with every probe-backed step turning green on its own |
| 5 | P1 | Validation checklist (§7), Copy diagnostics, help drawer, bulk client CSV, Busy/Marg profiles, register import, secretarial event-filing + DIR-3 KYC fixes, books-company hand-over | 2–2.5 wk | Pilot firms can run §7 without a spreadsheet |

Each phase: migration + model + service + thin router + Vue view; ruff, unit, integration and (where a policy is
involved) tests/rls; `npm run build`; restart containers; give numbered manual verification steps.
