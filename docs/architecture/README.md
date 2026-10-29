# OptiReach ERP — Architecture Diagram Set

Interactive diagrams generated with [Archify](https://github.com/tt-a1i/archify) from the code at
`d1a3e2f`. Each HTML file is self-contained: open it in a browser (`?` guide · `/` search ·
`P` story · `F` present · `T` theme · `E` export). Every node carries `SRC` badges linking to the
exact file and lines on GitHub.

Start with the [Architecture Map](ARCHITECTURE_MAP.md) (shared terminology and facts), and read the
[Gaps & Discrepancies](ARCHITECTURE_GAPS.md) before trusting any doc that predates this set.

| # | Diagram | Type | Answers |
|---|---|---|---|
| 01 | [Overall architecture](archify/01-overall-architecture/overall-architecture.html) | architecture | What runs, and what talks to what? |
| 02 | [Repository structure](archify/02-repository-structure/repository-structure.html) | architecture | Where do I change feature X? |
| 03 | [Request lifecycle](archify/03-request-lifecycle/request-lifecycle.html) | sequence | How does a request enter and leave? |
| 04 | [Authentication + JWT](archify/04-authentication-jwt/authentication-jwt.html) | sequence | Login, refresh rotation, switch-company |
| 05 | [RBAC evaluation](archify/05-rbac-permission-evaluation/rbac-permission-evaluation.html) | workflow | How is ALLOW/DENY decided? |
| 06 | [Multi-tenant isolation (RLS)](archify/06-multitenant-rls/multitenant-rls.html) | architecture | How does the tenant reach Postgres? |
| 07a | [ERD — accounting + stock](archify/07a-erd-accounting-stock/erd-accounting-stock.html) | architecture | Core financial tables and FKs |
| 07b | [ERD — security, RBAC, delegation](archify/07b-erd-security-rbac/erd-security-rbac.html) | architecture | Users, roles, engagements, audit |
| 08 | [Data access pattern](archify/08-repository-pattern/repository-pattern.html) | architecture | How do services reach the DB? (no repositories) |
| 09 | [DB session + transactions](archify/09-db-session-transactions/db-session-transactions.html) | workflow | Where are BEGIN / COMMIT / ROLLBACK? |
| 10 | [Accounting transaction](archify/10-accounting-transaction/accounting-transaction.html) | sequence | Sales invoice → GL, debit/credit |
| 11 | [Event-driven architecture](archify/11-event-driven/event-driven.html) | architecture | Events today, dormant, planned |
| 12 | [Background jobs](archify/12-background-jobs/background-jobs.html) | workflow | Scheduler, tenant context, idempotency |
| 13 | [External integrations](archify/13-external-integrations/external-integrations.html) | architecture | Live calls vs government stubs |
| 14 | [Error handling](archify/14-error-handling/error-handling.html) | workflow | Exception → handler → HTTP status |
| 15a | [E2E: payment entry](archify/15a-e2e-payment-entry/e2e-payment-entry.html) | sequence | Financial write, end to end |
| 15b | [E2E: delegated access](archify/15b-e2e-delegated-access/e2e-delegated-access.html) | sequence | Cross-tenant read with audit |
| 15c | [E2E: async import](archify/15c-e2e-async-import/e2e-async-import.html) | sequence | Background task + recovery |
| 16 | [Gaps & discrepancies](ARCHITECTURE_GAPS.md) | report | What the docs get wrong; security risks |

## Notes on notation

- Archify has no ER diagram type; 07a/07b draw tables as nodes and foreign keys as `N:1` edges.
  Dashed edges are relationships enforced in code, not by an FK.
- Dashed nodes and "planned" boundaries mark components that are stubbed, dormant or only
  documented as planned — they are never drawn as implemented.
- `candidate.json` in each folder is the editable source. Regenerate with
  `node ~/.agents/skills/archify/bin/archify.mjs finalize <type> <dir>/candidate.json <dir>/<name>.html --repo-root . --quality showcase`
  (move the old `*.browser-check.json` / `*.finalize*.json` aside first).
