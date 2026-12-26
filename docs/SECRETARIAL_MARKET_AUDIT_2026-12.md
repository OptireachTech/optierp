# Secretarial module: independent market audit (December 2026)

> **Status:** audit of the code at `e31386d` plus the uncommitted working tree, 2026-12-25. Read-only: nothing was changed.
> Complements [SECRETARIAL_COSEC_GAP_ANALYSIS.md](SECRETARIAL_COSEC_GAP_ANALYSIS.md), which benchmarked one competitor's videos and
> verified "we have it" partly by keyword search. This audit checks the code and the running system, and benchmarks six named products.

**Written for:** the OptiERP product owner and the team deciding what the Secretarial module becomes next.

---

> **Status, 25 December 2026:** C1–C6 and D1–D8, D10 are built, as drafts behind the review gate and uncommitted. D9 and D11 are open. What was built, what is left and in what order: [SECRETARIAL_WORKBENCH_PLAN.md](SECRETARIAL_WORKBENCH_PLAN.md). The findings below are as audited and have not been edited.

## 0. Method, and how far to trust it

| Source | What was done | Limits |
|---|---|---|
| Code | Read the models (49 tables), 38 services (~15.5k lines), 13 API routers, 26 Vue views, and the seed content: 35 compliance rules, 22 document templates, 9 task templates | UI judged from Vue source, not from screens: the shared Playwright browser was held by another session |
| Running system | Logged in as the practice CS on the local stack and read the API only (4 entities, 93 calendar rows, one filing pack) | Demo data, not a real client book |
| Tests | Counted: 99 integration tests in 8 suites, 34 unit tests in 3 suites, plus the RLS harness | **Not re-run for this audit.** The last recorded run (2026-12-23) reported the secretarial regression passing |
| Competitors | Read vendor websites on 2026-12-25 (sources in §12) | Every competitor claim is **vendor marketing**. Nothing was tried. Capterra and GoodFirms refused automated reads, so there are no independent reviews. One vendor (TeamLease RegTech) contradicts itself on MCA integration |
| Law | Checked four rules against secondary sources that cite the gazette notifications (§12) | mca.gov.in blocks automated reads. Confirm each against the notification text before changing code |

Status words used throughout: **Implemented** (in code, reachable from a screen or API), **Partial** (exists but materially short of what the
work needs), **Planned** (written down in our docs, no code), **Missing** (neither).

---

## 1. Verdict: the uncomfortable truths

1. **It is a well-engineered system of record, not yet a CS workbench.** Registers, the compliance calendar, the share-capital ledger and
   the delegation model are real and carefully built. What a practising CS is paid to produce is either skeletal or absent: drafts,
   e-form data, the Board's Report, the AGM pack, secretarial audit reports and certificates. A CS using it today would still draft in Word,
   key e-forms by hand on the MCA portal and run the secretarial audit in Excel.

2. **Four statutory rules are wrong, and all 35 rules are marked `published`.** Small-company limits, DIR-3 KYC frequency and due date,
   MR-3 applicability and the SH-4 stamp-duty rate are out of date or too narrow (§7). The running calendar shows every director with a
   fresh FY 2026-27 KYC row due 30 Sep 2027, a rule that changed on 31 Dec 2025. A unit test pins the superseded ₹4 cr / ₹40 cr
   small-company edge. The reviewer gate exists but did not catch any of this: in the demo database the content was published by a
   placeholder reviewer. **A CS who finds one wrong due date stops trusting the whole calendar.** This is the biggest risk to market readiness.

3. **The template library is about 30,000 characters in total.** There are 22 templates, about one page each. The Board's Report template is
   1,750 characters. It covers financial results, the meeting count and a paraphrased s.134(5) statement: roughly 3 of the 25+ disclosures
   that s.134(3) and Rule 8 require. Competitors advertise 200+ curated resolutions (CimplyFive) and 2,000+ agenda templates (TeamLease).

