# AI Business Analyst — Spec (CrewAI, the "classify → clarify → compute → explain → validate" way)

> **Status:** design only, nothing built (2026-10-31). Builds on the 78-report analytics catalogue
> ([REPORTS_IMPLEMENTATION_PLAN.md](REPORTS_IMPLEMENTATION_PLAN.md), `backend/app/services/reports/`)
> and must go through the AI gateway ([DATA_PRIVACY_ARCHITECTURE.md](DATA_PRIVACY_ARCHITECTURE.md) §6,
> `backend/app/services/ai_gateway.py`). Follows the team's CrewAI Playbook (§12 "classify → clarify →
> compute in Python → small tool-limited crew explains → validate").

## 1. What it is, and the one rule

An owner types a question — *"why did margin drop last month?"*, *"who owes me the most?"*, *"how is
the business doing?"* — and gets a short answer, the numbers behind it, and links to the reports
that produced them.

**The rule (Playbook §1, and already the contract of the report registry):** every number comes from a
registered report — a deterministic Python function, permission-checked, tenant-isolated. The AI may
only **pick** reports, **fill** their parameters, and **explain** the result. It never writes SQL,
never does arithmetic the user will read, and never writes data.

Consequences that shape everything below:

- Most questions need **no CrewAI at all** — Python runs the report, one small LLM call writes two or
  three sentences. CrewAI is used only for multi-step investigation ("why …?") and what-ifs.
- The LLM never types a figure. It references facts by id (`{{F3}}`); Python substitutes the formatted
  value. A narrative containing a number that is not a fact reference is rejected (§9).

## 2. Pipeline

```
POST /analytics/ask  {question, session_id?, answers?}
 │
 ├─ 0. Guard ─────────── permission "AI Analyst/ask", per-user rate limit, company daily token budget
 ├─ 1. Fast path ─────── (no LLM) exact report alias / NOT_TRACKED topic / glossary term / "where do I…"
 ├─ 2. Retrieve ──────── (no LLM) lexical search over the catalogue → top 8 candidate reports
 ├─ 3. Classify ──────── ONE small LLM call → {intent, report_ids, entities}  (+ Python overrides)
 ├─ 4. Clarify ───────── (no LLM) resolve period/party/item/required params; ask once if still missing
 ├─ 5. Prefetch ──────── (no LLM) run the reports, compact them into a fact sheet with ids F1..Fn
 ├─ 6. Explain ───────── simple intents: ONE LLM call  │  diagnose / what-if: small CrewAI crew
 ├─ 7. Validate ──────── strip, parse JSON, check fact refs + enums, substitute numbers, de-alias names
 └─ 8. Respond + log ─── answer, evidence (report envelopes), assumptions, follow-ups, trace id
```

Every step except 3 and 6 is plain Python and is unit-testable without a model. If step 3 or 6 fails
(timeout, bad JSON twice, budget hit), the user still gets the report and a Python-written one-line
summary — the feature degrades to "smart report finder", never to an error page.

## 3. Intents

One primary job per intent (Playbook §11.1). The classifier output is validated against this
allow-list; anything else becomes `find_report`.

