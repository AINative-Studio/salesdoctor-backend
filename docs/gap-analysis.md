# Sales Doctor 3.0 — Phase 1 Gap Analysis

**Date:** 2026-12-17
**Scope:** All 97 backlog stories (SD-01 to SD-97), checked against real code in `smb-dash`, `ledger` (+ stale `ledger-174-worktree`), `ZeroPipeline`, `service-os`, and AINative `core`, plus a search for AI Kit, ZeroBooks, GTM MCP server, and Rulebook/playbook content on this machine.

This is Phase 1 of 3 for Sales Doctor 3.0 (gap analysis → pull reusable code into `salesdoctor-backend` → load the backlog as GitHub issues). Phases 2 and 3 are gated on the user's review of this document. Nothing in Phase 2 or 3 has started.

**Method:** every row below was produced by opening the actual source files named, not by trusting a file name or the PRD's own claims. Where a repo/file could not be found, or a claim in the PRD/backlog/endpoints doc didn't hold up against the real code, that is called out explicitly rather than silently assumed. Every story gets exactly **one** primary decision — Reuse as is, Adapt, or Build new — so the counts add up cleanly. Stories that need something only Paul or the user can supply are still classified by what the *code* requires, with the specific blocker named in its own **Needs from Paul** column, per the user's correction to the first pass of this analysis.

---

## Endpoint corrections

The API endpoints document (`docs/api-endpoints.md`) states its "already in AINative core" paths "were read from the AINative core code on December 15, 2026." One of the 19 claimed paths does not match the live code as of this analysis (2026-12-17). The other 18 were individually re-verified against the real route mounts in `core/src/backend/app/api/` and hold up exactly as written. The one mismatch:

| What the tab claims | Real path | Proof |
|---|---|---|
| `POST /api/v1/projects/{project_id}/embeddings/search` (for Rulebook/Knowledge-Gap-Bank semantic search, SD-41/SD-46) | `POST /api/v1/public/embeddings/semantic-search` — no `/search` route exists, and the module is mounted under `/public/embeddings`, not `/projects/{project_id}/embeddings` | `core/src/backend/app/api/api_v1/endpoints/embeddings.py` line 332 defines `/embed-and-store`; the `/semantic-search` route is defined a few lines below it (same file). The file's own module docstring states the routes "live one level deeper, at /embeddings/generate, /embed-and-store, ..." and a logged usage string in the same file records the real call path as `/api/v1/public/embeddings/embed-and-store`. No `/projects/{project_id}/embeddings/search` route exists anywhere in the codebase (confirmed by grep across `api/`). |

Everything else in the "already in AINative core" table was individually re-checked and is accurate as stated, including the two routes flagged as "not independently re-verified" in the first pass of this analysis:
- `POST /api/v1/public/memory/v2/graph/graphrag` and `GET/POST /api/v1/public/memory/v2/graph/contradictions[/{edge_id}/resolve]` — both confirmed exact, `core/src/backend/app/api/v1/endpoints/context_graph.py` lines 454 and 569/594, mounted at `/memory/v2/graph` via `core/src/backend/app/api/routers/public.py:42`.
- `GET /api/v1/public/memory/v2/connections/authorize` and `POST /api/v1/public/memory/v2/actions/slack/send` — both confirmed exact, `core/src/backend/app/api/v1/endpoints/sync_connections.py:182` (mounted at `/memory/v2` via `public.py:51`) and `core/src/backend/app/api/v1/endpoints/memory_actions.py:6`.

---

## Contradictions and risks found

These are places the PRD, backlog, or API-endpoints document disagree with what the code actually shows, beyond the endpoint-path issue above.

**Reuse claims that don't hold up as stated:**
- **smb-dash's "KPI" reuse is presentation-only, not calculation.** The PRD says smb-dash "supplies the scorecard, trend chart, period comparison and number formatting" for SD-19/22/23. True for the UI layer (`KPICard.tsx`, `deltaUtils.ts`, `metricUtils.ts`, `comparison.ts`, `useTrends.ts` — all real, clean, portable). False for the hard part: `src/lib/kpi/breakdownPopulator.ts`, the only "population" logic found, returns hardcoded demo data ("Acme Industries," "GlobalTech"). The actual KPI-calculation-from-live-synced-data logic behind SD-19 does not exist anywhere and must be built fresh in Python.
- **smb-dash and `ledger` are both Next.js/TypeScript; the new backend repo is Python FastAPI.** "Reuse" of either for the backend literally means porting logic (date math, delta formatting) from TS to Python, or leaving it in the React frontend where it already runs — not copying TS files into a Python repo. The PRD's "Code we can reuse" table reads as if the backend absorbs this code directly, which isn't literally possible as written.
- **The real Mercury/Stripe/QuickBooks/Ledger-platform connector logic lives in `core`, not in the `ledger` repo.** `ledger` (Next.js) is a thin proxy/UI layer calling `core`'s `/api/v1/ledger/*` endpoints (`mercury.py`, `stripe_revenue.py`, `kpis.py`, `quickbooks.py`, `reporting.py`, `signatures.py`, `integrations.py`). The PRD's "Code we can reuse" table names `ledger` as the source repo for SD-15/68/69/70/86/96; the actually-reusable code is `core`'s `app/api/v1/ledger/` package.
- **"Ledger gives saved connections for ZeroPipeline, ZeroBooks and ZeroInvoice" is mislocated and partly false.** The real generic connector (`POST /{integration_type}/connect` + test/rotate/disconnect, enum includes `zero_invoice`, `zero_books`, `zero_pipeline`, `zero_crm`, `stripe`, `quickbooks`, `mercury`) lives in **`core`'s `src/backend/app/api/v1/ledger/integrations.py`**, not in `ledger` itself. `ledger`'s own `src/lib/zeropipeline.ts` is a narrow lead-capture client for Ledger's own marketing pages (`/api/v1/tasks`, `/api/v1/customers`) — it never touches `/api/v1/deals` and has zero pipeline-read capability. Net effect: SD-96 (ZeroInvoice) gets real reuse from `integrations.py`'s connection lifecycle. SD-86 (ZeroBooks) gets **no reuse path at all** — see below.

