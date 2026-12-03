# CA / CS Client Onboarding — where we stand and how to get to a pilot

> Status: **design confirmed** (2026-11-20; decisions in §10).
>
> **Scope change 2026-11-20 — POC first.** After H1, H2 and M1 shipped, the user narrowed the
> next step to a proof of concept: CA/CS firms onboard clients and test every existing feature.
> The remaining hardening (MFA, email invites, backups/export) and staff assignment are deferred.
> POC = §11 below. The full design in §6 still stands for the pilot proper.
> Build brief: [plans/ca_cs_client_onboarding.plan.md](plans/ca_cs_client_onboarding.plan.md).
> Goal: hand OptiERP to practising Chartered Accountants and Company Secretaries so they
> can onboard their *existing* clients, migrate those clients' data, check that every
> number came across correctly, and test each feature, with the product guiding them at every step.
>
> Related: [DATA_MIGRATION.md](DATA_MIGRATION.md), [DATA_PRIVACY_ARCHITECTURE.md](DATA_PRIVACY_ARCHITECTURE.md) §4
> (engagement ladder), [SECRETARIAL_EXPLAINED.md](SECRETARIAL_EXPLAINED.md),
> [TAXATION_ARCHITECTURE.md](TAXATION_ARCHITECTURE.md), [GST_AND_MCA_FILING_PLAN.md](GST_AND_MCA_FILING_PLAN.md),
> [REPORTS_CA_CS_TAX_GST_GAP_AND_PLAN.md](REPORTS_CA_CS_TAX_GST_GAP_AND_PLAN.md),
> [SECURITY_AUDIT_2026-11-13.md](SECURITY_AUDIT_2026-11-13.md).

---

## 1. The short answer

The **engines** a pilot needs mostly exist and are strong: source-agnostic data migration with
staging, dry run and rollback; double-entry books; GST return preparation; ITR-6; a complete
secretarial module; and a governed CA/CS delegation model with hand-over.

What is missing is the **layer a practice works in**:

1. **There is no single "client" concept across books, GST, tax and secretarial.** A secretarial
   client is an *entity row inside the firm's tenant*. A client whose books the firm keeps has to
   be a *separate Company (tenant)*. The two never meet, and the practice roster only shows the first.
2. **There is no onboarding flow.** No firm setup, no "add a client" wizard, no checklist, no
   progress tracking. (PROJECT.md already lists "tenant onboarding wizard" as an open SaaS item.)
3. **There is no automatic tie-out after migration.** The docs tell the tester to "compare screen
   by screen" against Tally. For a CA, this tie-out *is* the validation, so it has to be a product feature.
4. **The firm cannot put its own staff on client companies.** Since the 2026-11-13 security fix
   (correctly) confined admins to one company, a partner who created a client company cannot
   add an article assistant from the firm to it.
5. **Scope mismatches a typical practice:** income tax is ITR-6 (companies) only; TDS is 26Q/16A
   only; no GSTR-9/9C; no GST or MCA e-filing. Most of a CA's clients are individuals, firms and LLPs.
6. **Open security items** (SSRF in PDF rendering, rate limiting behind nginx, no MFA) need closing
   before real client PAN/GSTIN/bank data goes in.

Recommended path: build a **Practice Onboarding layer** (§6) on top of what exists, around four
new features: Practice Client, Client Onboarding Tracker, Migration Tie-out, and a Validation
Checklist with a "Copy diagnostics" helper. Run a **scoped pilot** (§9) whose limits are stated up front
(ITR-6 only, per §10 D1). Estimate: **about 9–10.5 engineering weeks** for P0 + P1 (§8).

---

## 2. Who will use this and what they will actually do

| Persona | What they do in the pilot |
|---|---|
| **Firm partner (CA or CS)** | Sets up the firm, invites staff, creates or links clients, signs off each client's migration |
| **Firm staff / article assistant** | Does the actual migration, tie-out, data entry and return preparation for assigned clients |
| **Client (business owner / accountant)** | Optional in the pilot: uploads documents, approves, and may later take their books over |

The firm's typical client book:

- **CA firm:** 30–300 clients. Mostly individuals, proprietorships, partnership firms, LLPs and small
  private companies. Data lives in Tally (most), Busy, Marg, Zoho Books, or Excel. Work: bookkeeping,
  GST monthly/quarterly, TDS quarterly, ITR annually, tax audit (3CD), statutory audit.
- **CS firm:** 20–200 companies/LLPs. Data lives in MCA master data, Excel registers and Word minute books.
  Work: board/general meetings, registers, annual filings (AOC-4, MGT-7), event filings, DIR-3 KYC.

The pilot has to answer one question for them: *"Can I move my real clients here, trust the numbers,
and do my monthly and annual work faster?"*

---

## 3. Where the application stands, step by step