4. **Minutes and resolutions are typed by hand.** An agenda item carries a free-text resolution box
   ([MeetingDetailView.vue:456](../frontend/src/views/secretarial/MeetingDetailView.vue#L456)). No library supplies the wording. The notice
   lists agenda titles, and the minutes print what was typed. Only five standing items are suggested: three for a board meeting, two for an AGM.
   The most frequent drafting work a CS does is barely automated.

5. **We prepare no e-form data.** The "filing pack" ([filing_pack.py](../backend/app/services/secretarial/filing_pack.py)) is the company
   header, the signatories and an attachment checklist for 17 forms. For MGT-7A on the running system it lists two attachments and nothing
   else. ComplyRelax, Gen CompLaw, Leagully and CimplyFive all claim to prefill the body of MGT-7 / AOC-4 and other forms from records,
   prior-year filings or MCA data. Three of them also claim to push that data into MCA V3. Filing season is where a CS firm's hours go,
   and we save almost none of them.

6. **No demat at all.** The share-capital workflow is entirely physical: certificates, SH-4, distinctive numbers. There is no ISIN, no
   depository, no RTA and no Rule 9A/9B. Since 30 June 2025, private companies that are not small must hold and transfer securities in
   demat. For those clients our transfer flow records something the law no longer permits.

7. **The practice cannot run its business in it.** There is no time capture, no fee per engagement or assignment, no invoicing tie-in
   (the ERP can invoice, but nothing links it) and no request list for collecting client documents. Reminders go by email only, and only to
   the client company's own address, never to the CS or the assigned associate
   ([secretarial_reminders.py:74-79](../backend/app/jobs/secretarial_reminders.py#L74-L79); its docstring promises a fallback the code
   does not have). ComplyRelax bundles billable hours, invoices and a client data-collection link.

8. **Whole practice lines are absent:** secretarial audit (MR-3), MGT-8 certification, the annual secretarial compliance report,
   due-diligence and search reports, incorporation, conversion, name or object change, strike-off, IEPF, FEMA, and all listed-company work
   (SEBI LODR, PIT/SDD). Secretarial audit and certification are a PCS's highest-margin work.

9. **What is genuinely ahead of the market** (§8), going by what competitors publish:
   * figures read from the client's own ledger;
   * client-owned records with consented delegation and hand-over;
   * maker-checker approvals;
   * documents that are versioned and never overwritten;
   * an evidence chain from resolution to SRN to challan;
   * filings raised from events in the records;
   * an applicability engine that says *cannot tell* rather than silently exempting.

   No competitor we read claims the first two.

**Market readiness:** ready for a **supervised pilot** with private-company clients of a CS who expects to draft their own documents and is
told the four rule defects up front. **Not ready to sell** as a replacement for Gen CompLaw-, ComplyRelax- or Leagully-class tools in filing
season, or to any practice with listed clients.

### Maturity by area

Scale: 0 absent · 1 data held · 2 tracked · 3 assisted output · 4 automated output, CS reviews · 5 end to end including filing.

| Area | Score | Why |
|---|---|---|
| Platform (security, audit trail, versioning, tenancy) | 4 | RLS with a dedicated test harness, maker-checker, immutable issued documents, access log |
| Entity, people, registers | 3 | 10 register families with effective dating and Excel export; several statutory registers missing (§6) |
| Compliance calendar | 3 → **2 until §7 is fixed** | Strong engine (FY + event rules, "cannot tell") undermined by wrong content |
| Share capital | 3 | Deep physical-share ledger (allotment, ESOP, bonus, buy-back, transfers, certificates, position as on a date); no demat |
| Document engine | 4 | Block tree, DOCX/PDF/HTML, letterhead choice, re-render from inputs |
| Statutory content (templates, resolutions) | 1 | 22 short templates; no resolution library |
| Meetings and minutes | 2 | Notice-period and gap checks, minute-book numbering, circulation with view tracking; drafting is manual |
| E-filing assistance | 1 | Tracking, evidence chain and attachment checklist; no form data, fees or XBRL |
| MCA data | 1 | Import of MCA exports into snapshots; no fetch |
| Secretarial audit and certification | 0 | — |
| Practice management | 2 | Tasks, checklists, approvals, roster, hand-over; no time, billing or client requests |
| LLP | 1 | Form 8, Form 11, DP KYC and partners' resolution only |
| Listed / SEBI / FEMA | 0 | — |
| AI assistance | 0 | Planned as "fragment slots"; deliberately unbuilt |

---

## 2. What exists: verified inventory

| Capability | Status | Evidence | Notes |
|---|---|---|---|
| Company / LLP master (private, public, OPC, s.8, Nidhi, producer, LLP) | Implemented | [entity.py](../backend/app/models/secretarial/entity.py) | Listed flag exists but drives only two rules |
| Directors, KMP, partners, auditors; appointments with dates | Implemented | [persons.py](../backend/app/models/secretarial/persons.py) | DIN, KYC status per person |
| Registers: members, committees, group, related parties, beneficial owners, auditors, charges, DSC | Implemented | [registers.py](../backend/app/services/secretarial/registers.py) | Data lists with CSV/Excel export; **prescribed form layouts (MGT-1, CHG-7, MBP-2 …) not produced** |
| Share certificates, transfers, distinctive numbers, cap table, position as on a date | Implemented | [capital.py](../backend/app/services/secretarial/capital.py) (1,768 lines) | Physical only (§7 D6) |
| Capital events: rights, private placement, preferential, ESOP grant/exercise, bonus, buy-back, dividend, capital increase | Implemented | `CAPITAL_EVENT_TYPES` in [capital.py model](../backend/app/models/secretarial/capital.py#L51-L68) | Raise PAS-3, SH-7, MGT-14 and SH-8/9/11 calendar rows |
| s.186 limits, entries, headroom, dividend check | Implemented | [s186.py](../backend/app/services/secretarial/s186.py) | No s.180(1)(c) borrowing ceiling, no s.185 director-loan screen |
| Ledger-derived financial facts (turnover, net worth, profit, paid-up, borrowings) | Implemented | [financial_facts.py](../backend/app/services/secretarial/financial_facts.py) | Typed-in fallback for offline clients. Unique in the market |
| Compliance calendar: 24 FY rules + 11 event rules, applicability engine, size overrides | Implemented, **content defects** | [secretarial_compliance_rules.json](../backend/data/seeds/secretarial_compliance_rules.json), [compliance.py](../backend/app/services/secretarial/compliance.py) | §7 |
| Event filings raised from records (DIR-12, INC-22, CHG-1/4, BEN-2, ADT-1, MGT-14 from special resolutions, SH-7) | Implemented | [events.py](../backend/app/services/secretarial/events.py) | MGT-14 is automatic only for special resolutions in signed minutes |
| Reminders | Partial | [secretarial_reminders.py](../backend/app/jobs/secretarial_reminders.py), `RemindersView.vue` (uncommitted) | Email only, to the entity's address only |
| Meetings: board, AGM, EGM, committee, partners; agenda, attendance, quorum default, notice-period and 120-day gap | Implemented | [meeting.py](../backend/app/services/secretarial/meeting.py), [ss_dates.py](../backend/app/services/secretarial/ss_dates.py) | |
| Notice, minutes, attendance generated from the agenda | Partial | [meeting.py:394](../backend/app/services/secretarial/meeting.py#L394), [blocks.py:220](../backend/app/services/secretarial/blocks.py#L220) | Structure only; wording is typed |
| Suggested agenda items | Partial | [meeting_extras.py:36](../backend/app/services/secretarial/meeting_extras.py#L36) | Board: previous minutes, MBP-1, DIR-8. AGM: accounts, auditor. No dividend, rotation or special business |
| Circulating papers and draft agenda; director view tracking and comments | Implemented | [circulation.py](../backend/app/services/secretarial/circulation.py) | Token links, not a director app |
| Circular resolutions with consent links and ratification at the next meeting | Implemented | [circular.py](../backend/app/services/secretarial/circular.py) | |
| Shorter-notice consent, one-page summary, papers zip | Implemented | [meeting_extras.py](../backend/app/services/secretarial/meeting_extras.py) | |
| Minute-book numbering, board and general books separate | Implemented | [ss_dates.py](../backend/app/services/secretarial/ss_dates.py) | |
| Document engine: versioned, re-rendered, DOCX/PDF/HTML, letterhead | Implemented | [documents.py](../backend/app/services/secretarial/documents.py), [render_docx.py](../backend/app/services/secretarial/render_docx.py) | |
| Template library | Partial | [secretarial_content_packs.json](../backend/data/seeds/secretarial_content_packs.json) | 22 templates, ~30k characters in all |
| Appointment bundle (resolution, letter, DIR-2, DIR-8, MBP-1) | Implemented | [appointment_bundle.py](../backend/app/services/secretarial/appointment_bundle.py) | |
| Certified true copies with issue log and email | Implemented | [ctc.py](../backend/app/services/secretarial/ctc.py) | |
| Filing record: SRN, challan, reject/resubmit, duplicate-SRN refusal, evidence chain | Implemented | [filings.py](../backend/app/services/secretarial/filings.py) | |
| Filing pack | Partial | [filing_pack.py](../backend/app/services/secretarial/filing_pack.py) | Header, signatories, attachment checklist; **no field data, fee or late fee** |
| Annual review sheet (one FY on one sheet, flags first) | Implemented | [review_sheet.py](../backend/app/services/secretarial/review_sheet.py) | Good foundation for the form data sheets in §9 |
| Director KYC tracker | Implemented, **wrong rule** | [kyc_tracker.py](../backend/app/services/secretarial/kyc_tracker.py) | Reads the annual 30 Sep row |
| MCA data: import of company-master and director-data exports into snapshots | Partial | [mca.py](../backend/app/services/secretarial/mca.py) | `source="provider"` reserved; nothing writes it |
| Practice: clients, engagements, delegation, consent, hand-over, roster | Implemented | [engagement.py](../backend/app/services/secretarial/engagement.py), [ownership.py](../backend/app/services/secretarial/ownership.py) | Unique in the market |
| Tasks with 9 checklist templates; maker-checker approvals for 6 actions | Implemented | [tasks.py](../backend/app/services/secretarial/tasks.py), [approvals.py](../backend/app/services/secretarial/approvals.py) | |
| Client portal | Partial | [client_portal.py](../backend/app/services/secretarial/client_portal.py) | Read-only overview and documents; client cannot upload or answer requests |
| Statutory content review (named reviewer publishes rules and templates) | Implemented | [content.py](../backend/app/services/secretarial/content.py) | Process gap: §7 D11 |
| AI drafting at declared fragment slots | Planned | [SECRETARIAL_GAP_AND_PLAN.md](SECRETARIAL_GAP_AND_PLAN.md) | |
| E-signature | Planned | same | Needs a provider |
| WhatsApp reminders | Planned | same | |
| Licensed MCA data provider | Planned | [mca.py](../backend/app/services/secretarial/mca.py) docstring | |
| Listed-company (SEBI LODR) desk | Planned (undecided) | [SECRETARIAL_COSEC_GAP_ANALYSIS.md](SECRETARIAL_COSEC_GAP_ANALYSIS.md) #17 | |
| Demat, XBRL, e-form field data, fee calculator, secretarial audit, MGT-8, due diligence, incorporation, closure, conversions, IEPF, FEMA, postal ballot, e-voting, VC, MGT-11 proxy, explanatory statement, time and billing | Missing | grep across services, models, seeds and views: no hits | |

Work in flight and uncommitted: s.186 resolution amount (migration 0141), the reminders screen, compliance and filing-pack changes. Ten
files, +351 / −36 lines.

---

## 3. Market benchmark: what established products offer

Six products, chosen because each publishes enough to compare. All claims are from vendor pages read on 2026-12-25.

| Product | Model and price (as published) | Headline capabilities claimed |
|---|---|---|
| **Gen CompLaw** (SAG Infotech, since 1999) | Installed software; ₹20,000 install + ₹9,000 a year for updates; AI add-on by API hits | "approximately 70–75" of the 100+ MCA V3 e-forms with validation; prefill of company and director master data; LLP forms 3, 4, 8, 11, 12, 15; director, auditor and CARO reports; resolution, minute and agreement masters; auto-prepared notices, agendas, minutes, attendance sheet and proxy form; registers including MGT-1, CHG-7, SH-2, MBP-3, MBP-4, BEN-3; DIR-3 KYC tracker; bulk SMS and email; "Import Financial Data from PDF/Word Using AI"; separate XBRL product |
| **ComplyRelax** | Cloud; tiers by client count (10–100 clients), AI and non-AI plans, roughly ₹3,000 to ₹85,000 | AOC-4 (incl. CFS, XBRL), MGT-7/7A, ADT-1/2/3, CSR-2 and charge forms; CIN/DIN master and charge-index fetch; reuse of last year's forms; AI reads financial statements, audit report and board report; "we push data to MCA via professional login. Just download, affix DSC, and submit"; board report from financials; DSC expiry; MCA transaction tracking; client link to collect information, imported into forms; billable hours and invoices; task manager |
| **Leagully** | Cloud; ₹4,000 to ₹20,000 a year for 10 to 100 companies | Live MCA master sync; AI prefill from uploaded balance sheet, board report and auditor report; "Automated MCA submission" with OTP in-app; "31 MCA & LLP forms with built-in fee and late-fee logic"; SRN saved per company; registers; resolutions and minutes from templates; bulk DIR-3 KYC. **No independent track record found** |
| **TeamLease RegTech RegAuto-Secretarial** (corporate and PCS editions) | Quote; PCS edition "3 Months FREE", plans of 10–100 entities | "2,000+ agenda templates with legal guidance"; VC via Zoom, Webex or Teams with transcript and summary; directors approve, disapprove or defer each item in a web/Android/iOS app; registers that "update themselves"; Board's Report "checked against Sec. 134"; LODR features (committee composition, PIT disclosures, pre-clearance); "AI drafts the minutes language"; e-signature; ISO 27001, SOC 2. PCS page claims MCA V3 forms "generated and uploaded", **but its own FAQ says it is "not integrated with the MCA portal"** |
| **CimplyFive BLISS** | Quote; "over 100 corporate groups and professional services firms" | SS-compliant agenda and minutes; "200+ curated but editable resolutions"; registers and returns linked to resolutions; prefilled MGT-7, PAS-3, ADT-1, DIR-12, CHG-1, CHG-4; BLISS LISTED for equity and debt-listed companies; "Penalty for non-compliance quantified"; SOC 2, ISO 27001 |
| **Complinity** | Not stated | Notices and agendas from a standard agenda and resolution library; "100+ event-based compliances"; CTCs; Register of Directors, Register of Members, DIR-8, DIR-2 and MBP-1 in printable format; MIS reports |

Also seen: CSync (practice operations with tasks, approval chains and invoices, ₹1,600 a month, per an aggregator listing), board portals
(Diligent and others) used by large listed companies, and several SDD vendors for insider-trading compliance. ICSI/NSE material says an SDD
hosted by a third-party vendor counts as outsourced and non-compliant, so a listed desk would need an on-premises option. Third-party Chrome
extensions also exist that fill MCA V3 web forms from a CS's own data while the CS is logged in.

**CoSecOffice**, the product the earlier gap analysis used, could not be found on the open web. Treat that analysis as evidence about one
product's videos only.

**The market's centre of gravity:** cheap (₹4k–₹85k a year), cloud, and judged on **how many e-forms it fills and how much drafting it
removes**. AI extraction from financial statements into AOC-4/MGT-7 became a standard claim in 2025–26. Board-portal depth (VC, director
apps, voting) is the enterprise and listed segment.

---

## 4. Competitor-wise feature comparison

✓ claimed / implemented · ~ partial · ✗ missing (ours) · — not claimed on the pages read (which is **not** proof of absence).
The OptiERP column is verified in code; every other column is vendor claims.

| Capability | OptiERP | Gen CompLaw | ComplyRelax | Leagully | TeamLease RegAuto | CimplyFive BLISS |
|---|---|---|---|---|---|---|
| E-form field prefill from records | ✗ header only | ✓ 70–75 forms | ✓ annual + charge | ✓ 31 forms | ~ conflicting | ~ 6 forms |
| Push data to MCA V3 / submission assist | ✗ | ~ "direct login" | ✓ | ✓ | ~ conflicting | — |
| Fee and late-fee computation | ✗ | — | — | ✓ | — | ~ penalty quantified |
| MCA master data | ~ import of export | ✓ prefill | ✓ fetch | ✓ sync | ✓ (PCS) | — |
| AI extraction from financial statements | ✗ | ✓ add-on | ✓ | ✓ | — | — |
| XBRL | ✗ | ✓ separate product | ~ form only | ✓ AOC-4 XBRL | — | — |
| Resolution / agenda library | ~ 22 templates, not insertable | ✓ masters | ✓ | ✓ | ✓ 2,000+ | ✓ 200+ |
| Board's Report drafting | ~ skeleton | ✓ | ✓ from financials | — | ✓ s.134 check | — |
| Minutes drafted from agenda | ~ structure only | ✓ | ✓ | ✓ | ✓ AI | ✓ |
| Proxy form, explanatory statement | ✗ | ✓ proxy | — | — | — | — |
| Statutory registers in prescribed format | ~ 10 families, lists only | ✓ incl. MBP-3/4, SH-2 | ✓ | ✓ | ✓ | ✓ |
| Director app, VC, item-wise voting | ~ view links and consents | — | — | — | ✓ | ~ paperless meetings |
| Compliance calendar with applicability | ✓ (content defects) | ✓ | ✓ | ✓ | ✓ | ✓ |
| Filings raised by events in the records | ✓ | — | — | — | ✓ from agenda | ✓ from resolutions |
| Share capital depth | ✓ physical only | ~ | — | — | — | — |
| Demat / ISIN / PAS-6 | ✗ | — | — | ~ PAS-6 form | — | — |
| LLP | ~ 8, 11, KYC | ✓ 6 forms | — | ✓ | — | — |
| SEBI LODR / PIT | ✗ | — | — | — | ✓ | ✓ |
| Tasks and checklists | ✓ | — | ✓ | — | ✓ ATR | ✓ |
| Time tracking and billing | ✗ | — | ✓ | — | — | — |
| Client data collection | ✗ (read-only portal) | — | ✓ link into forms | — | — | — |
| Maker-checker approvals | ✓ | — | ~ roles | — | — | — |
| Client-owned data, delegation, hand-over | ✓ | — | — | — | — | — |
| Thresholds from the client's ledger | ✓ | — | — | — | — | — |
| DSC register and expiry | ✓ | — | ✓ | — | — | — |
| E-signature | ✗ planned | — | — | — | ✓ | — |
| Bulk SMS / WhatsApp | ✗ email only | ✓ SMS + email | ~ email | — | — | — |
| Published security certification | — | — | — | ISO 27001 claimed | ISO 27001, SOC 2 | SOC 2, ISO 27001 |

---

## 5. Practical utility: does it help a CS do professional work?

A practising CS's year, job by job. "Automation" is the share of the job's effort the module removes, as a judgement from the code, not a
measurement.

| Job | What the module does | What the CS still does by hand | Automation |
|---|---|---|---|
| Annual filing season (AOC-4, MGT-7/7A, ADT-1, DPT-3, MSME-1, DIR-3 KYC) | Calendar, review sheet, attachment checklist, SRN and challan record | Every field of every form; XBRL; fees; reconciling shareholding and meetings into MGT-7 | **Low** |
| Board meetings (4 a year per client) | Notice-period and gap check, agenda, attendance, notice/minutes skeleton, circulation, minute-book number, papers zip | All resolution and minutes wording; interested-director handling; action-taken follow-up | **Low–medium** |
| AGM / EGM | Notice skeleton with ordinary business list; attendance | Explanatory statement, special business, proxy form, route map, VC/e-voting notes, Board's Report (beyond 3 headings), scrutiniser, results | **Low** |
| Event work (director change, RO shift, allotment, transfer, charge) | Raises the right filing on the calendar; appointment bundle; PAS-3 / SH-7 / MGT-14 drafts on the calendar; registers updated by the event | The e-forms; most resolutions; demat steps | **Medium** |
| Statutory registers | Kept as a by-product of events and entries | MBP-3, MBP-4, SH-2/3/6/10, debenture and deposit registers; prescribed print formats | **Medium–high** for what exists |
| Secretarial audit (MR-3), MGT-8, annual secretarial compliance report, certificates | Nothing specific; the evidence chain is raw material | All of it | **None** |
| Due diligence, ROC search, incorporation, conversion, closure | Nothing | All of it | **None** |
| Listed-company work | Nothing | All of it | **None** |
| Running the practice | Tasks, checklists, approvals, roster, client hand-over | Time, fees, invoicing, chasing client documents, reminding staff | **Low–medium** |

**Honest answer to "workbench or tracker?"** Today it is mainly a set of statutory registers, a compliance calendar, a task list and a
tracker, with a good document engine that has little content behind it. The registers and the capital ledger are better structured than
much of the market. The professional output is not. The module tells a CS **what** is due and **whether the records support it**. It does
little of the **work** of producing what is due.

---

## 6. Feature-by-feature gap analysis

Priority: **C** critical, **H** high, **F** future (§9). Effort: S = days, M = 1–3 weeks, L = more. "Market" names who claims it.

### 6.1 Drafting and documents

| Gap | Status | Market | Priority | Effort |
|---|---|---|---|---|
| Resolution and agenda library (board, general, committee; ordinary and special; with notes) insertable into the agenda, flowing into notice, minutes, CTC and MGT-14 | Missing | TeamLease 2,000+, CimplyFive 200+, Gen CompLaw, Complinity | C | L (content) + M (code) |
| Board's Report builder covering s.134(3) and Rule 8, with AOC-1 and AOC-2 annexures and data drawn from registers and ledger | Partial (skeleton) | TeamLease, ComplyRelax, Gen CompLaw | H | L |
| AGM/EGM pack: explanatory statement (s.102), special business, MGT-11 proxy, attendance slip, route map, VC/OAVM and e-voting notes | Partial | Gen CompLaw (proxy) | H | M |
| Minutes: per-item interested directors, leave of absence, dissent, "noted" vs "resolved" | Missing | TeamLease | H | M |
| Prescribed register print formats (MGT-1, MBP-2, MBP-4, CHG-7, SH-2/3/6/10) | Missing | Gen CompLaw, TeamLease, Complinity | H | M |
| AI drafting behind the reviewer gate | Planned | TeamLease, ComplyRelax, Gen CompLaw | F | M |
| E-signature for consents, attendance and minutes | Planned | TeamLease | F | M |

### 6.2 Filing

| Gap | Status | Market | Priority | Effort |
|---|---|---|---|---|
| Form data sheets for MGT-7/7A, AOC-4, ADT-1, DIR-3 KYC Web, DPT-3, MSME-1: every field in portal order, from records, with validation and a missing list | Missing | ComplyRelax, Gen CompLaw, Leagully, CimplyFive | C | L |
| Same for event forms: DIR-12, PAS-3, SH-7, CHG-1/4, INC-22, MGT-14 | Missing | CimplyFive, Leagully | H | M |
| Fee and late-fee calculator (authorised capital slabs, additional fee per day) | Missing | Leagully | C | S |
| Data from financial statements into AOC-4 (upload or ledger) | Missing (ledger link exists) | ComplyRelax, Leagully, Gen CompLaw | H | M |
| XBRL | Missing | Gen CompLaw, Leagully | F (partner) | L |
| Assisted entry into MCA V3 (browser extension, user logged in, user submits with own DSC) | Missing | ComplyRelax, Leagully, Chrome extensions | F | M + legal review |
| MCA master data and filing index from a licensed provider | Planned | most competitors fetch | H | M + contract |

### 6.3 Statutory coverage

| Gap | Status | Market | Priority | Effort |
|---|---|---|---|---|
| Fix the rule defects in §7 | Defect | — | C | S |
| Demat: ISIN, holding mode, RTA/depository, PAS-6, Rule 9A/9B, block physical transfer where demat is mandatory | Missing | Leagully (PAS-6) | C | M |
| s.180(1)(c) borrowing ceiling, s.185 director-loan screen | Missing | CoSecOffice videos | H | S |
| MGT-8 obligation and certificate | Missing (task note only) | — | H | S |
| Event packs: name change (INC-24), object/AoA change, conversion, ADT-3, STK-2, IEPF, INC-20A | Missing | Leagully (INC-20A) | H | M |
| LLP events: Form 3, 4, 15; LLP agreement drafting | Missing | Gen CompLaw | H | M |
| SEBI LODR (Reg 29/30, shareholding pattern, Reg 24A report), PIT/SDD | Missing | TeamLease, CimplyFive | F (segment decision) | L |
| FEMA (FC-GPR, FC-TRS, FLA return) | Missing | CoSecOffice videos | F | M |

### 6.4 Practice

| Gap | Status | Market | Priority | Effort |
|---|---|---|---|---|
| Reminders to people (assignee, reviewing CS, client contact), daily digest | Partial | most | C | S |
| Client request lists with upload link that lands in the records | Missing | ComplyRelax | H | M |
| Time capture on tasks, fee per assignment, invoice through the ERP | Missing | ComplyRelax, CSync | H | M |
| Secretarial audit workbench: MR-3 checklist from the records, observations, draft report | Missing | — (no competitor page read claims it; it is a market opening) | H | L |
| Workload and deadline view per associate | Partial (task board counts) | TeamLease ATR, ComplyRelax | H | S |

---

## 7. Correctness defects found

| # | Defect | Where | Law today | Effect |
|---|---|---|---|---|
| D1 | Small-company limits ₹4 cr paid-up / ₹40 cr turnover | [compliance.py:63-64](../backend/app/services/secretarial/compliance.py#L63-L64); pinned by [test_secretarial_size_rules.py:32](../backend/tests/unit/test_secretarial_size_rules.py#L32) | ₹10 cr / ₹100 cr from 1 Dec 2025 (G.S.R. 880(E)) | Companies between the limits are told to file MGT-7, not MGT-7A, and lose small-company relief |
| D2 | Small companies get the "four board meetings" rule; the two-meeting relief is OPC-only | seed rules, applicability `classes: ["opc"]` | s.173(5): one meeting in each half-year for OPC, small and dormant companies | False obligation for every small company |
| D3 | DIR-3 KYC annual, due 30 Sep | seed `DIR-3-KYC`, `LLP-KYC`; [kyc_tracker.py](../backend/app/services/secretarial/kyc_tracker.py) | Once every three years, due 30 June, single DIR-3 KYC Web form, from 31 Mar 2026 (G.S.R. 943(E), 31 Dec 2025); within 30 days of a change | Running system shows a FY 2026-27 row due 30 Sep 2027 for every entity; directors who filed for FY 2025-26 owe nothing for FY 2026-27 and FY 2027-28 |
| D4 | MR-3 applies to listed companies only | seed `MR-3` | Rule 9: also public companies with paid-up ≥ ₹50 cr or turnover ≥ ₹250 cr, and any company with bank/PFI borrowings ≥ ₹100 cr | Missed obligation, and missed work, for exactly the clients a PCS audits |
| D5 | SH-4 notes say stamp duty "0.25% … Article 62(a)" | [secretarial_content_packs.json:546](../backend/data/seeds/secretarial_content_packs.json#L546) | 0.015% since 1 July 2020 | Printed into board papers |
| D6 | No demat; physical transfer allowed for every company | capital model and services | Rule 9B: private companies not small on 31 Mar 2023, demat from 30 June 2025; Rule 9A for unlisted public | Records a transfer the law no longer permits for in-scope clients |
| D7 | XBRL test omits Indian subsidiaries of listed companies and companies on Ind AS | [compliance.py:114-126](../backend/app/services/secretarial/compliance.py#L114-L126) | XBRL Rules 2015, r.3 (verify against the text) | Misses XBRL for those clients |
| D8 | Reminders only to the entity's email; docstring claims a tenant fallback that does not exist | [secretarial_reminders.py:74-79](../backend/app/jobs/secretarial_reminders.py#L74-L79) | — | A client with no email on file gets no reminders, and the CS never gets any |
| D9 | Demo data: Kestrel shows **both** MGT-7 and MGT-7A overdue for FY 2025-26 although its figures cross the CSR threshold | running system, read via API | — | Cause not traced. Likely a row not retired when applicability changed; check before a demo |
| D10 | Board's Report s.134(5) statement is paraphrased into one paragraph and drops "true and fair view", "safeguarding the assets … preventing and detecting fraud" and "material departures" | `directors-report` template | s.134(5)(a)–(f) | A CS will rewrite it; risky if not |
| D11 | All 35 rules are `published` in the demo database by a placeholder reviewer; no "law as at" date on any rule or template | content review | — | The gate gives assurance it has not earned |

---

## 8. Competitive positioning

**Where we are ahead** (going by competitor pages, not trials):

* **ERP-native facts.** CSR, XBRL, small-company and s.186 tests read the client's own ledger. Standalone tools ask for the numbers or
  extract them from uploaded PDFs.
* **Client-owned records with consented delegation and hand-over.** Every competitor read is firm-centric.
* **Audit-grade engineering:** row-level security with its own test harness, maker-checker, immutable issued documents, a numbered minute
  book, and an evidence chain from resolution to SRN to challan.
* **Event-driven calendar** raised by the records rather than by a user starting a wizard. CimplyFive and TeamLease claim something similar
  from resolutions and agendas.
* **"Cannot tell" applicability:** a missing figure never exempts a company.

**Where we are behind:** everything that produces the CS's billable output (forms, drafts, reports, audits); the volume and currency of
statutory content; MCA connectivity; listed-company work; price transparency and self-serve trial.

**Where that leaves us.** Today: a strong **secretarial system of record inside an ERP**, for a business that keeps its books in OptiERP
and whose CS is willing to work there. It is **not** a standalone PCS product that would win a firm away from Gen CompLaw, ComplyRelax or
Leagully. Those cost ₹4,000–₹85,000 a year and fill e-forms, which we do not.

**The defensible wedge** is "the CS works where the client's books are." Competitors cannot easily copy ledger access, consented
delegation and client-owned records. But the wedge only pays if the CS can do the actual work there: drafting and form data first.
Building more governance machinery (more approval types, more delegation variants) adds to a lead the market does not pay for.

---

## 9. Prioritised recommendations

### Critical: before the next CS evaluation or any sale

| # | Recommendation | Why |
|---|---|---|
| C1 | Fix D1–D8. Add one test per rule that names its notification, and replace the test that pins ₹4 cr / ₹40 cr | Trust. One wrong date discredits the calendar |
| C2 | Content currency process: a "law as at" date and source on every rule and template; a named, real CS owner; a monthly check of MCA notifications and ICSI updates; release notes to users | D11. TeamLease says legal updates reach users "within 24 hours" |
| C3 | Resolution and agenda library, first 100–150 most-used items, reviewed by a CS; insert into the agenda; wording flows into notice, minutes, CTC and the MGT-14 trigger | The largest daily time saving; every competitor has it |
| C4 | Form data sheets for the annual six (MGT-7/7A, AOC-4, ADT-1, DIR-3 KYC Web, DPT-3, MSME-1), plus fee and late-fee calculator. Build on the review sheet: field-by-field, portal order, validation, copy per field | Filing season is where the hours are |
| C5 | Demat: ISIN per class, holding mode per member, RTA/depository details, PAS-6, block physical transfer where demat is mandatory | D6 is a legal-correctness gap, not a feature |
| C6 | Reminders to people: assignee and reviewing CS by default, client contact optionally; daily digest | D8; a CS needs to be reminded, not only the client |

### High priority: to become a workbench

| # | Recommendation |
|---|---|
| H1 | Board's Report builder: full s.134(3) / Rule 8 checklist with data from registers and ledger (deposits, s.186, RPT/AOC-2, CSR annexure, meetings, director and KMP changes, auditor remarks, annual-return link, POSH, AOC-1) |
| H2 | AGM/EGM pack: explanatory statement, special business, MGT-11, attendance slip, route map, VC/OAVM and e-voting notes, scrutiniser report, results |
| H3 | Secretarial audit workbench: MR-3 checklist driven by the records and the evidence chain, an observations log, a draft report; then MGT-8. No competitor page read claims this, so it is a real opening, and our evidence chain is the natural base |
| H4 | Event-form data sheets (DIR-12, PAS-3, SH-7, CHG-1/4, INC-22, MGT-14) and AOC-4 figures from the ledger |
| H5 | Licensed MCA data provider behind the reserved `provider` source: master data and the filing index, reconciled against our calendar. No scraping |
| H6 | Client request lists with an upload link that lands documents and figures in the records |
| H7 | Time capture on tasks and fees per assignment, invoiced through the ERP's selling module, which no standalone competitor can match |
| H8 | Missing registers and prescribed print formats (MBP-3, MBP-4, SH-2, SH-3, SH-6, SH-10, debenture holders, deposits); s.180(1)(c) and s.185 screens; MGT-8 obligation |
| H9 | Event packs: INC-24, object and AoA change, conversion, ADT-3, STK-2, IEPF, INC-20A; LLP Forms 3, 4, 15 |

### Future enhancements

| # | Recommendation |
|---|---|
| F1 | AI behind the reviewer gate: minutes from notes, resolution variants, Board's Report narrative, extraction from financial statements. Revisit the "no AI drafting" stance: four of six competitors now sell AI. Our version can differ by being grounded in the records, citing them, and never final without a CS |
| F2 | E-signature for consents, attendance and minutes; a director-facing app |
| F3 | Assisted entry into MCA V3 from our data sheets (browser extension, user logged in, user submits with own DSC), after legal review of MCA terms |
| F4 | XBRL by partnership rather than build |
| F5 | Listed-company desk (Reg 29/30 clock, shareholding pattern, Reg 24A report, PIT/SDD with on-premises hosting), only if listed clients are a target |
| F6 | FEMA (FC-GPR, FC-TRS, FLA), VC integration and item-wise voting, group dashboard |

---

## 10. Roadmap: from tracker to workbench

Each phase has an exit test that a practising CS runs on real client data. A phase is not done because the code is merged.

| Phase | Scope | Exit test |
|---|---|---|
| **0. Trust** (2 weeks) | C1, C2, C6; investigate D9 | A practising CS reviews every rule and template, signs off by name, and finds no known-wrong rule. The calendar for 10 real clients matches the CS's own tracker |
| **1. Drafting** (6–8 weeks) | C3 (first 100 items), H2, H1 v1, minutes improvements | A CS prepares a full board-meeting pack and an AGM pack for a private company without opening Word, on 3 real clients; time recorded against their current method |
| **2. Filing season** (6–8 weeks) | C4, C5, H4, H6 | AOC-4 and MGT-7 for a private company prepared from the module, with the count of fields still typed at the portal recorded; target under 10% |
| **3. Practice** (8–10 weeks) | H3 v1, H7, H8, H9 | A PCS firm runs one quarter of its work (tasks, billing, one secretarial audit) in the product |
| **4. Reach** (later) | H5, F1–F6 by segment decision | Decided per segment |

**Stop or slow:** new governance machinery (approval types, delegation variants, access tooling) until Phase 2 exits. The engineering lead is
already larger than the market rewards; the content and drafting gap is what loses evaluations.

**Measure:** hours per board-meeting pack; hours per annual filing per company; share of e-form fields prefilled; wrong-rule incidents
reported by users; how many clients a CS manages per seat.

---

## 11. Decisions the owner needs to make

1. **Segment:** PCS firms as a standalone product, SMEs already on OptiERP with their CS invited in, or listed companies? The roadmap above
   assumes the second, with PCS firms as a follow-on. Listed clients change the priority of F5 entirely.
2. **AI stance:** keep "no AI drafting", or build F1 behind the reviewer gate? The market has moved.
3. **Content ownership:** who is the named CS accountable for statutory content, and is that a paid role or a partner firm?
4. **MCA data budget:** pay a licensed provider (H5), or stay on export import?
5. **Pricing:** standalone competitors sit at ₹4,000–₹85,000 a year. Bundle with the ERP, or price against them?

---

## 12. Sources

Competitors (vendor pages, read 2026-12-25):
[Gen CompLaw](https://saginfotech.com/GenCompanye-filer.aspx) ·
[Gen CompLaw list page](https://www.saginfotech.com/complaw.aspx) ·
[ComplyRelax home](https://complyrelax.com/) ·
[ComplyRelax features](https://complyrelax.com/features.php) ·
[ComplyRelax annual filing and pricing](https://complyrelax.com/AnnualFiling.php) ·
[ComplyRelax charges](https://complyrelax.com/charge-management-tool.php) ·
[Leagully](https://leagully.com/) ·
[Leagully pricing](https://leagully.com/pricing) ·
[TeamLease RegAuto PCS](https://teamleaseregtech.com/product-services/regauto-secretarial-pcs/) ·
[TeamLease RegAuto corporate](https://teamleaseregtech.com/product-services/secretarial-management-software/) ·
[TeamLease FAQ](https://teamleaseregtech.com/faqs/) ·
[CimplyFive BLISS](https://www.cimplyfive.com/bliss/) ·
[CimplyFive](https://www.cimplyfive.com/) ·
[Complinity](https://complinity.com/secretarial-compliance-software/) ·
[CSync listing](https://softwarefinder.com/legal/csync) ·
[ICSI/NSE on SDD hosting](https://www.icsi.edu/media/webmodules/25082022_SDD_NSE.pdf) ·
[AdunaData MCA extension](https://chromewebstore.google.com/detail/adunadata-extension/cjnpgokbcdifjfpjmibjgbkjlhiaoihj)

Law (secondary sources citing the notifications; confirm against the gazette):
[Small company, LiveLaw](https://www.livelaw.in/news-updates/mca-redefines-small-company-criteria-raises-paid-up-capital-cap-to-rs-10-crore-and-turnover-cap-to-rs-100-crore-312404) ·
[Small company, Taxmann](https://www.taxmann.com/post/blog/mca-raises-small-company-thresholds-to-rs-10-cr-capital-and-rs-100-cr-turnover) ·
[DIR-3 KYC, ICAI](https://www.icai.org/post/clcgc-director-kyc-compliance-02012026) ·
[DIR-3 KYC, LiveLaw](https://www.livelaw.in/amp/ibc-cases/mca-introduces-three-year-cycle-for-director-kyc-compliance-516857) ·
[DIR-3 KYC, TaxGuru](https://taxguru.in/corporate-law/kyc-filed-3-years-wef-31-march-2026.html) ·
[Secretarial audit applicability, TaxGuru](https://taxguru.in/company-law/applicability-secretarial-audit.html) ·
[Secretarial audit, ICSI](https://icsi.edu/media/filer_public/9f/64/9f6474d8-bbc7-4157-9a0d-fc6780318679/secretarial_audit_-_practical_nuances.pdf) ·
[Stamp duty on physical transfers](https://legal-wires.com/lex-o-pedia/stamp-duty-physical-share-transfer/) ·
[Demat Rule 9B extension, JSA](https://www.jsalaw.com/newsletters-and-updates/jsa-prism-corporate-february-2025-2/) ·
[Rule 9B ongoing obligations, Mondaq](https://www.mondaq.com/india/securities/1826004/dematerialisation-of-private-company-shares-under-rule-9b-is-your-company-truly-compliant) ·
[MCA V3 Lot 3 forms](https://taxguru.in/company-law/mca-v3-lot-3-forms-to-go-live-from-july-14-2025.html)