**Services claimed to exist that don't, or whose scope is wrong:**
- **No "Rulebook" concept exists anywhere on this machine, under any of the terms checked.** The first pass searched only for the literal word "rulebook." Per the user's instruction, this pass re-searched broadly across the whole `/Users/aideveloper` home directory (not just `core`) for "playbook," "sales playbook," "coaching," "call scoring," and "winning behaviors," across markdown, text, JSON, CSV, Python and TypeScript files. All real hits were false positives: business-development brief documents at `core/docs/bd/rsc/briefs/*.md` and `core/docs/bd/rsc/pipelines/PIPELINE_A_customer_acquisition.md` describing *other companies'* call-scoring/coaching products (Zavis, Insight7, Mainstay, Rallyware, etc.) as potential AINative partners/acquisition targets — not Paul's own Rulebook. `ZeroVoice/docs/sprintplan.md` has one unrelated mention of "call scoring" as a future feature of a different product. SD-41 remains pure build-new, versioning concept included, and the content itself does not exist as a reusable asset.
- **Paul's demo app (`salesdoctor-3-web`, Next.js + Supabase) is not present on this machine.** Searched for a local clone by folder name (`find ... -iname "*salesdoctor*"` at depth 2 and 3) and by content (`grep -rl "salesdoctor-3-web"` across JSON/MD/env files) — the only hit for the deployment URL string is this project's own copy of the PRD text, not a real clone of the demo's code. This matches the PRD's own open question ("Can we have the demo's code and the Rulebook... ?") — it genuinely has not been shared yet, and nothing about the Rulebook, call scoring, or Paul's four alert rules can be sourced from it until it is.
- **No report *template* system exists.** `core`'s `reporting.py` has real figure-bundle report CRUD (`create_report`/`get_report`/`list_reports`/`download_report`/`share_report`), but zero notion of "sections," section order, or a template object. SD-71 is a new data model layered beside this service, not an adaptation of it.
- **Mercury connector has no burn/transfer-exclusion logic.** Zero matches for "transfer," "burn," "own account" in `mercury.py`. The PRD's hard rule for SD-69 ("transfers between a company's own accounts don't count as burn") is entirely unimplemented, even though connect/sync plumbing is real.
- **No self-tuning alert logic exists anywhere** (SD-60/61) — vote *storage* can reuse the confirmed-real RLHF endpoint, but the quieting/tuning decision logic is 100% new.
- **"Alerting" and "funnel" hits on this machine are false friends.** Existing "alerting" code is Prometheus/Grafana infra monitoring (CPU, latency), unrelated to business-rule KPI alerts (SD-36/37/60/61). Existing "funnel" code is marketing/landing-page conversion funnels, unrelated to CRM deal-stage funnels (SD-29). Do not let naming overlap drive false reuse decisions.
- **No generic connector contract (test/sync/status) exists for external-tool sync.** The only `BaseConnector` found (`core-wt-8946/src/backend/app/connectors/base.py`) is shaped for ZeroMemory ingestion (Gmail/Slack/Notion/Drive/GitHub → embed → store), not for external-tool sync with row-count/error tracking. Useful as a reference pattern, not reusable as-is for SD-11.
- **Sales-Doctor-specific roles don't exist.** `core`'s `/members/invite` takes a free-form role, not the backlog's fixed enum (Executive/Sales/Marketing/Implementation and CS). `UserRole` in `models/user.py` is an unrelated role set.
- **SD-10's "detect write access" has no existing equivalent.** The credential-vault egress proxy is a generic HTTP relay with no read/write classification built in — this must be built per-tool (e.g. Stripe `rk_` vs `sk_` key prefix), not reused from the vault.

**Read-only claims that don't hold as literally as the PRD implies:**
- **ZeroPipeline's deals API is full read/write**, not read-only (`POST /deals` plus update/patch paths exist, role-gated via `require_sales_rep`). Fine for SD-85 as long as the Sales Doctor connector is deliberately scoped to call only GET routes — but the underlying service does not enforce read-only by design, contrary to what "every connector is read-only" might imply about the systems themselves.

**Repo hygiene:**
- `ledger-174-worktree` is stale (last commit 2026-10-06) relative to `ledger` main (2026-10-12, commit `645ac84`). Use `/Users/aideveloper/ledger` as authoritative; do not source anything from the worktree.

**Secrets — file paths only, values not opened or copied:**
- `/Users/aideveloper/ZeroPipeline/.env` exists. Not opened. Exclude from any copy/sync operation in Phase 2.
- `ledger/.env.local` and `.env.example` exist. Only listed, not opened.

No secrets were found during this pass's additional searches (playbook/coaching/demo search, endpoint re-verification).

---

## Sprint 1: Data and dashboard (SD-01 to SD-26)