Legend: ✅ ready · 🟡 partial / usable with caveats · ❌ missing

### 3.1 Firm (practice) setup

| Step | Status | What exists / what's missing |
|---|---|---|
| Firm signs up | ❌ | No self-signup. A platform admin creates the firm's company and first user (`POST /companies`, `POST /users`). Acceptable for a pilot. |
| Firm profile (CA/CS, FRN/membership no.) | 🟡 | Secretarial `profile = practice` switches the shell (`api/v1/secretarial/entities.py`). There are no CA firm fields (FRN, ICAI membership, partners). |
| Invite firm staff | 🟡 | `POST /users` inside the firm's company works. There is no email invite or set-your-own-password flow: the admin types the password. |
| Assign staff to clients | ❌ | Works only for *delegated* clients (engagement projects roles). For firm-created client companies it is blocked: `user.create_user` rejects an existing email, and `get_user_in_scope` hides users who belong to other companies (security fix ad966e8). |
| Firm-wide dashboard across clients | 🟡 | `/secretarial/practice` roster (own, managed, delegated) covers **secretarial only**. Nothing shows GST/TDS/ITR status across clients. |

### 3.2 Adding a client

| Step | Status | What exists / what's missing |
|---|---|---|
| CS client not on the platform | ✅ | "Managed" secretarial entity in the firm's tenant. MCA master-data and director-data import fill it (`api/v1/secretarial/mca.py`). |
| CA client whose books the firm keeps | 🟡 | The partner creates a Company (`services/company.py:create_company`): CoA from the India template, cost centre, fiscal year, and System Manager for the creator. But it is just "a company". It is not linked to the firm, does not appear on the roster, and staff cannot be added (above). |
| Client already on the platform | ✅ | Engagement invitation → client accepts → roles projected; scope `secretarial` / `accounting` / `both`; financial ladder up to `ledger_write` (`services/secretarial/engagement.py`). |
| Bulk add (a CSV of 50 clients) | ❌ | One at a time only. |
| Client identity prefill (PAN/GSTIN/CIN) | 🟡 | CIN → MCA import exists. GSTIN lookup needs a GSP (not built). PAN has no source. |
| Hand the client its own account later | 🟡 | `ownership.py` offer/accept moves a **secretarial entity's** FK closure. A firm-created **books company** needs no data move (it's already a tenant), but there is no flow to make the client its owner and step the firm down to an engagement. |

### 3.3 Data migration

| Step | Status | What exists / what's missing |
|---|---|---|
| Tally XML / CSV | ✅ | Full parser: encoding detection, broken-XML repair, sign convention, 28 built-in groups, GUID-stable mapping. |
| Zoho Books backup, OptiERP template | ✅ | Built-in workbook profiles. |
| Busy, Marg, other / plain Excel | 🟡 | Works through the mapping wizard plus a saved company profile. There are no built-in Busy/Marg profiles, and those are very common among CA clients. |
| Masters, openings, vouchers | ✅ | Ledgers, parties (+ addresses, contacts), items, warehouses, tax templates, price lists, bank accounts, budgets, assets; opening JE + opening stock reco; invoices before payments; bill-wise allocation. |
| Staging, auto-map, dry run, rollback | ✅ | Least-confident first, locked corrections, per-record transactions, cancel-not-delete rollback. |
| Multi-year history | 🟡 | One file per run. Several years need several runs in order, and nothing guides that. |
| **Tie-out (source vs OptiERP)** | ❌ | No automatic comparison of trial balance, party outstanding, stock value or GST totals. See §6.3. |
| Payroll, cost categories | ❌ | Stated in the coverage page; counted, not imported. |
| Secretarial history (registers, minutes) | 🟡 | MCA capture + manual entry. There is no Excel import for registers of members, directors or charges. |

### 3.4 Features the testers will validate

| Area | Status | Notes for the pilot |
|---|---|---|
| Books (JE, sales/purchase invoices, payments, bank reco) | ✅ | Mature. |
| Financial statements, TB, ledgers, ageing | ✅ | Plus 79 analytics reports. |
| Schedule III / CARO / 3CD workings | ❌ | Planned (`REPORTS_CA_CS_TAX_GST_GAP_AND_PLAN.md`, waves A–D). |
| GSTR-1, GSTR-3B, IFF, CMP-08, GSTR-4 (prepare + JSON) | ✅ | `services/gst_returns.py`. |
| GSTR-2B reconciliation | ✅ | `services/gstr2b_recon.py`. |
| GSTR-9 / 9C | ❌ | Planned. |
| GST e-filing via GSP | ❌ | Design only (`GST_AND_MCA_FILING_PLAN.md`). The pilot uploads the JSON on the portal by hand. |
| TDS 26Q, Form 16A | ✅ | |
| TDS 24Q, 27Q, Form 16 | ❌ | No payroll; no 27Q found. |
| ITR-6 (companies), 26AS recon, MAT, set-off, interest | ✅ | Tax Workspace. |
| ITR-1/2/3/4/5 (individuals, HUF, firms, LLPs) | ❌ | Not built. **This is most of a CA's ITR work.** |
| Secretarial: meetings, minutes, registers, capital, s.186, calendar, approvals, client portal | ✅ | Feature-complete through Phase 6. Known gaps: event filings never auto-scheduled; AOC-4/MGT-7 anchored to AGM due date, not the actual AGM date; DIR-3 KYC rule out of date. |
| MCA e-filing | ❌ | Prepare-and-track design only. MCA has no public API. |