| Intent | Example question | Branch | LLM calls | Reports (prefetched) |
|---|---|---|---|---|
| `metric_lookup` | "What were sales last month?" | prefetch + summary | 1 + classifier | the one report holding the metric (via metric index, §5.2) |
| `report_request` | "Show top customers this quarter" | prefetch + summary | 1 + classifier | the picked report |
| `trend_compare` | "Sales this quarter vs last year" | prefetch + summary | 1 + classifier | `sales-analysis` (`compare=`), `sales-trend`, `comparative-statements` |
| `health_overview` | "How is the business doing?" / "What should I worry about?" | prefetch + summary | 1 + classifier | `daily-flash`, `business-health-score`, `exceptions-alerts`, `owner-kpi-scorecard` |
| `cash_outlook` | "Will I have cash problems next month?" | prefetch + summary | 1 + classifier | `cash-forecast-13-week`, `receivables-forecast`, `payables-due-schedule`, `cash-bank-position` |
| `diagnose_why` | "Why did margin drop in September?" | **CrewAI** (§7) | 3–6 | starts from a prefetched pair of periods; the investigator drills further |
| `what_if` | "What if customers pay 15 days later?" | **CrewAI** + Python scenario fns (Phase 3) | 2–4 | base report + scenario output |
| `concept_explain` | "What is DSO?" | fast path, else 1 call, no tools | 0–1 | none — answered from `common.py` formulas + `column_help.py` |
| `find_report` | "Where do I see GST liability?" | fast path / retrieval | 0 | returns links, runs nothing |
| `not_tracked` | "What's my website traffic?" | fast path | 0 | `gaps.NOT_TRACKED` canned reason |
| `out_of_scope` | "Create an invoice", "write me a poem" | refuse | 0–1 | none |

Search-mode style multi-intent (Playbook §3): the classifier may return one `secondary_intent`
(e.g. `health_overview` + `cash_outlook`); the orchestrator runs both prefetches and one combined
summary call. More than one secondary is dropped.

### Heuristic overrides after the classifier (Playbook §3)

Python rules for known failure modes, applied after the LLM and before clarification:

- Contains *why / reason / cause / drop / fall / increase* + a metric → force `diagnose_why`.
- Contains *what if / if I / suppose / scenario* → force `what_if`.
- Contains *create / post / delete / approve / send / cancel* + a document type → force `out_of_scope`
  (the analyst is read-only).
- Question matches a `NOT_TRACKED` topic id/title → force `not_tracked`.
- `report_ids` not in the retrieved candidate set or not visible to the user → drop them; if none
  remain, fall back to `find_report`.

## 4. Classifier (step 3)

- Separate call through the gateway, **not** a CrewAI agent. Small model, `temperature=0`,
  `max_tokens=300`, JSON mode where the provider supports it.
- Input: the question (capped at **1,000 chars**), today's date, the company's financial-year start,
  and the **8 retrieved candidates** as `id — title — one-line description` (not the full 78; that is
  the single biggest prompt saving).
- Output (validated with a Pydantic model; on failure retry once, then default to `find_report`):

```json
{"intent": "trend_compare",
 "secondary_intent": null,
 "report_ids": ["sales-analysis"],
 "entities": {"period": "this quarter", "compare_to": "same period last year",
              "group_by": "item", "party": null, "item": null, "metric": "net sales"}}
```

Entities are **raw text**. The classifier never produces dates or ids — step 4 resolves them in Python.

## 5. Clarification gate (step 4) — `resolve_inputs()`

Never let an agent loop looking for a missing input (Playbook §4). Fill gaps in this order:

1. **The question itself** — `bi/periods.py` parses "last month", "Q2", "FY 25-26", "Sept", "YTD",
   "last 90 days", "same period last year" into dates using `reports/common.py` period helpers and the
   company's FY start.
2. **Master data** — party/item/territory text is matched inside OptiReach (trigram/ILIKE on the
   tenant session). One confident match → use it. Several → clarification with the candidates as
   choices. None → clarification "which customer did you mean?".
3. **Report defaults** — `Param.default` from the registry.
4. **Justified defaults, shown as assumptions** — no period → "this financial year to date";
   no `as_of` → today; no `group_by` → the report default. Each one is returned as an editable
   assumption chip: *"Assumed: 1 Apr 2026 – 31 Oct 2026 · change"*.

If a **required** param is still missing, return `clarification_required` with structured questions
(`{field, label, type, choices?}`) built from the registry's `ParamInfo` — the same metadata the report
form already uses, so the UI can render the question with the existing parameter widgets.

