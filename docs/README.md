# OptiReach docs

Maps and build plans for agents and humans. High-level handoff lives in
[`../PROJECT.md`](../PROJECT.md); detail lives here.

## Cursor agent plans (recent)

Archived Cursor `.plan.md` briefs → **[`plans/`](plans/README.md)**.

## Module gap & build plans

| Doc | Topic |
|-----|--------|
| [MANUFACTURING_GAP_AND_PLAN.md](MANUFACTURING_GAP_AND_PLAN.md) | Manufacturing parity + planning USP (Phases 0–9) |
| [TAXATION_ARCHITECTURE.md](TAXATION_ARCHITECTURE.md) | Income Tax — statutory catalogue, kernel, filings, Tax Workspace (engineers) |
| [INCOME_TAX_USER_GUIDE.md](INCOME_TAX_USER_GUIDE.md) | Income Tax — plain-language how-to, glossary, use cases (everyone) |
| [INDIA_COMPLIANCE_GAP_AND_PLAN.md](INDIA_COMPLIANCE_GAP_AND_PLAN.md) | GST / TDS / e-invoice / GSP |
| [ACCOUNTING_GAP_AND_PLAN.md](ACCOUNTING_GAP_AND_PLAN.md) | Accounts module (+ [`accounting/`](accounting/) sub-guides) |
| [STOCK_GAP_AND_PLAN.md](STOCK_GAP_AND_PLAN.md) | Stock / inventory |
| [ASSETS_GAP_AND_PLAN.md](ASSETS_GAP_AND_PLAN.md) | Assets |
| [ASSETS_ERPNEXT_PARITY_PLAN.md](ASSETS_ERPNEXT_PARITY_PLAN.md) | Assets parity follow-ons |
| [BUYING_GAP_REPORT.md](BUYING_GAP_REPORT.md) | Buying gaps |
| [SELLING_GAP_REPORT.md](SELLING_GAP_REPORT.md) | Selling gaps |
| [SELLING_BUYING_PARITY.md](SELLING_BUYING_PARITY.md) | Selling ↔ Buying parity |
| [DATA_MIGRATION.md](DATA_MIGRATION.md) | Data migration — sources (Tally XML, Excel from any system), entity/group/voucher mapping reference (engineers) |
| [DATA_MIGRATION_HOW_IT_WORKS.md](DATA_MIGRATION_HOW_IT_WORKS.md) | Data migration — plain-language walkthrough (everyone) |
| [migration/TEST_DATA_SOURCES.md](migration/TEST_DATA_SOURCES.md) | Data migration — where to get Tally / Busy / Zoho / Marg sample data, what's downloaded in `migration/test-data/`, and how to turn it into real exports (testers) |
| [migration/TALLY_FIELD_MAPPING.md](migration/TALLY_FIELD_MAPPING.md) | Data migration — every TallyPrime Excel template column and the OptiERP column it lands in (or why not), wizard settings for Tally's free-form layouts, and the 48-file end-to-end run (engineers, testers) |
| [SECRETARIAL_GAP_AND_PLAN.md](SECRETARIAL_GAP_AND_PLAN.md) | Company Secretarial & Governance (Phases 0–4 built; 5–6 not started) |
| [SECRETARIAL_VERIFY.md](SECRETARIAL_VERIFY.md) | Secretarial — hand verification + demo logins |
| [SECRETARIAL_MARKET_AUDIT_2026-12.md](SECRETARIAL_MARKET_AUDIT_2026-12.md) | Secretarial — independent market audit against six Indian CS products: verified inventory, rule defects, gap analysis, prioritised roadmap (product owner) |
| [SECRETARIAL_WORKBENCH_PLAN.md](SECRETARIAL_WORKBENCH_PLAN.md) | Secretarial — what was built against the audit (C1–C6), remaining gaps by phase with exit tests, owner decisions |
| [OCR.md](OCR.md) | OCR line-item extraction (scanned invoice / PO → grid) |
| [DOCUMENT_CAPTURE_AND_EXTRACTION_PLAN.md](DOCUMENT_CAPTURE_AND_EXTRACTION_PLAN.md) | Photo/upload of any business document → draft entry + scan linked to the record; Cloudflare Clairic evaluation, intake inbox, doc-type registry, privacy gates, phases (design only) |

## Product / architecture