### 3.5 Guidance, feedback and pilot readiness

| Item | Status |
|---|---|
| In-app step-by-step guidance / checklist | ❌ (nothing in `frontend/src` beyond the secretarial compliance checklist) |
| User guides | 🟡 Written for engineers and demos (`INCOME_TAX_USER_GUIDE.md`, `SECRETARIAL_USER_GUIDE.md`, `DATA_MIGRATION_HOW_IT_WORKS.md`). They are not shown inside the app. |
| In-app "report an issue" for testers | ❌ |
| Security for real client data | 🟡 C1–C3 fixed. H1 (SSRF via PDF), H2 (rate limit behind nginx), H3 (no MFA), M1 (default credentials) still open. |
| Per-tenant backup / restore, data export on exit | ❌ Not designed for a pilot. A CA will ask for both. |
| DPDP: the firm's role as processor of its clients' data | 🟡 Architecture covers it. There are no pilot terms or DPA. |

---

## 4. The structural finding: one firm, three kinds of client record

Today a firm that does books, GST, tax *and* secretarial work for one client company ends up with:

```
Firm tenant
 ├─ SecretarialEntity "ABC Pvt Ltd"   (managed; secretarial only)        ← on roster
 └─ (nothing linking to) ─┐
                          ▼
Company tenant "ABC Pvt Ltd"   (books, GST, ITR; partner is System Manager) ← not on roster,
                                                                              staff can't be added
```

and, if the client is already a customer, a third shape: a **delegated** entity reached through an
engagement.

The roster code knows the right idea: `SecretarialEntity.linked_company_id` marks an entity as
"own" when it *is* a company. The fix is to make the link the norm:

> **A practice client is one record in the firm's tenant that points at whichever of
> {secretarial entity, books company, delegated engagement} exist for that client.**

That record is the anchor for the onboarding tracker, staff assignment, the cross-client dashboard and
hand-over. It is a projection in the firm's tenant, the same pattern `PracticeClientIndex`
already uses. It does not need cross-tenant joins.

---

## 5. Target experience (what the tester sees)

```
 FIRM SETUP (once, ~15 min)                CLIENT ONBOARDING (per client)
 ┌──────────────────────────┐              ┌───────────────────────────────────────────────┐
 │ 1 Firm profile           │              │ A  Identify  → PAN / GSTIN / CIN, constitution │
 │ 2 Invite team, roles     │   ──────►    │ B  Scope     → books? GST? TDS? ITR? CS?        │
 │ 3 Practice settings      │              │ C  Create    → company / entity / engagement   │
 │ 4 Add clients (1 or CSV) │              │ D  Import    → masters → openings → vouchers   │
 └──────────────────────────┘              │ E  Tie-out   → TB, parties, stock, GST = ✓     │
                                           │ F  Validate  → per-feature checklist           │
                                           │ G  Sign-off  → partner approves; go live date  │
                                           └───────────────────────────────────────────────┘
                 Practice dashboard: every client × stage × % done × blockers
```