Session state (intent, resolved params, assumptions, alias map) lives in **Redis** (already in
`docker-compose.yml`, `settings.redis_url`) under `bi:session:{company_id}:{user_id}:{session_id}`,
TTL 30 min. The follow-up request sends `session_id` + `answers` and skips steps 1–3 — no second
classifier call.

### 5.1 Catalogue retrieval (step 2)

`bi/catalogue_search.py`: an in-process index built at import from `registry.all_reports()` —
title, description, category, column labels and `column_help` text, plus a hand-written
**alias table** (`bi/aliases.py`: "debtors", "outstanding", "who owes me" → `receivables-forecast`,
`credit-limit-utilisation`; "GST payable" → `gst-liability-vs-itc`; Hindi/Hinglish synonyms later). Scoring is BM25 or
plain token overlap — no embeddings in Phase 1. Filtered to reports the user has permission for
(same `has_permission` as `GET /analytics/reports`).

A top-1 hit with a large margin over top-2 **and** no time/party words in the question goes straight
to prefetch (fast path, zero LLM calls).

### 5.2 Metric index

`bi/metrics.py`: a static map from metric names to `(report_id, totals key or column key)` —
"net sales" → `sales-analysis.totals.net_sales`, "DSO" → `working-capital-cycle`, "cash in bank" →
`cash-bank-position`. Used by `metric_lookup` and by the investigator's tools. Grows with the
catalogue; a unit test asserts every entry points at a real report and key.

## 6. Prefetch and the fact sheet (step 5)

`bi/prefetch.py` runs the chosen reports through the **same** code path as the screen
(`api/v1/analytics/reports._run` → extracted into `services/reports/runner.py` so both callers share
it): permission check, `parse_params`, `report.fn(db, company_id, **params)`, `column_help.attach`.

`bi/facts.py` then compacts each `ReportResult` envelope into a **fact sheet** — the only thing an
LLM ever sees:

| Envelope part | What goes to the LLM |
|---|---|
| `totals` | every total, as a fact `F1..Fn` with label, formatted value, unit |
| `rows` | top 10 by the chart's `y` (or first 10), only allow-listed columns, numbers pre-rounded |
| precomputed deltas | Python computes % change, share of total, rank, period-over-period — the LLM never subtracts |
| `notes` | formula text and stated simplifications (so the answer can quote them) |
| `status="not_tracked"` | the reason string only |
| `drill`, ids | **never sent** — kept server-side for the evidence links |

Hard cap: **~1,500 tokens per report, ~4,000 per question** (truncate rows first, then notes). Party
and item names are replaced by per-request aliases (`Customer A`, `Item 3`) — see §10.

## 7. Agents (CrewAI — only for `diagnose_why` and `what_if`)

One agent ≈ one role; formatting agents have no data tools (Playbook §5, §11.5). Crews are sequential,
2 tasks, `context=[previous_task]` — never a debate.

| Agent | Role | Tools | `max_iter` | Used by |
|---|---|---|---|---|
| **Variance Investigator** | Find which dimensions explain a change in one metric between two periods | `run_report`, `breakdown`, `compare_periods` | 6 | `diagnose_why` |
| **Scenario Planner** | Run a named what-if function with the user's inputs and read the outcome | `run_scenario`, `run_report` | 4 | `what_if` (Phase 3) |
| **Narrator** | Turn the fact sheet + findings into a short answer using fact refs only | none | 2 | both crews |

The Narrator also emits the follow-ups (suggested next questions / reports) in the same JSON — no
separate recommendation agent, saving one call per crew. Simple intents don't use any agent: the
"explain" step is a single plain LLM call with the Narrator's prompt.

### Backstory pattern (Playbook §7)

Variance Investigator:

```
You investigate why one business metric changed between two periods for an Indian SME.
You MUST call tools for ALL figures. Start with compare_periods for the metric you are given.
You MUST then call breakdown on at most 3 dimensions, choosing the ones whose share moved most.
You MUST stop after you have found up to 3 drivers that explain most of the change.
You MUST refer to figures only by their fact ids (F1, F2, ...). You MUST NOT write numbers.
You MUST NOT invent causes the data does not show; say "the data does not show why" instead.
You MUST NOT ask for or mention data outside the tools (no web, no SQL, no other companies).
A zero or negative figure is a valid result, not a reason to stop or refuse.
```

Task text is procedural (Playbook §7): *"1. Call compare_periods(metric={metric}, a={period_a},
b={period_b}). 2. Pick the dimension … 3. Call breakdown … 4. Output ONLY valid JSON:
`{"drivers": [{"dimension", "member", "fact_ids", "direction"}], "unexplained_share_fact": "F#"|null,
"data_confidence": "low|medium|high"}`."* `expected_output` repeats that schema exactly.

Narrator `expected_output`: *"ONLY valid JSON: `{"answer": "≤ 80 words, fact refs like {{F2}}",
"bullets": ["≤ 3 items"], "follow_ups": ["≤ 3 questions"], "suggested_reports": ["report ids"]}`."*

## 8. Tools

Thin sync wrappers around existing services (Playbook §5). All are built per request by
`bi/tools.py:build_tools(ctx)` with `company_id`, `user`, the tenant DB session and the request's
alias map **bound** — the agent cannot choose a company, user or arbitrary report.

| Tool | Does | Backed by | Returns |
|---|---|---|---|
| `run_report(report_id, params)` | Run one catalogue report | `reports/runner.py` (permission + validation unchanged) | fact sheet JSON |
| `compare_periods(metric, period_a, period_b)` | Value of one metric in two periods + delta | metric index → report run twice; delta in Python | facts incl. abs/% change |
| `breakdown(metric, dimension, period, top_n=5)` | Split a metric by customer / item / item group / territory / sales person / month | `sales-analysis` / `purchase-analysis` `group_by` (`reports/dimensions.py`), `expense-analysis`, `item-profitability` | top members + share + change facts |
| `run_scenario(name, inputs)` *(Phase 3)* | Deterministic what-if | new `bi/scenarios.py`: `payment_delay`, `price_change`, `discount_change`, `supplier_cost_change` — re-run the forecast/margin maths with one input changed | base vs scenario facts |
| `explain_metric(key)` | Formula + plain-language meaning | `reports/common.py` `Formula` constants, `column_help.py` | text, no DB |
| `find_reports(query)` | Catalogue search | `bi/catalogue_search.py` | ids + titles |

Rules that hold for every tool:

- **Read-only.** No tool can post, edit or delete. No SQL tool, no web tool, no file tool.
- Allow-list per intent: the investigator's `run_report` only accepts reports in that intent's bundle
  (§3 table) — a wrong id returns `{"error": "not allowed", "allowed": [...]}` instead of running.
- `metric`/`dimension`/`name` arguments are enums checked in Python; bad input returns a short error
  JSON listing valid values (so the agent corrects in one step instead of looping).
- Docstrings state inputs and outputs — CrewAI uses them as the schema.
- **Sync over async:** our DB layer is async SQLAlchemy and CrewAI is sync. The crew runs in a
  thread pool (`asyncio.to_thread`); each tool hops back to the request's event loop with
  `asyncio.run_coroutine_threadsafe(...)`. The tenant session (`get_tenant_db`, RLS GUC already set)
  is **not** safe for concurrent use, so tool calls are serialised with an `asyncio.Lock` per request.
- Each tool call is counted and timed into the trace (§12); a per-request hard cap of **12 tool calls**
  aborts the crew and falls back to the deterministic summary.

## 9. Post-processing (step 7) — the orchestrator owns the response shape

Never trust `crew_result.raw` (Playbook §8). `bi/postprocess.py`:

1. Read `tasks_output` by index (investigator = 0, narrator = 1).
2. Strip `<think>` blocks, tool-call markup, markdown fences.
3. Parse JSON: whole string → first ```` ```json ```` block → first balanced `{...}`. Validate with Pydantic;
   enums (`data_confidence`, `direction`, intents) checked.