The PRD claims sprint 1 is "mostly reuse": the scorecard adapts smb-dash, Stripe uses Ledger code, per-company keys use the credential vault, and HubSpot is the one connector built fresh. Checked against the real code: **the credential-vault claim holds** (SD-08's backend half is genuine reuse). **The Stripe claim is half-right**: the connector logic is real and reusable, but it lives in `core`, not in the `ledger` repo as the PRD's "Code we can reuse" table states. **The smb-dash claim is half-right**: the presentation layer (cards, trend chart, delta/comparison math, formatting) is real and portable, but the actual KPI *calculation* from live synced data — the hard part of SD-19 — does not exist anywhere and must be built from scratch. **The HubSpot claim holds** — confirmed as the one fresh-build connector.

| Story ID | Decision | Source repo & file path(s) | What has to change | Risks | Needs from Paul | Size check |
|---|---|---|---|---|---|---|
| SD-01 | Build new | `core/src/backend/app/main.py` (FastAPI app/health shape reference); `core/src/backend/app/zerodb/api/dedicated_postgres.py` (ZeroDB dedicated-Postgres provisioning) | New minimal FastAPI service, health endpoint, dedicated ZeroDB Postgres provisioned via existing API | Staging Railway setup and ZeroDB project creation are external/manual steps | — | 2pts looks right |
| SD-02 | Build new | None found | New model, `POST /companies`, owner = creator | None major | — | 1pt looks right |
| SD-03 | Build new | None found | `GET /companies`, `GET /companies/{id}` with ownership filter; 404 on foreign company | Must pair with SD-04's RLS so "not found" is enforced at the DB layer too | — | 1pt looks right |
| SD-04 | Adapt | `core/scripts/sync-production-schema.py` (`auto_create_rls_policy`, `ensure_rls_bypass_policy`, `sync_rls_bypass_policy_backfill`), proven by `core/src/backend/tests/test_sync_schema_rls_policy_app_layer_6897.py` | Build an equivalent schema-sync/RLS step for the new service's tables, same per-table `CREATE POLICY` shape; write company-A-reads-zero-rows-of-company-B test per table | Production DB role is not superuser — the event-trigger auto-install path does NOT work in production, only explicit app-layer policy creation does (per the test file's own docstring) | — | 3pts plausible for the mechanism, but "every company table" spans tables that don't exist until later sprint-1 stories — may need to land incrementally alongside SD-07/19/33/35/36 rather than once |
| SD-05 | Adapt | `core/src/backend/app/api/v1/endpoints/enterprise.py` (`/members/invite`, `/enterprise/members`, `/members/{member_id}/role`) | Wrap existing invite/list/role endpoints; add a Sales-Doctor-side role enum since core's invite takes free-form role | Confirm "tenant" maps cleanly onto "company" or needs a translation layer | — | 2pts looks right |
| SD-06 | Reuse as is | `core/src/backend/app/api/v1/consolidated/api_keys.py` (`POST /api/v1/public/api-keys/verify`) — confirmed the canonical AINative identity-verification endpoint | Wire frontend/middleware to this; no core changes needed | AI Kit Auth (client package) not located on this machine — confirm its existence/location before assuming full flow is covered | — | 2pts looks right, possibly 1pt given directness of reuse |
| SD-07 | Build new | None found | `GET /companies/{id}/connections`, aggregating per-tool status; "not connected" vs "empty data" must be explicit | Depends on SD-08/SD-11 | — | 2pts looks right |
| SD-08 | Reuse as is (backend) / Build new (UI) — primary: Build new | `core/src/backend/app/schemas/credential_vault.py`, `POST /api/v1/cloud/credentials` + rotate endpoint | Call existing vault endpoints; build Sales-Doctor-side "paste a key" UI/wrapper | None major — vault schema (encrypted value, type validation, domain scoping) is solid | — | 2pts looks right |
| SD-09 | Build new | No Google OAuth flow specific to this use case found | New OAuth flow, store resulting token via credential vault | Token-refresh handling adds real complexity | Needs real Google OAuth client ID/secret and consent-screen scopes | 3pts looks right, possibly tight with token-refresh handling |
| SD-10 | Build new | `credential_vault.py`'s `EgressRequest`/`EgressResponse` is the underlying proxy primitive, but has no read/write classification | Build per-tool "test" logic (safe read call, 401/403 handling, scope inspection where possible) | True write-access detection may not generalize as one mechanism across tool types | — | 2pts likely too low for full write-detection scope — recommend keeping 2pts for "works/fails" only, moving true write-access detection into each connector's own contract (SD-11) |
| SD-11 | Build new | `core-wt-8946/src/backend/app/connectors/base.py` (ZeroMemory-shaped reference pattern, not directly reusable) | New `BaseConnector` with `test()`/`sync()`/`status()`, sync-run recording, specific to external-tool ingestion | Architectural linchpin for SD-13 through SD-18 and every later connector (SD-64 onward) — wide blast radius if the contract is wrong | — | 3pts (max) correctly sized as the biggest allowed unit |
| SD-12 | Build new | Depends on SD-11's sync-run recording; no existing sync-log table/endpoint | New table + `GET /companies/{id}/sync-runs` | None major | — | 2pts looks right |
| SD-13 | Build new | None found (HubSpot grep hits elsewhere were unrelated false positives) | Full HubSpot client: leads/deals/meetings, stage-ID preservation, idempotent rerun | Confirms PRD's own claim — "HubSpot is the one connector built fresh" | — | 3pts (max) looks right |
| SD-14 | Build new | None found | Cleaning-rule engine: strip test/sandbox/internal rows, normalize stage IDs, count removed per rule | Needs a company-configurable rule format decision | — | 3pts plausible but tight — three distinct behaviors bundled; see Proposed splits |
| SD-15 | Reuse as is (connect) / Adapt (sync) — primary: Adapt | `core/src/backend/app/api/v1/ledger/stripe_revenue.py` — confirmed real, enforces Stripe Restricted key (`rk_...`) read-only | Wire sync job to existing connect/read logic; confirm idempotent rerun | Strongest reuse case in sprint 1 — read-only claim is actually enforced here, unlike the generic egress proxy | — | 2pts looks right |
| SD-16 | Build new | None found (Zoom/Fireflies grep hits were false positives) | Full call-recorder client for whichever tool is chosen | Doubles if both Zoom and Fireflies must ship before the decision lands | Needs the first company's actual call-recorder choice (Zoom or Fireflies) | 3pts looks right for one recorder |
| SD-17 | Build new | None found | Accept pasted report, store with date, label "imported" on scorecard | None major | — | 2pts looks right |
| SD-18 | Build new | Depends on SD-11's `sync()`; core's existing Celery infra (`src/backend/app/celery_tasks/`) reusable for scheduling mechanism itself | Scheduler reusing core's Celery setup; sync logic itself is new | None major | — | 2pts looks right |
| SD-19 | Build new (calculation) / Adapt (presentation) — primary: Build new | Calculation: none found. Presentation: `smb-dash/src/components/kpi-cards/KPICard.tsx`, `KPICardGrid.tsx`, `MetricValue.tsx`, `KPIEmptyState.tsx` — real, portable | Build real Python KPI-calculation service from synced data; port card UI (already handles missing-value empty state, a good sign for the "missing not zero" rule) | PRD's "adapt smb-dash" framing overstates what's reusable — the hard part (calc) has zero existing code | — | 3pts (max) looks right, bundles two real jobs |
| SD-20 | Build new | `smb-dash/src/lib/kpi/metricDictionary.ts` has a metric catalog that could inform a source/label model, but no verified/watch/corrected/missing concept exists | New label/source-tracking fields on the KPI model | None major | — | 2pts looks right |
| SD-21 | Adapt | `smb-dash/src/lib/kpi/metricUtils.ts` (`getMetricsByCategory`, `getExecutiveMetrics`) — real, direct category-filter logic | Port category-filter pattern to the 4 roles; ensure identical underlying data across views | Low risk | — | 2pts looks right |
| SD-22 | Adapt | `smb-dash/src/hooks/useTrends.ts`, `KPICard.tsx`/`ComparisonTooltip.tsx`, `src/lib/kpi/comparison.ts` (`getComparisonPeriod`) | Port trend-fetching + comparison date math against real multi-week history table | None major | — | 2pts looks right |
| SD-23 | Adapt | `smb-dash/src/lib/kpi/deltaUtils.ts` — confirmed real (`getDeltaDirection`, `formatDeltaPercent`, `formatDeltaAbsolute`) | Port directly; "no change not zero" maps onto existing `null` handling (returns 'neutral', distinct from 0) | Low risk — strongest adapt case alongside SD-21 | — | 2pts looks right |
| SD-24 | Build new | None found | Set/change per-KPI goal endpoint; status-calc function (value vs goal) | None major | — | 1pt looks right |
| SD-25 | Build new | None found for PDF; smb-dash formatting utils help CSV consistency | CSV export straightforward; PDF needs a rendering-library decision | PDF generation approach undecided — common source of underestimation | — | 2pts plausible but watch in sprint retro |
| SD-26 | Build new (verification, not new code) | Depends entirely on SD-19 + real AINative Lab data synced | Data-reconciliation/QA pass against real numbers | Cannot run until SD-19 is live and AINative Lab's own data is connected | — | 2pts looks right as a verification task once upstream works |

---

## Sprint 2: Actions and coach (SD-27 to SD-56)

Everything Paul asked for in his brief for the first company sits in sprints 1 and 2. This section carries forward unchanged from the first pass, apart from the corrections in this document: a single primary Decision per story, the new "Needs from Paul" column replacing inline "Blocked" language, and the recount in the Summary section below.

