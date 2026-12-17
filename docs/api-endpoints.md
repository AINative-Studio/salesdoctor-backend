# Sales Doctor API endpoints

Sales Doctor needs 84 new endpoints: 52 in release 1 and 32 in release 2. Each one maps to a story in the [backlog](https://claude.ai/artifact/BGQxSm3xQSXrnrUUnXqvWW). It calls existing AINative endpoints for everything in the first table.

New paths sit under `/api/v1` in the Sales Doctor service. They are the proposed names, and the team can adjust them when each issue starts. Existing paths were read from the AINative core code on December 15, 2026.

## Already in AINative core

| Job in Sales Doctor | Existing endpoint |
| --- | --- |
| Check a user's AINative sign-in | `POST /api/v1/public/api-keys/verify` |
| Invite and manage team members | `POST /api/v1/enterprise/members/invite`, `GET /api/v1/enterprise/members`, `PUT /api/v1/enterprise/members/{member_id}/role` |
| Store each company's keys | `POST /api/v1/cloud/credentials`, `POST /api/v1/cloud/credentials/{credential_id}/rotate` |
| Call outside tools and log each call | `POST /api/v1/cloud/egress/request`, `GET /api/v1/cloud/egress/logs` |
| Connect Stripe and Mercury | `POST /api/v1/ledger/stripe-revenue/connect`, `POST /api/v1/ledger/mercury/connect` |
| Cash, burn, runway and revenue | `GET /api/v1/ledger/kpis/summary`, `GET /api/v1/ledger/kpis/trends` |
| Investor update figures | `POST /api/v1/ledger/reporting`, `GET /api/v1/ledger/reporting/{report_id}` |
| Record the founder's approval | `POST /api/v1/signatures`, `POST /api/v1/signatures/{signing_reference}/sign` |
| Send email through Resend | `POST /api/v1/public/v1/emails/send` |
| Connect Slack and send messages | `GET /api/v1/public/memory/v2/connections/authorize`, `POST /api/v1/public/memory/v2/actions/slack/send` |
| Store company data | `POST /api/v1/public/projects/{project_id}/database/postgres/query` |
| Publish events | `POST /api/v1/projects/{project_id}/database/events` |
| Store reports and exports | `POST /api/v1/projects/{project_id}/files/upload` |
| Search the Rulebook by meaning | `POST /api/v1/projects/{project_id}/embeddings/embed-and-store`, `POST /api/v1/projects/{project_id}/embeddings/search` |
| Clean call text | `POST /api/v1/public/security/quarantine` |
| Run AI scoring and drafting | `POST /api/v1/chat/completions` |
| Save Useful and Noise votes | `POST /api/v1/projects/{project_id}/rlhf/feedback` |
| Remember commitments, look back in time | `POST /api/v1/public/memory/v2/remember`, `POST /api/v1/public/memory/v2/recall` |
| Explain why a number moved | `POST /api/v1/public/memory/v2/graph/graphrag` |
| Show and settle conflicting rules | `GET /api/v1/public/memory/v2/graph/contradictions`, `POST /api/v1/public/memory/v2/graph/contradictions/{edge_id}/resolve` |
| Index and link notes automatically | `POST /api/v1/hooks` |

## To build for release 1

### Companies and access

| Endpoint | What it does | Issue |
| --- | --- | --- |
| `POST /companies` | Create a company | SD-02 |
| `GET /companies` | List the companies this person can see | SD-03 |
| `GET /companies/{id}` | Get one company | SD-03 |
| `GET /companies/{id}/members` | List members and roles | SD-05 |
| `PATCH /companies/{id}/members/{member_id}` | Change a member's role | SD-05 |

### Connections and syncs

`{tool}` is hubspot, stripe, mercury or the call recorder. Release 2 tools use the same endpoints.

| Endpoint | What it does | Issue |
| --- | --- | --- |
| `GET /companies/{id}/connections` | Show each tool's status and last good sync | SD-07 |
| `PUT /companies/{id}/connections/{tool}` | Save the company's own key | SD-08, SD-09 |
| `DELETE /companies/{id}/connections/{tool}` | Remove a key | SD-08 |
| `POST /companies/{id}/connections/{tool}/test` | Check that a key works and is read-only | SD-10 |
| `POST /companies/{id}/connections/{tool}/sync` | Sync a tool now | SD-11, SD-13, SD-15, SD-16, SD-18 |
| `GET /companies/{id}/sync-runs` | List past syncs with row counts and errors | SD-12 |
| `POST /companies/{id}/imports/weekly-report` | Accept a pasted weekly report | SD-17 |

### KPIs and goals

| Endpoint | What it does | Issue |
| --- | --- | --- |
| `GET /companies/{id}/kpis` | Scorecard, filtered by role view | SD-19, SD-20, SD-21 |
| `GET /companies/{id}/kpis/{kpi}/trend` | Past readings for one KPI | SD-22 |
| `GET /companies/{id}/kpis/changes` | What improved or slipped since last week | SD-23 |
| `PUT /companies/{id}/kpis/{kpi}/goal` | Set a goal | SD-24 |
| `GET /companies/{id}/cleaning-rules` | List the company's data rules | SD-14 |
| `PUT /companies/{id}/cleaning-rules` | Change the company's data rules | SD-14 |

### Accounts, moves and alerts

| Endpoint | What it does | Issue |
| --- | --- | --- |
| `GET /companies/{id}/accounts` | Account health list | SD-35 |
| `GET /companies/{id}/accounts/{account_id}` | One account, its risk reasons and next action | SD-35 |
| `GET /companies/{id}/moves` | Today's Moves for a role | SD-33 |
| `PATCH /companies/{id}/moves/{move_id}` | Check off a move | SD-34 |
| `GET /companies/{id}/alerts` | List alerts | SD-36 |
| `PATCH /companies/{id}/alerts/{alert_id}` | Acknowledge or resolve an alert | SD-37 |
| `PUT /companies/{id}/alerts/{alert_id}/vote` | Vote Useful or Noise | SD-38 |
| `GET /companies/{id}/alerts/stream` | Push new alerts to an open page | SD-39 |

### Coach

| Endpoint | What it does | Issue |
| --- | --- | --- |
| `POST /rulebook/versions` | Load a new Rulebook version | SD-41 |
| `GET /rulebook/search` | Find rules that fit a situation | SD-41 |
| `GET /companies/{id}/calls` | List calls, scores and unmatched calls | SD-43, SD-45 |
| `GET /companies/{id}/calls/{call_id}` | One call's score, with the rules it cites | SD-43 |
| `GET /companies/{id}/knowledge-gaps` | List grouped buyer questions | SD-46 |
| `PUT /companies/{id}/knowledge-gaps/{gap_id}/answer` | Save the team's answer | SD-47 |
| `POST /companies/{id}/alerts/{alert_id}/draft` | Write a follow-up draft | SD-48 |

Scheduled syncs, alert rules, the morning email and the monthly draft run as background jobs, so they need no endpoint.

### Lead engine and setup

These serve Paul’s second goal and his self-serve onboarding. Help requests and engagement tracking are release 1. The First Read and three agreed changes are release 1. The full guided setup is release 2.

| Endpoint | What it does | Issue |
| --- | --- | --- |
| `POST /companies/{id}/help-requests` | Ask AINative for help with a gap, naming the gap and the tool | SD-52 |
| `GET /companies/{id}/help-requests` | List this company’s own requests | SD-52 |
| `GET /companies/{id}/help-offers` | Offers tied to real gaps, such as a missing connector or a data gap | SD-53 |
| `GET /engagement/help-requests` | AINative and Paul see which companies asked for help | SD-54 |
| `POST /companies/{id}/first-read` | Run the First Read diagnostic after the first sync | SD-49 |
| `GET /companies/{id}/first-read` | Show the latest First Read findings with their numbers | SD-49 |
| `PUT /companies/{id}/agreed-changes` | Lock three agreed changes with a name and date | SD-50 |
| `GET /companies/{id}/agreed-changes` | Show the three changes that feed Today’s Moves | SD-50 |
| `PUT /companies/{id}/headline-kpis` | Choose the five or six headline KPIs | SD-51 |

### Data hygiene and metrics

Code calculates every number here. No AI call does any arithmetic.

| Endpoint | What it does | Issue |
| --- | --- | --- |
| `GET /companies/{id}/cleaning-rules/preview` | Show how many rows each rule would remove before it is saved | SD-14 |
| `GET /companies/{id}/cleaning-rules/results` | Show how many rows each rule removed in the last sync | SD-14 |
| `GET /companies/{id}/metrics/retention` | GRR and NRR | SD-27 |
| `GET /companies/{id}/metrics/cac` | Customer acquisition cost | SD-27 |
| `GET /companies/{id}/metrics/speed-to-lead` | Response time against business-hours SLAs | SD-28 |
| `GET /companies/{id}/metrics/funnel` | Stage conversion rates, dark deals, parked and slipped deals | SD-29 |
| `GET /companies/{id}/metrics/launch-velocity` | Days from sign-up to launch, with 60 and 90 day counts | SD-30 |
| `GET /companies/{id}/metrics/churn-risk` | Multi-signal churn risk with reasons | SD-31 |
| `GET /companies/{id}/metrics/enterprise-outliers` | Large deals split from the averages | SD-32 |

## To build for release 2

### Investor report

| Endpoint | What it does | Issue |
| --- | --- | --- |
| `GET /companies/{id}/report-template` | Get the report layout | SD-71 |
| `PUT /companies/{id}/report-template` | Change sections and order | SD-71 |
| `POST /companies/{id}/reports` | Build a month's report from live data | SD-72 |
| `GET /companies/{id}/reports` | List reports | SD-72 |
| `GET /companies/{id}/reports/{report_id}` | One report, with each number's source and label | SD-72 |
| `POST /companies/{id}/reports/{report_id}/edits` | Edit the wording by asking | SD-73, SD-74 |
| `POST /companies/{id}/reports/{report_id}/approve` | Record the founder's approval | SD-75 |
| `POST /companies/{id}/reports/{report_id}/send` | Send the approved version | SD-76 |
| `GET /companies/{id}/report-recipients` | List who gets the report | SD-76 |
| `PUT /companies/{id}/report-recipients` | Change who gets the report | SD-76 |

### MCP server and showcase

| Endpoint | What it does | Issue |
| --- | --- | --- |
| `POST /mcp` | MCP server for Claude, Cody, Codex and Cursor | SD-78 |
| `GET /showcase/features` | Feeds the Built on ZeroDB page | SD-55 |
| `GET /build-log` | Feeds the build log | SD-56 |

### Investor access

A company invites its investor and chooses what they see. These serve the Paul access story in sprint 5.

| Endpoint | What it does | Issue |
| --- | --- | --- |
| `POST /companies/{id}/investors` | Invite an investor and choose what they see | SD-80 |
| `GET /companies/{id}/investors` | List investors and what each can see | SD-80 |
| `PATCH /companies/{id}/investors/{investor_id}` | Change what an investor can see | SD-80 |
| `DELETE /companies/{id}/investors/{investor_id}` | Remove an investor’s access | SD-80 |

### Delivery and tuning

These are release 2.

| Endpoint | What it does | Issue |
| --- | --- | --- |
| `GET /companies/{id}/alert-rules` | Show each rule with its vote counts and whether it was quieted | SD-60, SD-61 |
| `PUT /companies/{id}/members/{member_id}/delivery` | Choose email, Slack or both for daily moves | SD-40, SD-58 |
| `POST /companies/{id}/calls/{call_id}/nudge` | Send a nudge after a scored call, as a note or draft only | SD-59 |
| `GET /companies/{id}/setup` | Show guided setup progress | SD-62, SD-63 |
| `PATCH /companies/{id}/setup` | Save a finished setup step | SD-63 |

| Endpoint | What it does | Issue |
| --- | --- | --- |
| `GET /companies/{id}/kpis/export` | Download the scorecard as CSV or PDF | SD-25 |
| `POST /companies/{id}/coach/messages` | Ask the coach a question | SD-89 |
| `GET /companies/{id}/commitments` | List what the company agreed to do | SD-90 |
| `POST /companies/{id}/commitments` | Save a commitment | SD-90 |
| `GET /portfolio` | Every company an investor was invited to | SD-82 |
| `GET /portfolio/trends` | Anonymous trends across companies | SD-83 |
| `GET /portfolio/reports` | Sent investor reports | SD-82 |
| `GET /portfolio/companies/{id}/notes` | Read private coach notes | SD-84 |
| `POST /portfolio/companies/{id}/notes` | Add a private coach note | SD-84 |
| `POST /companies/{id}/setup` | Start guided setup | SD-62 |