4. **Number guard:** after removing `{{F#}}` references, the answer text must contain no digits other
   than ordinal/date words allowed by a small regex. A violation triggers **one** retry with the error
   message; a second violation → deterministic summary.
5. Every `{{F#}}` must exist in the fact sheet; unknown ids → same retry/fallback.
6. Substitute facts with Indian-formatted values (₹ en-IN lakh/crore grouping, mirroring the frontend
   `utils/format.ts` in Python), then de-alias names (`Customer A` → real name) **after** the text is
   back inside OptiReach.
7. `suggested_reports` filtered to ids the user may run; follow-ups capped at 3.

Response:

```json
{"status": "answer | clarification_required | not_tracked | refused | degraded",
 "answer": "Gross margin fell from 31.2% to 27.8% (−3.4 pts). Most of it is ...",
 "bullets": ["..."],
 "evidence": [{"report_id": "sales-analysis", "params": {...}, "result": <ReportResult>}],
 "assumptions": [{"field": "from_date", "label": "From", "value": "2026-09-01", "editable": true}],
 "questions": [],
 "follow_ups": ["Which items lost the most margin?"],
 "data_confidence": "medium",
 "session_id": "...", "trace_id": "..."}
```

`evidence[].result` is the normal envelope, so the UI renders it with the existing `ReportTable`
component — the user can always see the table the sentence came from.

## 10. Privacy and safety (binding — DATA_PRIVACY_ARCHITECTURE §6)

- **All LLM traffic goes through `ai_gateway.py`.** This feature is the "structured-call" consumer the
  gateway's docstring says does not exist yet; Phase 0 builds that path (`gated_structured(...)`).
  `tests/unit/test_ai_call_sites.py` keeps enforcing it — no direct `httpx`/vendor calls in `bi/`.
- **CrewAI's own LLM calls too:** agents get a custom `crewai.BaseLLM` subclass
  (`bi/llm.py:GatewayLLM`) whose `call()` goes through the gateway, instead of CrewAI's built-in
  LiteLLM client. (Confirm the `BaseLLM` interface against the pinned CrewAI version when Phase 2
  starts.) No silent env fallbacks: if the gateway is not configured, `/analytics/ask` answers
  `degraded` with the report only.
- **Allow-list, not block-list:** the fact compactor sends only columns whose tier is `standard`
  (`classify_field_name` + explicit allow-list per report column). Tier 2/3 (email, phone, PAN, bank,
  address, GSTIN, KYC) never leave — a new sensitive column is unreachable unless allow-listed.
- **Names are aliased:** customer/supplier/employee/item names → `Customer A`, `Supplier B` per
  request; the alias map stays server-side (Redis session) and is applied back in step 7. (The
  architecture's HMAC-under-tenant-key aliases arrive with privacy Phase 6; per-request labels are
  enough here because nothing needs cross-request stability.)
- **Vendor gate:** `APPROVED_AI_VENDORS` is `{"openai"}` today. Using OpenRouter (as the Playbook
  does) requires a row in [AI_EXCEPTIONS_REGISTER.md](AI_EXCEPTIONS_REGISTER.md)/vendor register with
  no-training + retention terms confirmed — a decision, not a code change (§15).
- **Prompt injection:** report rows contain user-typed text (item descriptions, narrations). They are
  aliased/truncated, wrapped in a clearly delimited data block, and the only thing an injection could
  achieve is a call to a read-only, permission-checked tool for data the user can already see.
- **Permissions and tenancy:** new permission `("AI Analyst", "ask")`; every report run inside still
  checks that report's own permission. Tools are bound to the caller's tenant session, so RLS applies.
  Nothing from one company is ever in another company's prompt or cache key.

## 11. Keeping token cost low