| Story ID | Decision | Source repo & file path(s) | What has to change | Risks | Needs from Paul | Size check |
|---|---|---|---|---|---|---|
| SD-27 | Build new | None found. `core`'s Ledger package has cash/burn/revenue, not retention/CAC | GRR/NRR/CAC calculation in Python from synced HubSpot+Stripe data | Formula-convention sign-off needed; missing-input-shows-as-missing must be deliberate | — | 3pts looks right if SD-15 data is already synced; otherwise effectively blocked on SD-15 |
| SD-28 | Build new | None found | Business-hours-aware SLA calc against lead-response timestamps | Needs a new company business-hours config (timezone, work days) | — | 2pts looks right |
| SD-29 | Build new | None found (only unrelated marketing-funnel hits) | Stage-conversion math + dark-deal detection + parked/slipped classification | Bundles 3 distinct behaviors into 1 story | — | See Proposed splits |
| SD-30 | Build new | None found | Days-signup-to-launch per account, 60/90-day bucket counts | No connector supplies a "launch" timestamp until sprint 3 (ClickUp/Linear) or a manual field | Needs confirmation of how "launch" is captured for the first company until a connector exists | 2pts still right for the calc itself once data exists |
| SD-31 | Build new | None found | Weighted risk score: inactivity + support tickets + launch status, anonymized account-level only | Support-ticket signal has no connector until sprint 3 (Zendesk/Intercom) | — | See Proposed splits |
| SD-32 | Build new | None found | Threshold rule: deals above a size bucketed separately | Low risk once SD-13 deal-size data exists | — | 2pts looks right |
| SD-33 | Build new | None found | Role-based move-generation/ranking engine (max 5, most urgent first, linked to KPI) | Non-trivial ranking algorithm disguised as a simple list — "most urgent" needs a defined urgency score across heterogeneous move types | — | 3pts tight; likely fine for a sprint-2 rule-based MVP, flag smarter ranking as future work |
| SD-34 | Build new | None found | Check-off endpoint + team-visible state; custom-move data model | Low risk | — | 2pts looks right |
| SD-35 | Build new | None found | Account Health list combining SD-31's risk reasons + contacts + SD-30's launch milestones + mandatory next-action | Directly depends on SD-30/SD-31 landing first — sequencing risk | — | 3pts looks right assuming SD-30/31 land first |
| SD-36 | Build new | None found (all local "alerting" hits are unrelated infra/Prometheus) | Rule engine: 4 rules, each with cooldown + no-duplicate-while-cooling | Everything here is buildable once the rule definitions exist | **Paul's "four launch rules" are never specified anywhere in the source docs** — need the actual rule definitions (thresholds, conditions) before this can be built, not just started | Cannot be sized with confidence until the rules are known |
| SD-37 | Build new | None found | Auto-resolve on green + manual ack/resolve on top of SD-36 | Depends on SD-36 | Same rule-definitions blocker as SD-36 | 2pts looks right |
| SD-38 | Reuse as is (platform) / Build new (wiring) — primary: Reuse as is | `core/src/backend/app/api/v1/endpoints/rlhf.py:97` — `POST /{project_id}/rlhf/feedback`, confirmed real, working `RLHFService` | Thin wrapper/vote-toggle calling this existing endpoint | Low risk — genuine confirmed reuse; ensure wiring doesn't hit one of the 3 other RLHF-shaped endpoints in this codebase | — | 1pt looks right, possibly generous given the platform endpoint is fully built |
| SD-39 | Adapt | `core/src/backend/app/api/v1/endpoints/agent_events_sse.py` — real, working SSE pattern via Postgres LISTEN/NOTIFY (`AgentEventBus`) | Adapt the SSE/LISTEN-NOTIFY pattern for an alerts-stream endpoint (not the agent-specific class itself) | Low-moderate — pattern proven, but a new event-bus instance for alerts is still real work | — | 2pts looks right |
| SD-40 | Adapt | `core/src/backend/app/api/v1/endpoints/emails.py` (`POST /send`, mounted at `/public/v1/emails`), working Resend-backed health check | Call existing send endpoint with per-person move content; build digest template + opt-out flag (new) | Low risk on sending mechanism; digest/opt-out logic is new | — | 2pts looks right |
| SD-41 | Build new | None found anywhere (Rulebook doesn't exist, re-confirmed by broader search — see Contradictions section). Embeddings endpoints are real (`embed-and-store`, `semantic-search`) but at a different path than the endpoints doc claims — see Endpoint corrections | Build Rulebook data model from scratch; wire to embeddings service at its real, corrected path | The infra/code side is fully buildable once content is supplied | **Paul's actual Rulebook content does not exist on this machine**, and whether it can be stored in ZeroDB is an open PRD question — need both the content and that confirmation before this can finish, though the data model and embeddings wiring can start now | 3pts-buildable once content is supplied; infra work alone is not blocked |
| SD-42 | Reuse as is (quarantine) / Adapt (AI Kit Safety) — primary: Adapt | `core/src/backend/app/api/v1/endpoints/security_quarantine.py` — confirmed real, exact match to the claimed `/api/v1/public/security/quarantine` path | Quarantine call needs zero changes; AI Kit Safety (PII masking) not verified — no AI Kit repo located on this machine | Low risk on quarantine; AI Kit Safety's existence/location unverified | — | 2pts looks right for the backend-wiring half |
| SD-43 | Build new | None found. Will call confirmed-real `POST /api/v1/chat/completions` | Scoring logic: prompt construction citing Rulebook rules, rejection on no-rule, discard-after-scoring | Sequencing risk is real even once unblocked | Same Rulebook-content blocker as SD-41 — "every score cites a rule" cannot be built or tested without real Rulebook content | 3pts looks right for the logic itself once SD-41's content exists |
| SD-44 | Build new | None found | Aggregate scores to team level only, never expose individual rep | Low complexity — mostly a constraint on SD-43's output | — | 1pt looks right |
| SD-45 | Build new | None found | List unmatched calls with a stated reason | Depends on SD-16 + SD-13 both live | — | 1pt looks right |
| SD-46 | Build new | None found (novel concept); leans on the same embeddings/semantic-search endpoint as SD-41 | Group buyer questions by meaning; repeat-count aggregation | Depends on the same embeddings path correction noted above | — | 3pts looks right |
| SD-47 | Build new | None found | Save one answer per group, visible to team | Low risk once SD-46 exists | — | 1pt looks right |
| SD-48 | Build new | None found. Will call `POST /api/v1/chat/completions` | Draft-only follow-up generation, zero send capability by design | Real risk is governance — must verify in review that no send path is reachable | — | 2pts looks right |
| SD-49 | Build new | None found (novel concept) | "Biggest findings" pass over already-synced, already-cleaned data, all arithmetic in code | Directly depends on SD-13/14/15 landing first | — | 3pts looks right assuming upstream syncs exist; flag sequencing |
| SD-50 | Build new | None found | CRUD: save 3 named+dated changes, surface on dashboard, feed SD-33's ranking | Low-moderate — mostly data modeling + a feed hookup | — | 3pts looks a bit generous for largely-CRUD scope, not flagging a change |
| SD-51 | Build new | None found | Pick 5-6 KPIs from the available set to feature | Depends on full sprint-1 KPI catalog existing first | — | 2pts looks right |
| SD-52 | Build new | None found | Help-request form/endpoint storing company/requester/gap/tool, founder sees confirmation | Not specified which channel notifies AINative internally (Slack/email) | Needs a decision on which internal channel receives these requests | 2pts looks right |
| SD-53 | Build new | None found | Contextual help offers next to 3 real gap types (missing connector, report data gap, coach finding) | "Never shows when gap isn't real" needs 3 real gap-detectors, not a static banner | — | 2pts may be tight for 3 distinct detectors — flagged for visibility, not a formal split |
| SD-54 | Build new | None found | Admin/Paul list view over SD-52's requests, strict per-company visibility | Low risk — filtered list with RLS already required elsewhere (SD-04) | — | 2pts looks right |
| SD-55 | Build new | None found | Static feed listing each ZeroDB feature + screen it powers | Very low risk | — | 1pt looks right, arguably generous |
| SD-56 | Build new | None found | Build-log data model: start/finish/hours per milestone, before/after weekly-report comparison | Accuracy depends on disciplined manual data entry — a process risk, not code risk | — | 2pts looks right |

---

## Sprint 3: Delivery and onboarding (SD-57 to SD-68, SD-91 to SD-95)

| Story ID | Decision | Source repo & file path(s) | What has to change | Risks | Needs from Paul | Size check |
|---|---|---|---|---|---|---|
| SD-57 | Adapt | `core/src/backend/app/api/v1/endpoints/sync_connections.py:182` — `GET /api/v1/public/memory/v2/connections/authorize`, confirmed real and mounted exactly as the endpoints doc claims (re-verified this pass, see Endpoint corrections) | Wire company-scoped Slack connect to this endpoint; enforce approved-private-channels allow-list (no existing enforcement point found) | Allow-list enforcement is new work, not present in the platform endpoint | — | 2pt looks right |
| SD-58 | Build new | `core/src/backend/app/api/v1/endpoints/memory_actions.py:6` — `POST /api/v1/public/memory/v2/actions/slack/send`, confirmed real | Scheduling + delivery service calling this existing Slack send action | Depends entirely on SD-57 | — | 2pt reasonable |
| SD-59 | Build new | None found | Nudge-trigger service after call scoring (SD-43); draft/note only | Must not reuse any "send message" code path — needs an explicit code boundary | — | 2pt reasonable |
| SD-60 | Build new | Vote storage reuses confirmed-real `rlhf.py`; no tuning logic exists anywhere | Rule-quieting algorithm (vote-ratio threshold) on top of existing storage | Nothing else blocks the code itself | **"Mostly Noise" threshold is undefined in the backlog** — needs a product decision from Paul/the user on what ratio counts as "mostly" before the algorithm can be built correctly | 3pt plausible but tight; needs the threshold defined first |
| SD-61 | Build new | Depends on SD-60's own output | Thin read endpoint over SD-60's data | None beyond SD-60 dependency | Same threshold-definition dependency as SD-60 | 1pt looks right |
| SD-62 | Build new | None found — no wizard framework located anywhere | Multi-step setup: connect tools → First Read (SD-49) → 3 changes (SD-50) → KPIs (SD-51) → monitoring toggle | Chains 5 other stories as prerequisites | — | See Proposed splits |
| SD-63 | Build new | None found | Step-completion persistence (likely one NoSQL row per company) | Low risk | — | 1pt looks right |
| SD-64 | Build new | None found | New ClickUp REST connector via shared contract (SD-11) | ClickUp OAuth app registration is an external prerequisite, not yet confirmed | — | 3pt reasonable |
| SD-91 | Build new | None found | Linear GraphQL connector via shared contract | Linear uses GraphQL, not REST — contract needs to generalize or this adds contract work | — | 2pt looks right only if SD-64 ships first and the contract genuinely generalizes |
| SD-65 | Build new | None found | Zendesk tickets-per-account connector, no customer user details stored | "No user details" constraint needs enforcement at sync/storage layer, not just display | — | 3pt reasonable |
| SD-92 | Build new | None found | Intercom connector, same shape as SD-65 | Same data-minimization risk | — | 2pt looks right once SD-65's pattern exists |
| SD-66 | Build new | None found; SD-13 (HubSpot) itself used as the shape reference | Same funnel-data shape as HubSpot | If HubSpot's data shape isn't finalized first, nothing stable to match | — | 3pt reasonable, contingent on SD-13 first |
| SD-93 | Build new | None found | Pipedrive, same shape as SD-66 | Same HubSpot-shape dependency | — | 2pt looks right once SD-66's pattern exists |
| SD-94 | Build new | None found | Attio, same shape as SD-66 | Same dependency | — | 2pt looks right once SD-66's pattern exists |
| SD-67 | Built | None found at the time; shipped as a new `GongConnector` (app/connectors/gong.py) following SD-65/SD-92's shape | Gong call-recorder connector via shared contract | Resolved by precedent: 14+ connectors already subclass `BaseConnector` successfully, which is itself proof the contract generalizes — no open dependency on this score. Gong still needs a real company-supplied OAuth/API credential before a *live* sync can run (same shape as SD-09's Google OAuth gap); that is an operational prerequisite tracked separately, not a build blocker | — | 3pt reasonable |
| SD-95 | Build new | None found | Fathom, same shape as SD-67 | Same dependency | — | 2pt looks right once SD-67's pattern exists |
| SD-68 | Adapt | `core/src/backend/app/api/v1/ledger/quickbooks.py` (356 lines) — real, correctly-wired OAuth connect + sync | Wire Sales Doctor's connections UI to these endpoints; add expense-by-category shaping if not already present | Cannot be verified end-to-end against the real Intuit Accounting API until the external issue below is resolved | **Confirmed live blocker, core#7624 (open)**: the Intuit app is stuck on Development keys, so every real call 403s regardless of code correctness — this is an Intuit production-review action item for the user, not something code can fix | 2pt right for the adaptation itself |