| Doc | Topic |
|-----|--------|
| [DATA_PRIVACY_ARCHITECTURE.md](DATA_PRIVACY_ARCHITECTURE.md) | Tenant isolation, data-sensitivity tiers, RBAC/CA-CS delegation, document & OCR/AI governance, machine identity, vendor trust (engineers) |
| [PRIVACY_IMPLEMENTATION_PLAN.md](PRIVACY_IMPLEMENTATION_PLAN.md) | Execution phases, CI enforcement gates, data-principal-rights workstream, DPDP alignment map |
| [REPORTS_CA_CS_TAX_GST_GAP_AND_PLAN.md](REPORTS_CA_CS_TAX_GST_GAP_AND_PLAN.md) | Reports for CA / CS / income-tax / GST users — module-wise inventory, 50 proposed reports, data additions, build waves (design only) |
| [GST_AND_MCA_FILING_PLAN.md](GST_AND_MCA_FILING_PLAN.md) | Filing GST (via a GSP, as an ASP) and MCA (prepare + track, no public API) from OptiERP — research and step-by-step plan (design only) |
| [CA_CS_CLIENT_ONBOARDING_PLAN.md](CA_CS_CLIENT_ONBOARDING_PLAN.md) | CA/CS pilot — where the app stands for onboarding a practice's clients, migration tie-out, guided validation, build phases (design only) |
| [USER_AND_ACCESS_MANAGEMENT_PLAN.md](USER_AND_ACCESS_MANAGEMENT_PLAN.md) | Access for SMBs, CA and CS firms: built-in roles per module (Manager/User) assigned through a module grid, customisable per company (copy-on-write, reset, release sync), prerequisites catalogue, permission-aware navigation, firm roles and per-client staff levels within consent; custom roles and data scopes deferred (Phase 0 built: role classification, prerequisite reads, guard tests; Phase 1 built: Manufacturing User, Viewer, presets, Team module grid, "what can they do"; Phase 2 built: launcher, menus, New buttons and a no-access page follow each person's access; Phase 3 built: owners customise a built-in role per company, reset, release sync, audit; Phase 4 built: practice manager and article roles, View / Prepare / Full per person per client within the business's consent; Phase 5 built: Submit / Cancel and follow-on buttons inside documents, reports and settings pages by role, access review CSV; Phase 6 built: own documents only per person for sales and purchase documents, enforced by row-level security) |
| [DEMO_ACCOUNTS.md](DEMO_ACCOUNTS.md) | Every demo login on the development database in one place: one login per role, each guide's logins, passwords, made-up mobile numbers for sign-in by code, how to recreate them (testers, demos, mobile developer) |
| [ACCESS_MANAGEMENT_DEMO_GUIDE.md](ACCESS_MANAGEMENT_DEMO_GUIDE.md) | Test and demo guide for access management: logins, scenarios per phase, what the build checks, troubleshooting |
| [RBAC_SIMULATION_2026-12-29.md](RBAC_SIMULATION_2026-12-29.md) | Every role simulated on a copy of the demo database (routes, in-handler checks, real documents, browser, tokens): RBAC holds; masked-save data loss on master forms (fixed 29 Dec, none on erp), inconsistent field masking, smaller gaps (access and privacy owners) |
| [CA_CS_ADVISOR_CONSENT_PLAN.md](CA_CS_ADVISOR_CONSENT_PLAN.md) | Appointing a CA/CS: business picks services and the practice, owner consents through an emailed link (formal letter, terms, consent record), practice accepts; ICAI/ICSI listing rules, service-shaped access, phases (Phases 1–4 built: consent by link or in-app code, email confirmation, password reset, team invites, abuse reports) |
| [ADVISOR_CONSENT_DEMO_GUIDE.md](ADVISOR_CONSENT_DEMO_GUIDE.md) | Test and demo steps for advisor consent and appointment, with every demo login, the mail catcher and setup (testers, demos) |
| [TALLY_EXPORT_IMPORT_DEMO_GUIDE.md](TALLY_EXPORT_IMPORT_DEMO_GUIDE.md) | Hands-on demo of importing a business's books from a real TallyPrime export (Master.xml, Transactions.xml, Trial Balance.xlsx) into Bharat Retail, with expected results, tie-out figures and known gaps (testers, demos) |
| [PAYMENTS_AND_BANK_RECONCILIATION_DEMO_GUIDE.md](PAYMENTS_AND_BANK_RECONCILIATION_DEMO_GUIDE.md) | Test and demo steps for bank statement import (CSV, Excel, MT940, with dummy HDFC and ICICI statements in `demo-data/bank-statements/`), matching (split, short receipts, auto-match, transfers, returned cheques), the reconciliation statement and its PDF, receiving and paying, deductions, cancelling, payment requests and reminders, on the seeded Mango Appliances company; how to run it in Docker on the local database (testers, demos) |
| [PAYMENTS_AND_BANK_RECONCILIATION_COMPLETION_PLAN.md](PAYMENTS_AND_BANK_RECONCILIATION_COMPLETION_PLAN.md) | Design of the completed bank reconciliation: statement imports, split matches, the BRS, payment form and cancel, PDF fallback, no-access messages; built 2026-12-04 (developers) |
| [PRACTICE_POC_TESTER_GUIDE.md](PRACTICE_POC_TESTER_GUIDE.md) | Guide for testers: businesses, CA firms and CS firms — sign-up, onboarding, data import, tie-out, team, advisors (everyone) |
| [MOBILE_APP_DEVELOPER_GUIDE.md](MOBILE_APP_DEVELOPER_GUIDE.md) | Mobile app hand-over for the front-end developer: product and modules, every role and its hierarchy, role-wise features and approve/reject flows, data visibility, cross-role interactions, notifications, role journeys and screens, auth/tokens/API conventions and mobile-scope endpoints, what stays web-only, mobile requirements and the backend gaps to close (mobile developers) |
| [REMINDERS_AND_NOTIFICATIONS_PLAN.md](REMINDERS_AND_NOTIFICATIONS_PLAN.md) | Reminders and notifications (2026-12-26; Phase 1 built for server and web, on main since 2026-12-27, migration 0154; in-app and email during development, WhatsApp-ready and off): catalogue of reminder types by module, who receives what by role and permission, per-person and company settings, server pipeline and tables, notification/settings/push API, mobile and web screens, phases, test plan, decisions (mobile developers) |
| [MOBILE_PERMISSION_MATRIX.md](MOBILE_PERMISSION_MATRIX.md) | Generated: every built-in role's default actions on every document type, and each role's level per module (`backend/scripts/export_mobile_reference.py`) |
| [MOBILE_API_REFERENCE_INDEX.md](MOBILE_API_REFERENCE_INDEX.md) | Generated: all 884 API operations by module with the permission each checks (`backend/scripts/export_mobile_reference.py`) |
| [MOBILE_BACKEND_REQUIREMENTS_STATUS.md](MOBILE_BACKEND_REQUIREMENTS_STATUS.md) | The mobile developer's ten backend items: what is built (with request and response shapes), what is left and what it needs, role names, workspace API format, how it was checked (updated 2026-12-29) (mobile developers, owner) |
| [DASHBOARD_API.md](DASHBOARD_API.md) | `GET /dashboard` Home cards: decisions (profit, overdue), request (`view`, `persona`), response (persona, sections, tone, summary, report, 12-month series), personas and their cards, all 33 cards with permissions and detail, store-keeper and secretarial scoping, GST/TDS overdue from filed marks, cache, limits (mobile and web developers) |
| [ROLE_DASHBOARD_PLAN.md](ROLE_DASHBOARD_PLAN.md) | Role-based Home (2026-12-29, built for server and web, on main since 2026-12-29): why some roles had a blank Home, permission plus persona filters, store keepers without order access, compliance and production cards, 12-month series, tone and summary, personas per role, build steps, what is left out (mobile and web developers, owner) |
| [DOCUMENT_CAPTURE_API.md](DOCUMENT_CAPTURE_API.md) | Visiting cards and document capture: readers (Clairic, fallback), endpoints, validation and approval, where a card is saved, contacts list, open items (mobile and web developers) |
| [openapi.json](openapi.json) | Generated OpenAPI 3.1 specification of the whole API (regenerate from `app.openapi()`) |
| [AI_BUSINESS_ANALYST_SPEC.md](AI_BUSINESS_ANALYST_SPEC.md) | AI Business Analyst — intents, clarification gate, CrewAI agents/tools, fact-ref validation, privacy gateway, token-cost levers, phases (engineers) |
| [USP_AND_FUTURE_SCOPE.md](USP_AND_FUTURE_SCOPE.md) | Product differentiators (vision) |
| [metadata_engine_plan.md](metadata_engine_plan.md) | Metadata / “machine” engine plan |
| [ENGINE_GUIDE.md](ENGINE_GUIDE.md) | How to use descriptors |
| [PRICING_AND_CHILD_TABLES.md](PRICING_AND_CHILD_TABLES.md) | Pricing engine + child tables |
| [GST_BUSINESS_JOURNEY.md](GST_BUSINESS_JOURNEY.md) | GST business journey |
| [erpnext_migration_prompt.md](erpnext_migration_prompt.md) | Original migration brief (modules 01–12) |
| [_parity_plan_synthesis.md](_parity_plan_synthesis.md) | Parity synthesis notes |