| Lever | Where | Effect |
|---|---|---|
| **Zero-LLM fast path** | §2 step 1, §5.1 | aliases, not-tracked topics, glossary, "where is…" answered with no call |
| **Retrieval before classification** | §5.1 | classifier sees 8 candidates, not 78 reports |
| **Tiny classifier** | §4 | small model, 1,000-char input cap, `max_tokens=300`, temp 0 |
| **Clarify in Python, once** | §5 | no "ask a tool for the period" loops; follow-up skips the classifier |
| **Prefetch, then one summary call** | §6 | ~85% of questions never start a crew |
| **Fact sheet, not envelopes** | §6 | ≤1,500 tokens per report; ids and drill data never sent |
| **Fact refs instead of numbers** | §9 | shorter output, and no re-generation for wrong maths |
| **Two-agent crews, `max_iter` 6/4/2, 12-tool-call cap** | §7, §8 | bounds the worst case |
| **Narrator emits follow-ups** | §7 | no separate recommendation agent call |
| **Stable prompt prefixes** | `bi/prompts/` | system prompts and tool schemas first, variable data last → provider prompt caching hits |
| **Result cache** | Redis `bi:report:{company}:{report_id}:{params_hash}`, TTL 10 min | the same report isn't re-run for follow-ups |
| **Answer cache** | Redis `bi:answer:{company}:{intent}:{params_hash}:{date}`, TTL until midnight | "how is business doing?" asked five times a day costs once (only for intents without a party/free-text) |
| **Model tiers** | settings | small model for classify/narrate; larger only for the investigator if evals demand it |
| **Budgets** | `bi/budget.py` | per-company daily token budget and per-user requests/min (reuses `core/rate_limit.py`); over budget → `degraded` (report + Python summary) |
| **Low reasoning effort** | settings | `reasoning_effort=low` where the provider supports it |

**Targets** (to be measured in Phase 1, not promises): fast path 0 tokens; simple intents ≤ 2 calls /
~3k tokens; `diagnose_why` ≤ 8 calls / ~15k tokens. The log (§12) reports actuals per intent.

## 12. Observability

New table `bi_query_log` (migration with `company_id`, RLS + `FORCE ROW LEVEL SECURITY` like every
new table on develop): `id, company_id, user_id, created_at, intent, secondary_intent, branch
(fast|summary|crew|degraded|clarify), report_ids[], llm_calls, tool_calls, tokens_in, tokens_out,
est_cost, latency_ms, outcome, error_code, trace_id`. The **question text is not stored by default**
(may contain names); a per-company opt-in setting stores it for eval improvement.

Structured log lines at: intent decided, override applied, clarification asked, each tool call
(name, ms, ok), kickoff start/end, validation retry, fallback taken (Playbook §11.11).
`CREWAI_DISABLE_TELEMETRY=true` in all environments.

## 13. Where the code lives

```
backend/app/services/bi/
  orchestrator.py      # the pipeline in §2; the only thing the route calls
  intents.py           # Intent enum, intent → report bundle, Python overrides
  classifier.py        # step 3 (one gateway call)
  catalogue_search.py  # step 2 index;  aliases.py  synonyms
  metrics.py           # metric → (report, key) index
  periods.py           # natural-language period parser (uses reports/common.py)
  clarify.py           # resolve_inputs(), clarification questions, Redis session
  prefetch.py          # run reports;  facts.py  envelope → fact sheet, aliasing
  scenarios.py         # Phase 3 what-if functions (pure Python)
  tools.py             # CrewAI tool wrappers, bound per request
  agents.py tasks.py   # agent + task factories (backstories in prompts/)
  llm.py               # GatewayLLM (crewai.BaseLLM) + plain completion helper
  postprocess.py       # §9
  budget.py            # token budget, rate limit
  prompts/*.md         # versioned prompt text
backend/app/services/reports/runner.py   # _run() extracted from the API so screen + analyst share it
backend/app/api/v1/analytics/ask.py      # POST /analytics/ask, GET /analytics/ask/sessions/{id}
frontend/src/views/analytics/AskAnalystPanel.vue   # ask box, answer, assumption chips, evidence tables
```