---

## Sprint 4: Investor report (SD-69 to SD-77)

| Story ID | Decision | Source repo & file path(s) | What has to change | Risks | Needs from Paul | Size check |
|---|---|---|---|---|---|---|
| SD-69 | Adapt | `core/src/backend/app/api/v1/ledger/mercury.py` — connect/sync plumbing real (confirmed via `ledger`'s proxy, platform-level key) | Add burn/transfer-exclusion logic — confirmed absent (zero matches for "transfer"/"burn"/"own account") | Financially sensitive, feeds investor report — likely understates effort if assumed to be pure wiring | — | See Proposed splits |
| SD-70 | Reuse as is | `core/src/backend/app/api/v1/ledger/kpis.py` — endpoints doc confirms `GET /api/v1/ledger/kpis/summary` and `/trends` as live | Call existing summary/trends endpoints from the scorecard | Not independently re-verified in this pass — recommend a spot-check | — | 2pt looks generous for pure reuse, could be 1pt; leaving as-is per "don't silently change estimates" |
| SD-71 | Build new | `core/src/backend/app/api/v1/ledger/reporting.py` exists but has no template/section concept (confirmed via its Pydantic models) | New template data model (ordered sections) + CRUD endpoints | None of the PRD's "standard sections" exist as a structured concept anywhere | — | 2pt is light for a new data model + CRUD + getting the standard-sections list right — reasonable only if scope stays to section-list, not rendering |
| SD-72 | Adapt | `core/.../ledger/reporting.py` — `create_report`/`get_report` real and structurally close | Extend figure-bundle model to carry source/pull-time/label per number, read from SD-71's template | Depends on SD-71 landing first; "missing source shows as missing" must be enforced at this layer | — | 3pts looks right, contingent on SD-71 |
| SD-73 | Build new | Chat completions endpoint exists per endpoints doc — not independently re-verified | Prompt/service layer drafting commentary from SD-72's numbers only, number-locking constraint | "Never a number" constraint needs structural enforcement (locked tokens/placeholders), not prompt discipline alone | — | 2pt tight if the locking mechanism needs care; reasonable if a simple template-with-placeholders works |
| SD-74 | Build new | Same chat-completions dependency as SD-73 | Conversational edit layer on top of SD-73's draft, same number-locking constraint | Compounds SD-73's structural risk across multiple conversational turns | — | 3pts reasonable, tightly coupled to SD-73's design |
| SD-75 | Reuse as is | `core/src/backend/app/api/v1/ledger/signatures.py` — confirmed real (`list_signatures`, `get_badge_count`, `submit_review`, `submit_signature`) | Wire report-approval to `submit_signature`, naming version + timestamp | Low risk — genuinely reusable, already-built service | — | 2pt may be generous for pure wiring — could be 1pt, leaving as-is |
| SD-76 | Adapt | Resend send endpoint exists per endpoints doc; `reporting.py`'s `share_report` (confirmed real) may cover part of "send to list" | Gate sending on SD-75's approval state; confirm/build recipient-list model | `share_report` might be single-link sharing, not a managed add/remove recipient list — needs direct inspection before Phase 2 | — | 2pt plausible but unverified — recommend one more direct read of `share_report`'s body before Phase 2 starts |
| SD-77 | Adapt | `core/.../ledger/reporting.py` — `download_report` endpoint confirmed real | Confirm download format is/can be spreadsheet (not verified — only route existence grepped) | Low risk if already spreadsheet-shaped; otherwise a format-conversion gap | — | 1pt looks right pending a quick follow-up read |

---

## Sprint 5: AI tools, portfolio and AINative products (SD-78 to SD-90, SD-96, SD-97)

| Story ID | Decision | Source repo & file path(s) | What has to change | Risks | Needs from Paul | Size check |
|---|---|---|---|---|---|---|
| SD-78 | Adapt | `core`: `src/backend/app/api/v1/endpoints/public_mcp.py`, `mcp.py`, `services/mcp_service.py`, many `mcp_*_handler.py` files | Existing MCP infra serves AINative's own products — needs a new Sales-Doctor-specific handler/tool set exposing read-only company numbers, following the same pattern | Must enforce strict read-only exposure — confirm no handler pattern defaults to write | — | 3pts looks right if following an existing handler pattern; could slip to 4-5 if the framework needs extension for Sales Doctor's data model |
| SD-79 | Build new | `core`: `chat.py` (`/api/v1/chat/completions`, not independently opened this pass) | Investor-update skill (freshness check, gap listing, draft) is new business logic calling chat completions | Depends on SD-72 (report builder) and SD-20 (freshness labels) existing first | — | 2pts reasonable assuming SD-72/SD-20 already did the hard data work |
| SD-80 | Build new | None found | New per-company investor invite + granular visibility scoping — no existing scoped-sharing mechanism anywhere | Needs its own authorization model distinct from team roles (SD-05) | — | See Proposed splits |
| SD-81 | Build new | None found | Specific instance of SD-80 (inviting Paul) — no separate endpoint | Pure dependency risk, not a code risk | — | 2pts fine as "exercise SD-80 for one real company," assuming SD-80 done |
| SD-82 | Build new | None found | Cross-company query scoped to "companies that invited me" — inverts the usual company-scoped RLS model | High RLS risk — exactly the kind of cross-tenant read the PRD says must be tested before real data connects; no existing pattern found | — | See Proposed splits |
| SD-83 | Adapt | `core`: `src/backend/app/zerodb/lakehouse/` (`query_engine.py`, `analytics.py`, `scoped_query.py`) — real, substantial | Needs a Sales-Doctor-specific anonymization layer (strip company identifiers) on top | Not confirmed whether lakehouse's existing query patterns support anonymized cross-tenant aggregation without custom work | — | 3pts plausible but unverified — flag for a closer read of `scoped_query.py` before sprint 5 starts |
| SD-84 | Build new | None found | Private coach notes: Right Side Capital can read, company explicitly cannot — inverse of normal RLS | Same RLS-novelty risk as SD-82, no existing inverted-visibility pattern | — | 2pts looks right — simpler than SD-82 (single party), but RLS novelty is still real work |
| SD-85 | Reuse as is (read paths only) | `/Users/aideveloper/ZeroPipeline/app/routers/deals.py`, `app/services/deal_service.py`, `app/schemas/deal.py` — real, working, role-gated, idempotent, audited | Thin read-only client wrapper calling only GET/list routes | API itself is read-write (`POST /deals` + update/patch exist) — read-only must be enforced at the Sales Doctor connector layer, not assumed from the service | — | 3pts looks right, possibly 2pts since the hard work (the API) already exists |
| SD-86 | Build new | None found anywhere on this machine; `ledger` only wires QuickBooks, not ZeroBooks | Likely a much bigger project than one connector story if no ZeroBooks backend exists at all | Cannot validate size until the blocker below is resolved | **No ZeroBooks repository or API exists on this machine** — need confirmation of whether it exists elsewhere, or isn't built yet, before this story can be sized or started | Potentially an order-of-magnitude bigger than 3pts if the backend itself needs to be built — see Proposed splits |
| SD-87 | Reuse as is (read paths only) | `/Users/aideveloper/service-os/src/routes/tickets.routes.ts`, `src/controllers/tickets.controller.ts` — real, documented `GET /api/tickets`, org-scoped, paginated | Thin read-only client pulling tickets per account | service-os is Node/TS — this is an HTTP client integration, not a code port; account-matching logic (ticket → company/account) is real work | — | 3pts looks right |
| SD-88 | Build new | None — external Google-owned service | Integration glue once credentials exist | None beyond the credential dependency | **Needs a Google Cloud project, OAuth credentials, and a property-access-model decision from the user** before any code can be written | 3pts plausible once credentials exist; the credential decision itself blocks start |
| SD-89 | Adapt | `core`: `context_graph.py` (real `GraphRAGRequest`, `/traverse`, `/neighbors`, `/graph_stats`, `/merge_entities`), `graphrag_prospect.py`, `chat.py` — exact route paths for graphrag/contradictions re-verified this pass, see Endpoint corrections | Sales-Doctor-specific "ask the coach" wrapper scoped to one company's Rulebook/KPI/commitment data, with citation formatting | "Nothing is invented" needs the wrapper to strictly ground every response, including explicit refusal-to-answer testing when no graph path exists | Depends on SD-41's Rulebook content existing for the coaching-domain portion of this feature to be meaningful | 3pts tight — reasonable if the graph API already covers the KPI domain; the Rulebook-grounded half is gated on SD-41's content |
| SD-90 | Adapt | `core`: `zeromemory.py`, `zeromemory_context.py`, `services/memory/zeromemory.py` (remember/recall) | Sales-Doctor-specific wrapper: save a "commitment" tagged company+date, recall-by-date query | Not confirmed whether the existing recall API supports date-range/point-in-time queries natively — may need extra filtering/indexing if recall is semantic-only | — | 3pts plausible; flag for a re-check of date-filtered recall capability |
| SD-96 | Reuse as is (connect/test/disconnect) / Adapt (data shape) — primary: Adapt | `core/src/backend/app/api/v1/ledger/integrations.py` — confirmed real, generic connect/test/rotate/disconnect, `zero_invoice` directly in its enum | Connection plumbing is genuine reuse; invoice-specific data-shaping (sent/paid/overdue) on top is new | Low-to-moderate — hardest part (auth/lifecycle) already proven | — | 2pt looks right — connection reuse genuinely offsets what would otherwise be a 3pt new-connector story |
| SD-97 | Build new | No GTM MCP server source repo found — only a packaged dependency tarball (`ainative-website/pkbibi-gtm-mcp-1.2.0.tgz`) | Integration work once a path is chosen | None beyond the sourcing decision | **Need the user to confirm which path** (AINative's own GTM MCP vs. Google's own read-only Ads server) and supply source if the former | 3pts plausible for either path alone, but the decision itself is unresolved |

---

## Proposed splits

Per-story size estimates are **not** changed in this document or in the backlog — these are proposals only, for the user to accept or reject. Every story below keeps its original backlog point value unless and until the user decides otherwise.

| Story | Current pts | Why it looks bigger | Proposed split |
|---|---|---|---|
| SD-04 | 3 | "Every company table" spans tables that don't exist until later sprint-1 stories land | Not a point-count split — a sequencing note: land RLS incrementally alongside SD-07/19/33/35/36 as each table is created, rather than as one upfront pass covering tables that don't exist yet |
| SD-10 | 2 | Generic "detect write access" may not generalize across tool types | Keep 2pts for works/fails only; push true write-access detection into each connector's own contract (SD-11) rather than a shared mechanism |
| SD-14 | 3 | Three distinct behaviors bundled: strip rows, normalize stage IDs, count removed per rule | If HubSpot stage-ID normalization needs heavy mapping config once built, split into (a) generic strip/count rule engine and (b) HubSpot-specific stage-ID map, ~2pts each |
| SD-25 | 2 | PDF rendering approach is undecided | Not a split — flagged as an estimation risk to watch once a rendering library is chosen |
| SD-29 | 3 | Bundles 3 distinct calculations: stage-conversion rates, dark-deal detection, parked/slipped classification | Split into **SD-29a** "Funnel stage conversion rates" (2pts), **SD-29b** "Dark deal detection" (2pts), **SD-29c** "Parked/slipped deal classification" (2pts) — new titles/AC drafted below |
| SD-31 | 3 | Bundles 3 independent signals (inactivity, support tickets, launch status); the ticket signal has no connector until sprint 3 | Split into **SD-31a** "Churn risk from inactivity + launch status" (2pts, sprint 2) and **SD-31b** "Add support-ticket signal to churn risk" (2pts, sprint 3, depends on SD-65/92) — new titles/AC drafted below |
| SD-53 | 2 | 3 independent gap-detectors needed (missing connector, report data gap, coach finding) | Not large enough to force a split — flagged for visibility only |
| SD-60 | 3 | "Mostly Noise" threshold is undefined — a product decision, not a code gap | No split proposed; needs the threshold defined by Paul/the user before the estimate itself can be trusted |
| SD-62 | 3 | Chains 5 other stories as prerequisites (connect tools, First Read, 3 changes, KPIs, monitoring toggle) | Split into **SD-62a** "Guided setup wizard shell and navigation" (2pts) and **SD-62b** "Wire each setup step to its dependency" (2pts) — new titles/AC drafted below; net +1pt vs. current 3pt |
| SD-69 | 3 | Burn/transfer-exclusion logic is confirmed completely absent from the Mercury connector, and is financially sensitive (feeds the investor report) | Split into **SD-69a** "Mercury connect/sync wiring" (2pts) and **SD-69b** "Transfer-exclusion logic for burn calculation" (2pts) — new titles/AC drafted below; net +1pt vs. current 3pt |
| SD-80 | 3 | Bundles a new access-control model (invite/revoke) with a separate, harder problem (per-section visibility scoping) | Split into **SD-80a** "Invite and revoke investor access" (2pts) and **SD-80b** "Section-level visibility scoping for investors" (2pts) — new titles/AC drafted below; net +1pt vs. current 3pt |
| SD-82 | 3 | Inverting the company-isolation RLS model for cross-tenant investor reads is itself a significant design/security task, bundled with the UI/endpoint that uses it | Split into **SD-82a** "RLS policy and data model for investor-scoped cross-company reads" (2pts) and **SD-82b** "Portfolio list endpoint" (1pt) — new titles/AC drafted below; net flat at 3pts total but separates the security-critical half from the UI half |
| SD-86 | 3 | No ZeroBooks repo or API exists anywhere on this machine — this may not be a connector story at all | Cannot be split meaningfully until the blocker (does a ZeroBooks backend exist elsewhere?) is answered. If no backend exists, this needs re-scoping as a multi-story mini-project, not one 3pt connector — proposing no split yet, just flagging the risk |
| SD-89 | 3 | Citation/no-invention testing scope is unclear until SD-41's Rulebook content exists | Not a split — flagged as tight, contingent on SD-41 |

### Draft split stories (titles, points, acceptance criteria)

**SD-29a — Funnel stage conversion rates** (2pts)
As a sales leader, I want conversion rates between each funnel stage calculated in code, so that I see where deals stall. *AC: Conversion between consecutive stages is calculated in code from synced deal-stage history. No AI call does any arithmetic. A missing stage-history input shows as missing, not zero.*

**SD-29b — Dark deal detection** (2pts)
As a sales leader, I want deals with no activity past a set number of days flagged as dark, so that stalled deals stand out. *AC: A dark deal is defined as one with no logged activity past a company-configurable day threshold. The threshold can be changed per company. Dark deals are listed separately from active deals.*

**SD-29c — Parked and slipped deal classification** (2pts)
As a sales leader, I want parked and slipped deals separated from active deals, so that funnel averages aren't skewed by stalled work. *AC: A parked deal and a slipped deal are each defined by explicit, code-checkable criteria (e.g. explicit parked flag vs. missed expected-close date). Both are shown in their own groups, separate from the main funnel totals.*

**SD-31a — Churn risk from inactivity and launch status** (2pts)
As a CS leader, I want a churn risk score from inactivity and launch status, so that silent accounts show up early even before support-ticket data is connected. *AC: Risk combines anonymized account-level inactivity and launch status (no individual user data). Each flagged account lists its reasons. Risk is calculated in code, not by an AI call.*

**SD-31b — Add support-ticket signal to churn risk** (2pts, depends on SD-65/SD-92)
As a CS leader, I want support ticket volume added to the churn risk score, so that risk reflects the full multi-signal picture Paul asked for. *AC: Ticket count/recency from a connected support tool (Zendesk or Intercom) is added as a third weighted signal to SD-31a's score. No customer user personal data is stored. A company with no support-tool connection keeps the SD-31a score unchanged, not a lower one.*

**SD-62a — Guided setup wizard shell and navigation** (2pts)
As a new company, I want a guided setup flow with clear steps, so that I know what's left before I'm live. *AC: A wizard shows the ordered steps (connect tools, First Read, three changes, KPIs, monitoring) with current position and completion state. Navigating between completed steps doesn't lose progress. The shell itself has no dependency on any individual step's data being ready.*

**SD-62b — Wire each setup step to its dependency** (2pts, depends on SD-49, SD-50, SD-51, SD-62a)
As a new company, I want each setup step to actually do its job, so that finishing setup means I'm really live. *AC: The connect-tools step calls the real connections flow. The First Read step runs SD-49's diagnostic and blocks progress until it completes. The three-changes and KPI-picker steps call SD-50 and SD-51 directly. Finishing the last step turns on real monitoring, not a placeholder state.*

**SD-69a — Mercury connect/sync wiring** (2pts)
As a founder, I want Mercury connected for cash and transaction data, so that my report has real numbers. *AC: Cash, transactions and account balances are read via Mercury's read-only API, using the platform's existing connect/sync plumbing. A rerun does not create duplicate transactions.*

**SD-69b — Transfer-exclusion logic for burn calculation** (2pts, depends on SD-69a)
As a founder, I want transfers between my own accounts excluded from burn, so that the number is honest. *AC: A transaction between two accounts both owned by the same company is identified and excluded from the burn calculation. The exclusion logic is calculated in code and is testable against a synthetic transaction set. Burn with and without the exclusion is both visible for audit purposes.*

**SD-80a — Invite and revoke investor access** (2pts)
As an owner, I want to invite my investor and remove their access at any time, so that sharing is mine to control. *AC: An invited investor can sign in and is scoped to one company. The owner can revoke access at any time, immediately ending the investor's ability to read that company's data.*

**SD-80b — Section-level visibility scoping for investors** (2pts, depends on SD-80a)
As an owner, I want to choose which parts of my data my investor sees, so that I control the level of detail shared. *AC: The owner can toggle visibility per report section or data area (e.g. hide cash details, show only the scorecard). An investor only ever sees the sections currently toggled on, re-checked on every read, not just at invite time.*

**SD-82a — RLS policy and data model for investor-scoped cross-company reads** (2pts)
As a developer, I want a row-level security policy for "companies that invited me," so that an investor's cross-company read is as safe as a company's own single-tenant read. *AC: A test using investor X's identity reads only the companies that explicitly invited X, zero others, at the database layer, not just the API layer. The policy is proven before any real investor account is connected.*

**SD-82b — Portfolio list endpoint** (1pt, depends on SD-82a)
As an investor, I want a list of the companies that invited me, so that I see them together. *AC: `GET /portfolio` returns only companies that invited the calling investor, with each one's current status. An investor with zero invitations sees an empty list, not an error.*

---

## Summary

Counted directly from the five sprint tables above — one primary decision per story, 97 stories total.

| Sprint | Reuse as is | Adapt | Build new | Total |
|---|---|---|---|---|
| Sprint 1 (SD-01–SD-26) | SD-06 → **1** | SD-04, SD-05, SD-15, SD-21, SD-22, SD-23 → **6** | SD-01, 02, 03, 07, 08, 09, 10, 11, 12, 13, 14, 16, 17, 18, 19, 20, 24, 25, 26 → **19** | **26** |
| Sprint 2 (SD-27–SD-56) | SD-38 → **1** | SD-39, SD-40, SD-42 → **3** | SD-27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 41, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55, 56 → **26** | **30** |
| Sprint 3 (SD-57–SD-68, SD-91–SD-95) | — → **0** | SD-57, SD-68 → **2** | SD-58, 59, 60, 61, 62, 63, 64, 91, 65, 92, 66, 93, 94, 67, 95 → **15** | **17** |
| Sprint 4 (SD-69–SD-77) | SD-70, SD-75 → **2** | SD-69, SD-72, SD-76, SD-77 → **4** | SD-71, 73, 74 → **3** | **9** |
| Sprint 5 (SD-78–SD-90, SD-96–SD-97) | SD-85, SD-87 → **2** | SD-78, SD-83, SD-89, SD-90, SD-96 → **5** | SD-79, 80, 81, 82, 84, 86, 88, 97 → **8** | **15** |
| **Grand total** | **6** | **20** | **71** | **97** |

**Grand total check:** 26 + 30 + 17 + 9 + 15 = 97. Matches the PRD's stated sprint breakdown exactly. 6 + 20 + 71 = 97. Matches the total story count exactly.

**Stories with a "Needs from Paul" entry (still classified as Build new or Adapt — blocked is not a fourth decision bucket, per the user's correction):**

| Story | Decision | What's needed from Paul/the user |
|---|---|---|
| SD-09 | Build new | Real Google OAuth client ID/secret and consent-screen scopes |
| SD-16 | Build new | Which call recorder the first company actually uses (Zoom or Fireflies) |
| SD-30 | Build new | Confirmation of how "launch" is captured for the first company before a launch-date connector exists |
| SD-36 | Build new | The actual content of Paul's "four launch alert rules" — never specified anywhere in the source docs |
| SD-37 | Build new | Same rule-definitions blocker as SD-36 |
| SD-41 | Build new | Paul's actual Rulebook content, and confirmation it can be stored in ZeroDB (an open PRD question) |
| SD-43 | Build new | Same Rulebook-content blocker as SD-41 |
| SD-52 | Build new | A decision on which internal channel (Slack/email) receives help requests |
| SD-60 | Build new | A defined "mostly Noise" vote-ratio threshold |
| SD-61 | Build new | Same threshold-definition dependency as SD-60 |
| SD-68 | Adapt | Not from Paul — a live external blocker, core#7624 (Intuit app stuck on Development keys); tracked for visibility since it affects sprint-3 delivery regardless of source |
| SD-86 | Build new | Confirmation of whether a ZeroBooks backend/API exists anywhere, since none was found on this machine |
| SD-88 | Build new | A Google Cloud project, OAuth credentials, and a property-access-model decision |
| SD-89 | Adapt | Depends transitively on SD-41's Rulebook content for its coaching-domain half |
| SD-97 | Build new | A decision between AINative's own GTM MCP server (source not found, only a packaged tarball) and Google's own read-only Ads server |

**Biggest risks overall, in order:**
1. **Two foundational content gaps block real sprint-2 work regardless of code**: Paul's Rulebook (SD-41, and everything downstream: SD-43, SD-46, half of SD-89) and his "four launch rules" (SD-36, and downstream SD-37/60/61) don't exist as content anywhere — re-confirmed this pass with a broader search (playbook, coaching, call scoring, winning behaviors) and a direct check for Paul's demo repo, which also does not exist on this machine. This is the single biggest schedule risk in sprints 1–2, and it is a content/decision gap, not a code gap.
2. **QuickBooks (SD-68) is code-complete but externally blocked** by a live, already-filed issue (core#7624) — worth tracking separately so it doesn't silently block sprint 4's expense reporting.
3. **ZeroBooks (SD-86) may not exist as a backend at all** — this is the one story where "3 points" could be off by an order of magnitude if the API genuinely needs to be built from scratch elsewhere first.
4. **Cross-tenant RLS for investor access (SD-80, SD-82, SD-84)** inverts the company-isolation model the rest of the PRD is built around — this needs careful design review before Phase 2, not just "reuse SD-04's pattern," since investors reading across company boundaries by design is the opposite of what SD-04 tests for.
5. **The endpoints doc's claimed paths don't always match the live code** — one real mismatch found and documented in Endpoint corrections above (embeddings search). Every other claimed path, including the two previously flagged as unverified (GraphRAG/contradictions, Slack authorize/send), was re-checked this pass and confirmed accurate.
