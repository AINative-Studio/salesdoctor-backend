# Sales Doctor 3.0 Backlog

Dec 16, 2026 · @Someone

This backlog turns the [Sales Doctor 3.0 PRD](https://claude.ai/artifact/PdPnEJ3kmyLWkSsDpFeGL1) into user stories with acceptance criteria. Each sprint here matches the sprint plan in the PRD, and the PRD’s endpoint tab maps its endpoints to these story IDs. Paul’s needs for the first portfolio company fill sprints 1 and 2, and every story is sized 3 points or less.

## How to read this backlog

Each story follows one pattern: as a role, I want something, so that a result. Every story has acceptance criteria written as checks a tester can run, and every story is 3 points or less.

| Points | Meaning |
| --- | --- |
| 1 | A few hours: one endpoint, one screen part or one rule |
| 2 | About a day: one endpoint with tests, or a screen with its data |
| 3 | The largest allowed: a connector, a calculation set or a full flow. Anything bigger is split |

Stories are ordered by what Paul asked for in his brief. Sprints 1 and 2 hold his needs for the first portfolio company. Sprints 3 to 5 hold the rest of his list, then the investor report, AI tool access and AINative’s own products.

Every story also follows the PRD’s standing rules: code calculates every number, connectors are read-only, a missing source shows as missing and never as zero, and one company can never read another’s data. Each story starts with a failing test.

## Sprint 1: Data and dashboard

Goal: the first portfolio company signs in, connects its tools and sees its real scorecard. HubSpot is the one connector built fresh. Everything else adapts existing code.

| ID | Story | Acceptance criteria | Pts |
| --- | --- | --- | --- |
| SD-01 | As a developer, I want the Sales Doctor service running on staging with ZeroDB, so that every later story has a place to land | The service answers a health check on staging. It connects to a dedicated ZeroDB PostgreSQL database. The first sprint proves each platform service on staging before use | 2 |
| SD-02 | As Paul, I want to create a company, so that each portfolio company has its own space | A new company gets its own ID. Its name is saved. The creator becomes its owner | 1 |
| SD-03 | As a team member, I want to see only my own company, so that I never see another company’s data | A person lists only companies they belong to. A request for another company returns not found | 1 |
| SD-04 | As a developer, I want row-level security on every company table, so that separation holds in the database as well as the API | A test using company A’s identity reads zero rows of company B in every table. The test runs before any real data is connected | 3 |
| SD-05 | As an owner, I want to invite teammates by email and set their role, so that the CEO, Sales, Marketing, CS and Ops can all use it | Invites go out through the existing team invite service. A role can be changed later. Role choices are Executive, Sales, Marketing and Implementation and CS | 2 |
| SD-06 | As a team member, I want to sign in with my AINative account, so that I need no new password | Sign-in uses AI Kit Auth. A signed-out visit to any company page redirects to sign-in | 2 |
| SD-07 | As an owner, I want a Connections page in settings, so that I can connect each tool myself | The page lists every tool with a status of connected or not connected. A tool with no key shows as not connected, never as empty data | 2 |
| SD-08 | As an owner, I want to paste an API key or access token for a tool, so that Sales Doctor can read it | The key is saved through the credential vault, encrypted. The key is never logged and never shown again after saving. A key can be removed or replaced | 2 |
| SD-09 | As an owner, I want to sign in with OAuth for tools that use it, so that I don’t handle keys for Google tools | The OAuth sign-in completes and returns the owner to the Connections page. Only read access is requested. Disconnecting revokes the access | 3 |
| SD-10 | As an owner, I want to test a connection, so that I know a key works and is read-only | A test reports works, fails or has write access. A key with write access is flagged as a warning | 2 |
| SD-11 | As a developer, I want one shared connector contract, so that each new tool is a small job | A connector provides a test, a sync and a status. A sync records its start, end, rows read and any error. Adding a stub connector needs no change outside the connector’s own code | 3 |
| SD-12 | As an admin, I want a log of every sync run, so that I can see what ran and what failed | Each run shows time, tool, row counts and errors. A failed run does not erase the last good data | 2 |
| SD-13 | As a company, I want a HubSpot connector, so that leads, deals and meetings flow in | A sync reads leads, deals and meetings with read-only access. Deal stages are saved with their original IDs. A rerun does not create duplicates | 3 |
| SD-14 | As a company, I want HubSpot data cleaned by my rules, so that test and internal rows don’t skew the numbers | Test, sandbox and internal rows are stripped by rule. Non-standard stage IDs are normalized to a standard set. Each rule shows how many rows it removed | 3 |
| SD-15 | As a company, I want a Stripe connector, so that subscriptions, revenue and churn flow in | A sync reads subscriptions and revenue with a read-only key. It reuses the existing Stripe connection from the platform. A rerun does not create duplicates | 2 |
| SD-16 | As a company, I want my call recorder connected, so that calls are available for scoring | Zoom or Fireflies, whichever the company uses, returns call links and summaries. Full transcripts are not kept after scoring | 3 |
| SD-17 | As a CEO, I want to paste my weekly report during the switchover, so that numbers match what we use today | A pasted report is saved with its date. Its numbers show on the scorecard labeled as imported | 2 |
| SD-18 | As a developer, I want a scheduled daily sync for every connected tool, so that data stays fresh without anyone pasting it | Syncs run each day and finish before the team starts work. A tool that is not connected is skipped | 2 |
| SD-19 | As a CEO, I want a scorecard with six headline KPIs, so that I see how the company is doing | Each KPI shows its value, goal, change and status. A missing source shows as missing and not as zero | 3 |
| SD-20 | As a CEO, I want every number to show its source and when it was pulled, so that I can trust it | Each value shows a source, a pulled time and one label: verified, watch, corrected or missing | 2 |
| SD-21 | As a user, I want role views, so that I see what matters for my job | Four views work: Executive, Sales, Marketing and Implementation and CS. All four read the same data. Switching a view changes no number | 2 |
| SD-22 | As a user, I want to click a KPI and see its trend, so that I understand how it moved | A modal shows multi-week readings for that KPI. The chart uses the adapted smb-dash trend component | 2 |
| SD-23 | As a user, I want weekly changes on every KPI, so that I see what improved or slipped | Each KPI shows the change since last week. Up and down are marked. A first week shows no change and not zero | 2 |
| SD-24 | As a CEO, I want to set a goal on each KPI, so that status means something | A goal can be set and changed. Status is calculated in code from value and goal | 1 |
| SD-25 | As a user, I want to export the scorecard, so that I can share it | A CSV export and a PDF export download the current view with its labels | 2 |
| SD-26 | As a CEO, I want the scorecard to match our current numbers, so that I can switch over | Each KPI matches AINative Lab’s current number, or the difference has a written reason | 2 |

## Sprint 2: Actions and coach

Goal: every role gets clear moves for today, the coach scores calls against Paul’s Rulebook, and the first company can ask AINative for help. Everything Paul asked for in his brief for the first company is in sprints 1 and 2.

| ID | Story | Acceptance criteria | Pts |
| --- | --- | --- | --- |
| SD-27 | As a CEO, I want GRR, NRR and CAC on the scorecard, so that I see retention and acquisition cost | All three are calculated in code from synced data. Each shows source and label. A missing input shows as missing | 3 |
| SD-28 | As a sales leader, I want speed to lead against business-hours SLAs, so that untouched inbound leads stand out | The metric uses the company’s business hours. Each late lead is counted. No AI call does any arithmetic | 2 |
| SD-29 | As a sales leader, I want funnel conversion rates and dark deals, so that I see where deals stall | Conversion between stages is calculated in code. A dark deal is one with no activity past a set number of days. Parked and slipped deals are separated | 3 |
| SD-30 | As a CS leader, I want onboarding launch velocity, so that I see who is slow to launch | Days from sign-up to launch are calculated per account. Accounts past 60 and 90 days are counted | 2 |
| SD-31 | As a CS leader, I want a multi-signal churn risk, so that silent accounts show up early | Risk combines inactivity, support tickets and launch status. Each flagged account lists its reasons. Inactivity uses anonymized account-level scores only | 3 |
| SD-32 | As a CEO, I want to split out outlier enterprise deals, so that averages are honest | A rule moves deals above a set size into their own group. The group is shown beside the totals | 2 |
| SD-33 | As a user, I want Today’s Moves for my role, so that I know what to do now | Each role sees at most five moves, most urgent first. Each move links to the KPI behind it | 3 |
| SD-34 | As a user, I want to check off a move, so that the team knows it’s done | Checking a move updates it for the whole team. A person can add their own move | 2 |
| SD-35 | As a CS leader, I want an Account Health watch list, so that I prepare for calls | Each flagged account shows why it is at risk, key contacts, launch milestones and one next action. A flagged account always has a reason from real data | 3 |
| SD-36 | As a CEO, I want Paul’s four launch alert rules, so that leaks are caught on their own | The four rules run on schedule. Each has a cooldown. No duplicate alert opens while a rule is cooling down | 3 |
| SD-37 | As a user, I want alerts to resolve on their own, so that the list stays honest | An alert closes when its KPI returns to green. A person can also acknowledge or resolve it | 2 |
| SD-38 | As a user, I want to vote Useful or Noise on an alert, so that the rules improve | A vote saves in one click and can be changed. Votes are stored through the platform feedback service | 1 |
| SD-39 | As a user, I want new alerts pushed to my open page, so that I see them without refreshing | A new alert appears on an open page within a minute | 2 |
| SD-40 | As a team member, I want a morning email with my moves, so that I don’t open the dashboard to start | Each person gets their role’s moves by email through Resend. Nothing is sent to a person who turned it off | 2 |
| SD-41 | As Paul, I want the Rulebook loaded and searchable by meaning, so that advice follows his playbook | The Rulebook is stored in ZeroDB as a numbered version. A search for a situation returns the rules that fit, with their IDs | 3 |
| SD-42 | As a developer, I want call text cleaned before AI reads it, so that hidden instructions can’t steer the coach | Call text passes through the platform text cleaner first. Personal data is masked by AI Kit Safety before any AI call | 2 |
| SD-43 | As a sales leader, I want calls scored against the company’s five winning behaviors and the Rulebook, so that coaching is specific | Every score cites at least one Rulebook rule. A result with no rule is rejected. Transcripts are discarded after scoring | 3 |
| SD-44 | As a sales leader, I want calls shown at team level, so that nobody is ranked | Shared views show team scores only. No view ranks or names individual reps | 1 |
| SD-45 | As a sales leader, I want unmatched calls listed, so that I can fix them | Calls that match no deal appear in their own list with a reason | 1 |
| SD-46 | As a sales leader, I want buyer questions grouped in a Knowledge Gap Bank, so that I answer each once | Questions that mean the same thing are grouped by meaning search. Repeat counts show per group | 3 |
| SD-47 | As a leader, I want to answer a group once and share it, so that the team stops asking | One saved answer shows to the whole team under that group | 1 |
| SD-48 | As a salesperson, I want a draft follow-up after a call, so that I reply fast | A draft is written and shown for review. No code path can send it | 2 |
| SD-49 | As a founder, I want a First Read diagnostic once my tools connect, so that I see the biggest leaks right away | It runs after the first successful sync. It lists the largest findings, such as silent revenue and accounts needing cleanup, each with its numbers from code | 3 |
| SD-50 | As a founder, I want to lock three agreed changes with my coach, so that advice sticks between calls | Three changes can be saved with a name and date. They show on the dashboard and feed Today’s Moves | 3 |
| SD-51 | As a founder, I want to choose five or six headline KPIs, so that the scorecard shows what we track | Five or six KPIs can be picked from the available set. The scorecard shows the chosen ones with their goals | 2 |
| SD-52 | As a founder, I want to ask AINative for help with a gap, so that I can get a connector or agent built | A request form names the gap and the tool. The request arrives with the company, requester and gap. The founder sees that it was sent | 2 |
| SD-53 | As a founder, I want a help offer next to a real gap, so that I know where AINative can help | An offer appears beside a missing connector, a data gap or a coach finding. It names the specific gap and never shows when the gap is not real | 2 |
| SD-54 | As Paul, I want to see which companies asked for help, so that follow-up is warm | A list shows company, request and date. A company sees only its own requests | 2 |
| SD-55 | As a developer, I want the “Built on ZeroDB” feed, so that we can show which feature powers which screen | The feed lists each ZeroDB feature with the screen it powers | 1 |
| SD-56 | As a partner, I want a build log, so that dates, hours and results are on record from day one | Each milestone records start, finish, hours and what was built. Before and after times for the weekly report are recorded | 2 |

## Sprints 3 to 5: Delivery, report and AINative products

Sprint 3 finishes Paul’s list: Slack, nudges, tuning, self-serve setup and the other tools he named. Sprint 4 adds the investor report. Sprint 5 adds AI tool access, the portfolio view and AINative’s own products. Every connector is its own story, one tool per row, so the points stay honest. Stories SD-91 to SD-97 were split out of earlier bundled stories. The ones for tools Paul named sit beside their siblings, and AINative’s own products come last.

| ID | Sprint | Story | Acceptance criteria | Pts |
| --- | --- | --- | --- | --- |
| SD-57 | 3 | As an owner, I want to connect Slack, so that moves reach people there | Slack connects through the existing platform connection. It reads only approved private channels | 2 |
| SD-58 | 3 | As a user, I want my daily moves as a Slack direct message, so that I don’t open the dashboard | Each person gets their moves in Slack at the set time. A person can turn it off | 2 |
| SD-59 | 3 | As a salesperson, I want a nudge after a scored call, so that I act while it’s fresh | A nudge arrives after a call is scored. It names the rule that applies. It is a draft or a note and never a sent message | 2 |
| SD-60 | 3 | As a founder, I want rules that people keep marking Noise to fire less, so that alerts stay useful | A rule with mostly Noise votes fires less for that company. The change and its reason are visible | 3 |
| SD-61 | 3 | As Paul, I want to see why a rule was quieted, so that I trust the tuning | Each quieted rule shows its vote counts and the change made | 1 |
| SD-62 | 3 | As a new company, I want a guided setup, so that I’m live in 15 minutes | Setup walks through connect tools, First Read, three changes, KPIs and monitoring. A new company finishes with no custom code | 3 |
| SD-63 | 3 | As a new company, I want setup progress saved, so that I can stop and return | Leaving setup keeps every finished step | 1 |
| SD-64 | 3 | As a company, I want ClickUp connected, so that onboarding tasks and launch dates flow in | A sync reads tasks and launch dates, read-only | 3 |
| SD-91 | 3 | As a company, I want Linear connected, so that onboarding tasks and launch dates flow in | It reads tasks and launch dates through the shared connector contract, read-only | 2 |
| SD-65 | 3 | As a company, I want Zendesk connected, so that open tickets show per account | A sync reads tickets per account, read-only. No customer user details are stored | 3 |
| SD-92 | 3 | As a company, I want Intercom connected, so that open tickets show per account | It reads tickets per account, read-only. No customer user details are stored | 2 |
| SD-66 | 3 | As a company, I want Salesforce connected, so that companies on Salesforce are covered | It returns the same funnel data as HubSpot through the shared connector contract, read-only | 3 |
| SD-93 | 3 | As a company, I want Pipedrive connected, so that companies on Pipedrive are covered | It returns the same funnel data as HubSpot through the shared connector contract, read-only | 2 |
| SD-94 | 3 | As a company, I want Attio connected, so that companies on Attio are covered | It returns the same funnel data as HubSpot through the shared connector contract, read-only | 2 |
| SD-67 | 3 | As a company, I want Gong connected, so that call data works for Gong users | It returns call links and summaries through the shared connector contract, read-only | 3 |
| SD-95 | 3 | As a company, I want Fathom connected, so that call data works for Fathom users | It returns call links and summaries through the shared connector contract, read-only | 2 |
| SD-68 | 3 | As a company, I want a QuickBooks connector, so that expenses by category show | A sync reads expenses by category, read-only, using the platform Ledger connection | 2 |
| SD-69 | 4 | As a founder, I want a Mercury connector, so that cash and burn come from my bank | Cash, transactions and burn are read-only. Transfers between my own accounts never count as burn | 3 |
| SD-70 | 4 | As a founder, I want cash and runway figures, so that the report is complete | Cash, burn, runway and revenue growth come from the platform Ledger service | 2 |
| SD-71 | 4 | As a founder, I want a report template, so that every month has the same sections | The template holds the standard sections and can be changed. Section order can change | 2 |
| SD-72 | 4 | As a founder, I want to build a monthly report from live data, so that I don’t rebuild it by hand | The report fills from saved numbers. Every number shows source, pull time and label. A missing source shows as missing | 3 |
| SD-73 | 4 | As a founder, I want the AI to draft the commentary, so that I only review it | Commentary drafts from the saved numbers. A prompt can change wording, order and emphasis, never a number | 2 |
| SD-74 | 4 | As a founder, I want to edit the report by asking, so that changes are quick | Asking to compare with last month, add a new hire or shorten sales changes the wording and keeps every number | 3 |
| SD-75 | 4 | As a founder, I want to approve one version, so that nothing goes out unseen | Approval is recorded with the platform e-signature service, naming the version and time | 2 |
| SD-76 | 4 | As a founder, I want to send the approved report to my investor list, so that updates go out on time | Only the approved version sends, through Resend, to the saved list. The recipient list can be changed | 2 |
| SD-77 | 4 | As a founder, I want approved reports kept, so that I can find them later | Each approved report and its figures are stored and downloadable as a spreadsheet | 1 |
| SD-78 | 5 | As a founder, I want an MCP server, so that Claude, Cody, Codex or Cursor can read my numbers | The server gives read-only access to one company’s saved numbers. It cannot change anything | 3 |
| SD-79 | 5 | As a founder, I want an investor update skill, so that I can ask for the update in plain words | Asking for a monthly update checks that every source is fresh, lists gaps, then drafts the report | 2 |
| SD-80 | 5 | As an owner, I want to invite my investor and choose what they see, so that sharing is mine to control | An invited investor sees only the chosen parts. Access can be removed at any time | 3 |
| SD-81 | 5 | As Paul, I want read-only access to AINative Lab, so that I can see how investor sharing works | Paul signs in and sees the company’s numbers, and can change nothing | 2 |
| SD-82 | 5 | As an investor, I want a portfolio view of the companies that invited me, so that I see them together | The view lists only companies that invited me, with their status | 3 |
| SD-83 | 5 | As an investor, I want anonymous trends across companies, so that I see patterns without names | Trends show no company names. They use the platform lakehouse service | 3 |
| SD-84 | 5 | As Paul, I want private coach notes per company, so that my advice stays mine | A note is visible only to Right Side Capital. A company cannot read it | 2 |
| SD-85 | 5 | As a company, I want a ZeroPipeline connector, so that companies on AINative’s CRM are covered | Deals and pipeline data come through its own API, read-only | 3 |
| SD-86 | 5 | As a company, I want a ZeroBooks connector, so that expenses by category flow in | Expenses by category are read through its own API, read-only | 3 |
| SD-87 | 5 | As a company, I want a ServiceOS connector, so that open tickets show per account | A sync reads open tickets per account, read-only | 3 |
| SD-88 | 5 | As a company, I want Google Analytics connected, so that visits and signups by source show | It uses Google’s own read-only MCP server and shows visits and signups by source | 3 |
| SD-89 | 5 | As a coach, I want an ask-the-coach chat, so that I can ask why a number moved | Answers cite their sources and use the knowledge graph. Nothing is invented | 3 |
| SD-90 | 5 | As a company, I want the coach to remember what we agreed, so that follow-through is tracked | Commitments are saved and listed. They can be recalled by date | 3 |
| SD-96 | 5 | As a company, I want a ZeroInvoice connector, so that invoices sent, paid and overdue flow in | Invoices sent, paid and overdue are read through its own API, read-only | 2 |
| SD-97 | 5 | As a company, I want Google Ads connected, so that spend, clicks and cost per lead show | It uses AINative’s GTM MCP server with only its reading tools switched on, or Google’s read-only Ads server | 3 |