Settings (`core/config.py`): `bi_enabled`, `bi_vendor`, `bi_api_base`, `bi_api_key`,
`bi_classifier_model`, `bi_narrator_model`, `bi_investigator_model`, `bi_temperature=0.2`,
`bi_reasoning_effort="low"`, `bi_daily_token_budget`, `bi_max_tool_calls=12`, `bi_timeout_seconds`.

## 14. Testing

| Layer | Test |
|---|---|
| Parsers | `periods.py` table tests (FY boundaries, "Q2", "last month" in January, Hindi month names later) |
| Retrieval | each alias and each report title returns its report in the top 3 |
| Metric index | every entry points at a registered report and a key it actually returns |
| Fact sheet | no non-`standard` column ever appears; size caps hold on the largest reports; aliasing round-trips |
| Post-processing | fixture outputs: fenced JSON, think tags, invented numbers, unknown fact ids, wrong enums |
| Tools | permission denied for a report the role can't run; wrong report id rejected; tenant isolation via `tests/rls` |
| Gateway | `test_ai_call_sites.py` stays green; a unit test asserts every outbound payload passes the tier allow-list |
| Orchestrator | end-to-end with a **fake LLM** returning scripted JSON — every branch, including degraded |
| Evals | `tests/evals/bi_golden.yaml`: ~100 real owner questions → expected intent, report ids, resolved params. Run nightly against the real model (not in PR CI); track intent accuracy, report accuracy, tokens/question |

## 15. Phases

| Phase | Scope | Exit check |
|---|---|---|
| **0 — Foundation** | `reports/runner.py` extraction; gateway structured path + tier allow-list; `bi/llm.py`; settings; `bi_query_log` migration; `periods.py`, `catalogue_search.py`, `aliases.py`, `metrics.py`, `facts.py`; fake-LLM harness. No UI. | Unit tests green; a script turns any of the 78 reports into a fact sheet under the cap |
| **1 — Ask (no CrewAI)** | Steps 0–8 for `metric_lookup`, `report_request`, `trend_compare`, `health_overview`, `cash_outlook`, `concept_explain`, `find_report`, `not_tracked`, `out_of_scope`; Redis sessions + clarification; caches; budgets; `AskAnalystPanel.vue` on the analytics screen | Golden set ≥ 90% correct intent, ≥ 85% correct report; measured tokens per intent recorded in this doc |
| **2 — Diagnose (CrewAI)** | Variance Investigator + Narrator crew; `compare_periods`, `breakdown` tools; GatewayLLM; thread-pool bridge; tool-call cap | 20 "why" questions on demo data give drivers that match a hand analysis; worst case within the call cap |
| **3 — What-if** | `scenarios.py` (payment delay, price/discount change, supplier cost change) + Scenario Planner | Scenario maths unit-tested independently of any LLM |
| **4 — Proactive** | Nightly job (`core/scheduler.py`) runs `daily-flash` + `exceptions-alerts`, writes a short digest per company (one summary call per company per day); eval dashboard from `bi_query_log` | Digest cost per company per day reported |

## 16. Decisions needed before Phase 1

1. **LLM vendor** — OpenAI direct (already on the approved list) or OpenRouter as in the Playbook
   (needs a vendor-register entry with no-training/retention terms). Recommended: OpenAI direct first.
2. **Models** — which small model for classify/narrate; whether the investigator needs a larger one
   (decide from Phase 2 evals, not up front).
3. **Daily token budget** per company and whether it differs by plan/tier.
4. **Store question text?** Default off; opt-in per company for eval improvement.
5. **Languages** — English only in Phase 1, or Hindi/Hinglish questions from day one (affects
   `aliases.py` and the golden set, not the architecture).