Each stage's status is **computed from the data** wherever possible (e.g. "Openings imported" is
true when an import session has posted its opening JE with zero failed rows). The tester does not
tick it. Manual ticks are only for things the system cannot observe ("I compared the printed
invoice with Tally").

---

## 6. What to build

### 6.1 Practice Client + team assignment (P0)

- **`practice_clients`** (firm tenant): name, constitution (individual / HUF / firm / LLP / company /
  trust), PAN, GSTIN(s), CIN/LLPIN, services in scope, partner-in-charge, assigned staff,
  links → `secretarial_entity_id`, `books_company_id`, `engagement_id`, onboarding stage.
  Extend or replace `PracticeClientIndex` instead of adding a parallel table.
- **"Add client" wizard.** Its steps branch on constitution and scope. It creates the books Company
  (existing `create_company`) and/or the secretarial entity, and records the link.
- **Bulk add.** CSV/Excel of clients → staged rows → create. This reuses the migration staging idea.
- **Firm-to-client staff assignment.** A governed grant from the firm to *its own* books company.
  **Decided (D2):** model it as an engagement where both sides are firm-controlled (`kind = firm_managed`). The
  roles-projection code and its invariants (company-scoped rows, union over live grants,
  exact revocation) are then reused instead of re-implemented, and the C1–C3 fix is not loosened:
  no admin gains rights over users outside their company. Only a projection the firm itself
  created can add the firm's users. **Needs a tests/rls test before merge.**
- **Practice dashboard.** Roster extended to books companies. Per client: onboarding stage, last
  import, tie-out status, next GST/TDS/ITR/MCA due date, open issues.

### 6.2 Client Onboarding Tracker (P0)

- **`onboarding_runs`** + **`onboarding_steps`** (firm tenant, per practice client). Steps come from
  a **template chosen by constitution × scope** (e.g. "Pvt Ltd — books + GST + ITR-6 + CS",
  "Proprietor — books + GST"). Templates are data, not code. They can live in a seed file like
  the statutory catalogue.
- Each step has: title, plain-language "why this matters", a deep link to the screen that does it,
  a **completion probe** (a named server-side check) or `manual`, an owner, a status, and notes.
- Probes to start with: company created; CoA mapped (no unmapped ledgers); openings posted;
  vouchers imported (failed = 0 or each failure acknowledged); tie-out passed; GST settings complete;
  tax registration complete; secretarial entity has directors and capital; first return previewed.
- Reuse the secretarial **tasks and maker–checker approvals** for sign-off. The partner approves
  stage G, and the approval binds to the tie-out snapshot it saw (the existing `approvals.target_for`
  fingerprint pattern).

### 6.3 Migration Tie-out (P0, the most important piece)

For a CA, "validated" means *the books here equal the books there at the cut-off*. Build a
reconciliation report per import (and per client across imports):

| Check | Source side | OptiERP side |
|---|---|---|
| Trial balance at cut-off, ledger by ledger | Ledger closing balances in the Tally master export where present; otherwise an uploaded **source TB** (Tally/Busy/Zoho TB exported to Excel, parsed by the same workbook adapter) | `financial_reports` TB as of cut-off, via the staging GUID → account mapping |
| Debtors / creditors outstanding, party by party | Source outstanding report upload, or bill-wise data in the XML | Party ledger + AR/AP ageing |
| Stock quantity and value per item/godown | Source stock summary upload | Stock ledger as of cut-off |
| GST output / ITC by month | Totals of the imported vouchers' tax ledgers, plus optional GSTR-1/3B *as filed* JSON from the portal | `gst_returns.gstr1/gstr3b` for the same months |
| Voucher counts and totals by type and month | Staging rows | Created documents |

Output: green/amber/red per line, a difference column, **drill-down to the staging row and the
created document**, an "explain" note per accepted difference, and a downloadable tie-out
certificate (PDF) the partner can file as working papers. A difference beyond tolerance blocks
sign-off unless someone explains it.

Most of the plumbing exists: the staging table already keeps the raw payload and the mapping, and
the report engine already produces TB/ageing/stock. The new parts are the source-TB intake, the
matcher and the screen.

### 6.4 Validation Checklist + in-app feedback (P1)

- A **feature validation checklist** per client, generated from the scope. Each item says what to
  do, what to compare against, and the expected result (see §7). The tester marks it Pass / Fail /
  Not applicable.
- **"Copy diagnostics" action** (per D5, testers report to us directly). It copies the route, the
  client/company, the trace IDs of the last API calls and the app version to the clipboard, ready to paste into
  the conversation with us. Error toasts show the trace ID too.
- **Contextual help drawer.** It renders the relevant section of the existing Markdown user guides by
  route. Guides need a rewrite for the CA/CS reader (plain language, India terms, screenshots).

### 6.5 Close the pilot-blocking product gaps (P1/P2, scope decision needed)

| Gap | Why it matters to testers | Suggested handling |
|---|---|---|
| Busy / Marg built-in profiles | Common among small-business clients | P1: build two workbook profiles from real sample exports |
| Source-TB / outstanding / stock upload | Needed by §6.3 | P0, part of the tie-out |
| Secretarial register import (members, directors, charges) from Excel | CS firms hold these in Excel | P1: register template + importer |
| Hand-over of a firm-created books company | Client later wants its own login | P1: "make client owner" flow → firm drops to an engagement |
| ITR-3 / ITR-5 (then 1/2/4) | Majority of a CA's ITR clients | **Out of pilot scope (D1).** Pilot ITR on companies only; ITR-3 and ITR-5 lead the next phase |
| GSTR-9/9C, 3CD, Schedule III | Annual-cycle workings | Out of pilot scope (planned in reports plan waves) |
| GST/MCA e-filing | Convenience, not correctness | Out of pilot scope: JSON/forms prepared, filed on the portal by hand |
| 24Q / Form 16 | Needs payroll | Out of scope |
| Secretarial event-filing scheduling, DIR-3 KYC rule | CS testers will spot it within a day | P1: fix before the CS pilot |

### 6.6 Pilot hardening (P0)

- Close **H1** (SSRF in PDF rendering), **H2** (real client IP behind nginx), **M1** (default-credential
  guard). **H3 MFA:** at least TOTP for firm users.
- Email invitations with a set-password link (no admin-typed passwords).
- Per-tenant **export** (books + documents) and a tested **restore**. Nightly backups with stated retention.
- Pilot terms: data processing agreement, where data is hosted, what happens at the end of the pilot.
- A separate pilot environment (not the dev DB), with monitoring and the structlog trace ID shown in
  error toasts so feedback can be matched to logs. Per D4 the pilot data is kept, so this environment
  is built to become production: no `--reset-schema` seeds, no demo users, forward-only migrations.

---

## 7. Feature validation matrix (what each tester checks)

This list becomes the §6.4 checklist template. "Compare" always means against the client's previous
system or the government portal.

**Books (CA)**
1. Trial balance at cut-off equals the source TB (tie-out, automated).
2. Ten sampled ledgers: opening, every movement, and closing match the source ledger printout.
3. Debtors and creditors ageing matches the source outstanding report, party by party.
4. Bank balance per books equals the source; bank reconciliation of one month matches the bank statement.
5. Stock summary quantity and value per item match the source at cut-off.
6. P&L and Balance Sheet for the migrated year match the source's printed statements.
7. Enter one new sales invoice, purchase invoice, receipt and payment after cut-off; GL and GST postings are correct.
8. Rollback one import, re-import; the result is identical.

**GST (CA)**
1. GSTR-1 for a migrated month: B2B, B2CL, B2CS, CDNR and HSN totals match the GSTR-1 *as filed* on the portal.
2. GSTR-3B for the same month: outward tax and ITC match the 3B as filed.
3. GSTR-2B reconciliation: upload the portal 2B JSON; matched / mismatched / missing are sensible.
4. Generate the GSTR-1 JSON and validate it with the portal offline tool (upload it on a test month if the client permits).
5. Composition client: CMP-08 and GSTR-4 match.

**TDS (CA)**
1. 26Q for a migrated quarter: deductee-wise, section-wise amounts match the TRACES / previous filing.
2. Form 16A values match.

**Income tax (CA, companies only in the pilot)**
1. Book profit pulls from the migrated P&L.
2. Depreciation (IT Act) and add-backs entered; computation matches the client's previous year's computation.
3. 26AS reconciliation using the uploaded 26AS/AIS.
4. ITR-6 JSON generated; passes the offline utility's schema validation.

**Secretarial (CS)**
1. MCA master and director data import fills the entity; it matches MCA21.
2. Registers (members, directors/KMP, charges) match the client's physical/Excel registers.
3. Compliance calendar for the FY lists every annual filing with correct due dates.
4. Run one board meeting end to end: notice, agenda, attendance, minutes, signed; CTC generated.
5. One share transfer (SH-4) updates the register of members and the cap table.
6. Client portal: client signs in, sees documents, gives consent on a circular resolution.
7. Delegation: grant, suspend, resume, end; access appears and disappears accordingly.

**Practice (both)**
1. Add a client by wizard and by CSV.
2. Assign a staff member; they see only that client.
3. Practice dashboard shows correct stage and due dates for every client.
4. Partner signs off one client; the sign-off records the tie-out snapshot.

---

## 8. Build phases and estimates

Estimates assume one experienced full-stack engineer and are rough (±30%).

| Phase | Contents | Est. |
|---|---|---|
| **P0-a Security & pilot env** | H1, H2, M1, TOTP MFA, email invite/set-password, pilot environment + backups + tenant export | 2 wk |
| **P0-b Practice Client + staff assignment** | `practice_clients` (extend roster), add-client wizard, firm-managed grant (+ tests/rls), roster covers books companies | 2 wk |
| **P0-c Migration Tie-out** | Source TB / outstanding / stock intake, matcher, tie-out screen with drill-down, PDF certificate | 2.5 wk |
| **P0-d Onboarding Tracker** | Runs/steps/templates, completion probes, practice dashboard, partner sign-off via approvals | 1.5 wk |
| **P1** | Validation checklist + "Copy diagnostics" + help drawer; bulk client CSV; Busy/Marg profiles; register import; secretarial event-filing + DIR-3 fixes; books-company hand-over | 2–2.5 wk |
| **P2 (next phase)** | **ITR-3 and ITR-5 first (D1)**, then ITR-1/2/4; GSTR-9/9C, 3CD/Schedule III (reports plan waves), GSP e-filing, MCA form packs | per existing plans |

**P0 + P1 ≈ 9–10.5 weeks.** A narrower first pilot (one CA firm, 3–5 clients, P0 only) is possible
after about 8 weeks. The checklist can be run from a shared spreadsheet until P1 ships.

---

## 9. Pilot plan

1. **Recruit** two to three CA firms and one to two CS firms. Ask each for 3–5 clients that are
   representative: at least one Tally company with inventory, one service business, one composition
   dealer, and one Pvt Ltd for secretarial.
2. **Agree scope in writing** (§6.5 "out of pilot scope" list): no ITR for individuals or firms, no
   e-filing, no payroll, no 3CD.
3. **Kick-off session (60 min) per firm:** firm setup together, first client onboarded live.
4. **Weeks 1–2:** migration + tie-out for every pilot client. We monitor every failed staging row.
5. **Weeks 3–4:** the monthly cycle on live data (one GST month, one TDS quarter if it falls due), plus
   one board meeting for CS firms.
6. **Weekly 30-min call** per firm: triage feedback, demo fixes.
7. **Exit criteria:** ≥ 90% of clients reach sign-off with tie-out green or explained; zero data-integrity
   defects open; each firm can name the next 10 clients they would move.

---

## 10. Decisions (settled 2026-11-20)

| # | Question | Decision | Effect on the plan |
|---|---|---|---|
| D1 | Pilot scope for income tax | **Companies only (ITR-6).** ITR-3 and ITR-5 are deferred to the next phase (the first item of P2). | No tax build work in P0/P1. Testers are told up front that individual/firm/LLP returns are not in the pilot. Pilot clients needing ITR validation must be companies. |
| D2 | How firm staff reach firm-created client companies | **Firm-managed engagement** (§6.1, the recommended option). | Staff assignment reuses `engagement.py`'s role projection and invariants. New `kind = firm_managed`; both sides firm-controlled; only the firm that created the company can project its own users onto it. The C1–C3 confinement stays intact. A tests/rls test is required before merge. |
| D3 | Source of the tie-out's source-side figures | **Support both:** read closing balances from the Tally export where present, *and* accept an uploaded source TB / outstanding / stock report. | The tie-out (§6.3) takes the upload when one is given and falls back to the export's closing balances; the screen says which source each line was compared against. Tally-only clients can tie out with no extra step; Busy/Marg/Zoho/Excel clients upload a TB. |
| D4 | Pilot data at the end of the pilot | **Kept.** Pilot tenants continue into production. | Pilot runs on infrastructure meant to become production (not a throw-away environment). Backups, tenant export and restore (§6.6) are mandatory from day one, and migrations must stay forward-compatible with pilot data. Pilot terms say data is retained. |
| D5 | Pilot support | **Testers communicate with us directly** (no in-app support channel). | §6.4's "Report an issue" button is reduced to a **"Copy diagnostics"** action: route, client/company, last trace IDs and app version, copied for pasting into the direct conversation. There is no `pilot_feedback` table or notification pipeline. This saves about 3 days in P1. |

Still open (not blocking the build): hosting region/provider for the pilot-that-becomes-production
environment.

---

## 11. POC scope (2026-11-20) — **built**

Built on `feat/practice-onboarding` (migration `0119_practice_clients`). Code:
`backend/app/{models,schemas}/practice.py`, `backend/app/services/practice/` (clients, checklist,
tieout), `backend/app/api/v1/practice.py`, `frontend/src/views/practice/`, `frontend/src/stores/practice.ts`,
`frontend/src/components/practice/PracticeBanner.vue`. Tests: `tests/unit/test_practice_tieout.py` (22),
`tests/rls/test_rls_practice_onboarding.py` (4, under real RLS, as a firm admin who is not a platform
admin). Tester guide: [PRACTICE_POC_TESTER_GUIDE.md](PRACTICE_POC_TESTER_GUIDE.md).


One firm user (the partner, who is System Manager of the firm's company) does everything.
No staff assignment, no MFA, no invites.

| # | Piece | What it does |
|---|---|---|
| 1 | **Practice workspace** (`/practice`, launcher tile) | Firm setup (CA / CS / both: turns on the secretarial module in practice mode); client list with progress |
| 2 | **Add client** | Name, constitution, PAN/GSTIN/CIN, services. Books / GST / TDS / ITR services create a **books company** (existing `create_company`, India CoA, current FY). The secretarial service creates a **managed secretarial entity** in the firm tenant. Both linked from one `practice_clients` row. |
| 3 | **Open client** | Books: switch company into the client and land on its Accounting home. Secretarial: select the client's entity and open Secretarial. A banner on every screen shows which client you are in, with "Back to practice". |
| 4 | **Onboarding & testing checklist** | Per client, generated from its services: setup → data migration → tie-out → feature validation (§7). Items with an automatic probe (company created, accounts present, import done without errors, tie-out passed, GST/tax registration, secretarial directors) turn green by themselves; the rest are marked Pass / Fail / N/A with a note. Every item has a "Go" link into the right screen of the right client. |
| 5 | **Tie-out (POC)** | Upload the source trial balance (CSV or Excel: account name + closing debit/credit, or one signed balance) with an as-of date. Compared ledger by ledger with the client's books via migration mappings, then exact and normalised names. Result: matched / difference / only in source / only in OptiERP, with totals. The latest result feeds the checklist. |

Out of POC: Tally closing-balance fallback (D3 part 2), party/stock/GST tie-outs, PDF certificate,
bulk CSV of clients, hand-over, staff assignment.

---

## 12. Organisations, roles and connections (2026-11-20, for real-firm testing)

**Built** 2026-11-20 on `feat/practice-onboarding` (migration `0120_practice_organisations`).
Backend: `app/services/organisation.py` (sign-up, profiles, team), `app/services/practice/connections.py`,
`app/services/practice/assignments.py`, `app/api/v1/organisation.py`, `POST /auth/signup`. Frontend:
`/signup`, `/getting-started`, `/team`, `/advisors`, and the Practice screens. Tests:
`tests/rls/test_rls_organisations.py` (4, with the real role matrix seeded; disabling the role mirror
makes two of them fail, which proves the widened rung is what they exercise). Tester guide:
[PRACTICE_POC_TESTER_GUIDE.md](PRACTICE_POC_TESTER_GUIDE.md).

Two things found while building that changed behaviour:
* **Consent wording.** The `ledger_write` sentence the business agrees to described the old
  four-doctype rung. It now says what the widened role does (import, record and correct including
  cancel, prepare returns; no delete).
* **Page reload inside a client.** A reload re-issues the token for the user's default company, so a
  partner pressing F5 in a client's books was silently back in the firm's own books. The shell now
  restores the client visit after a reload (`practice.restoreVisit`), except on Practice pages.

Known limits: a connected client's constitution defaults to *company* (edit it on Details if not);
there are no email invites (admins pass on a temporary password) and no forced password change.

Requested: proper RBAC for three kinds of organisation, each with its own onboarding and data
import, plus new-business onboarding, ready for testing with actual firms the next day.

### 12.1 Organisations

Every organisation is a company (tenant). Its **type** is stored in the `organisation_profile` setting:

| Type | Who | Lands on after sign-up |
|---|---|---|
| `business` | An owner running their business on OptiERP (e.g. "A Traders") | **Getting started**: the same checklist, data migration and tie-out as a practice client, run on their own books |
| `ca` / `cs` / `ca_cs` | A practice | **Practice**: their clients |

Self sign-up at `/signup` creates the company, the owner's login (System Manager of that company
only), and the type. It is gated by `SIGNUP_ENABLED`, and by `SIGNUP_CODE` when that is set.

### 12.2 How a practice holds a client

`practice_clients.relationship`:

* `managed`: the client is not on OptiERP. The practice created their books (and/or a managed
  secretarial entity) and holds them. (The §11 POC.)
* `connected`: the client is a business already on OptiERP (like "A"). The practice issues a
  **connection code**, and the business accepts it on its **Advisors** page. Underneath is the
  existing engagement handshake (firm-issued invitation, client picks the entity, client consents).
  Services map to scope: books/GST/TDS/ITR → `accounting` with `ledger_write`, secretarial →
  `secretarial`, both → `both`. The business can end access at any time.
* `self`: the business's own row, which drives its Getting started checklist.

### 12.3 Roles: access profiles over the existing permission matrix

No new permission engine. An **access profile** is a named bundle of existing roles:

| Organisation | Profile | Roles |
|---|---|---|
| Business | Owner | System Manager |
| Business | Accountant | Accounts Manager, Sales Manager, Purchase Manager, Stock Manager |
| Business | Data entry | Accounts User, Sales User, Purchase User, Stock User |
| Business | Company secretary (in-house) | Company Secretary |
| Practice | Partner | System Manager (of the practice) |
| Practice | Staff | Practice Staff (works on **assigned** clients only) |

Staff assignment (partner only) is a projection, like engagements:

* managed books company → `Practice Accountant` role in that company;
* managed secretarial entity → `CS Associate` in the practice plus a `manual` entity-access row, so
  the staff member sees only the entities they are assigned;
* connected client → added to the engagement's granted users and re-projected. The business's
  consent covers the practice; which of the practice's own people do the work is the practice's
  call, and the business sees every name on its Advisors page. Scope and access level stay
  client-only (invariant 1).

`Delegated CA Bookkeeping` (the `ledger_write` rung) is widened from four doctypes to the full
accounting work of an Accounts Manager (Data Migration, GST/TDS returns, income tax, payments,
masters, assets, banking), because a connected CA could otherwise do almost nothing. `Practice
Accountant` gets the same, plus sales, purchase and stock.

## 13. Smoothing pass (2026-11-20): end to end without help

The walkthrough after §12 showed that every piece existed but a tester still got stuck or saw
things they should not. What changed, and why:

### 13.1 Trust problems fixed first

| Found | Fix |
|---|---|
| A new business owner opening **Companies** saw every company on the server (23 in the dev DB: other businesses, CA firms), and could open and **edit** any of them by id. `companies` carries no RLS; the service treated any company's System Manager as the platform admin (the C1–C3 pattern). | `company.list_companies` filters to companies the user holds a role in unless `is_platform_admin`; `get_company_for` gives the same 404 for "no role here" as for "does not exist" (read, update, chart of accounts). Test fails on the old code. |
| Nobody could change their password; team members kept the one their owner typed. | `POST /auth/change-password` (signs out every other session). `users.must_change_password` (migration 0121) is set when a member is added or reset; the router sends them to `/change-password` before anything else. |
| A forgotten password was a dead end (no email). | Team → **Reset password**: a new server-generated temporary password, every session revoked, change forced. Only for accounts whose home company is this organisation, so one organisation cannot take over an account another relies on. |
| A business's accountant had a Getting started tile that failed (Practice Client permission was partner/staff only). | `Accounts Manager` and `Company Secretary` get read/write and `Accounts User` gets read on Practice Client (seed). `assignments.can_see` lets a business's own team see its `self` row; other organisations still see nothing. |

### 13.2 The flow

* **How are you starting?** Sign-up asks a business whether it is moving from other software or
  starting fresh (`source_system`, `none` = fresh). A practice already chose this per client.
* **Two checklists, one engine.** Each item has `start`: `migrate`, `fresh` or both. Fresh
  businesses get bank account, customers and suppliers, products, opening balances (N/A allowed)
  and the first invoice, mostly checked automatically. Migrating ones get import, clean import,
  tie-out and the parity checks. Changing "Data comes from" on Details swaps them.
* **Business details** is the first item: PAN, GSTIN and CIN edited on the Details tab.
  * GSTIN and PAN are format-checked and must agree; a blank PAN is read off the GSTIN.
  * For a managed client or a business's own row they are copied onto the books company, which is
    what GST returns read. A connected business's company record stays the business's own.
  * Identity fields need `Company` write: an owner or partner, not an accountant or staff.
* **Next step** box at the top of every checklist: the first open item, with Go / Pass / N/A.
  Letterhead moved to Books, so the data comes before the cosmetics.
* **Way back**:
  * "Go →" remembers the step (sessionStorage).
  * A business sees a green "Getting started · Now: … ← Back" bar.
  * The practice's blue client bar now also names the step.
* **Getting started** renders in place at `/getting-started` with the business's own menu (no more
  "Practice / Clients" sidebar); the launcher shows "Continue setting up" until the list is done.
* **Landing**: practice users sign in to `/practice`; Team and Advisors are hidden from non-admins.
* "Go →" on the import opens the upload (`/data-migration/imports`), not the statistics page.

### 13.3 Verified

* `tests/rls/test_rls_onboarding_smoothing.py` (4 tests): company isolation (fails on the old
  code), forced change and reset rules, a business team working a fresh checklist and owner-only
  GSTIN that reaches the books company, sign-up tax-id checks.
* **Browser, all 15 checks passed** (`e2e/out/onboarding-smooth/`):
  * **Business starting fresh:** the PAN fills from the GSTIN; the fresh checklist appears; the
    next step and the bar back work; Companies shows one row.
  * **Accountant:** forced to change the password at first sign-in and again after a reset; cannot
    edit the GSTIN.
  * **CA client from Tally:** imports the real Tally fixture, and the import step turns green.
  * **Tie-out:** both party balances match; opening stock and Tally's ₹18,000 opening difference
    show as *only here*.
  * **Staff:** after choosing a password, they land on Practice.

### 13.4 Still open

* ~~**Email:** no invitations or password-reset emails.~~ Closed 2026-12-03 by
  CA_CS_ADVISOR_CONSENT_PLAN.md §17: team members are invited by email and choose their own password;
  "Forgot password?" emails a reset link.
* **No MFA**, and no backup/export for a tester leaving.
* **Connected business:** its constitution defaults to company until edited.
* **Tie-out matches by ledger name.** Party ledgers match because they come in as named
  parties; a renamed group needs the mapping.

## 14. Next: consent links and client-chosen advisors (2026-12-03)

The connection code in §12.2 is replaced on the Practice and Advisors screens. A practice now asks
by email, and the owner consents through the link: Phase 1, built 2026-12-03 (migration 0122).
Still to come: the business picking the services and the practice (Phase 2), and service-shaped
access (Phase 3). See [CA_CS_ADVISOR_CONSENT_PLAN.md](CA_CS_ADVISOR_CONSENT_PLAN.md).
