# Sales Doctor 3.0 PRD

Dec 15, 2026 · @Someone

**Backlog:** [Sales Doctor 3.0 Backlog](https://claude.ai/artifact/BGQxSm3xQSXrnrUUnXqvWW) has all 97 user stories, sized and grouped into five sprints, with acceptance criteria.

## Summary and goals

Sales Doctor 3.0 tells each person at a startup what to do today, then writes the founder's monthly investor report from the same live data. AINative and Right Side Capital are building it together. Paul’s goal is to roll it out across Right Side Capital's portfolio, starting with the active coaching cohort of 10 to 25 companies, and to give AINative a warm path to those companies when they want deeper connectors, custom agents or compliance-ready AI infrastructure.

It keeps the interface and experience of [Paul's demo](https://salesdoctor-3-web.vercel.app/demo). Underneath, it runs on ZeroDB, with AI Kit for the AI parts of the front end.

**Goals**

- Replace the pasted weekly report with automatic, read-only connections.
- Match AINative Lab's current numbers before switching over.
- Let a founder ask Claude, Cody, Codex or Cursor for the monthly investor update, review it and approve it.
- Put as many ZeroDB features to real use as the product needs, and show which feature powers which screen.
- Let a new portfolio company set itself up in 15 minutes: connect tools, run a First Read diagnostic, lock three agreed changes and five or six headline KPIs, then turn on monitoring.
- Record dates, hours and results from day one, so Paul and the other partners can say how it was built and how fast.

## Users and the problem

Startup data sits in many tools, so teams don't know what to do today, and founders find broken sales or silent churn months after the revenue is gone. Coaching advice also fades between calls: a founder agrees on three fixes in a 45-minute call and old habits return within two weeks, while generic AI gives polite validation instead of holding the team to hard standards. Founders also rebuild the same investor report by hand every month.

| User | What they need |
| --- | --- |
| Founder or CEO | One view of sales, customers and cash, plus an investor update they can ask for, check and send |
| Sales, Marketing, Customer Success, Ops | Three to five clear moves a day for their role |
| Paul, as coach | Every company's status in one place, and advice that follows his Rulebook |
| Right Side Capital partners | Consistent monthly reports, portfolio trends and a build story to share with founders |

Paul's [build brief](https://docs.google.com/document/d/1TWr1rQNwybRKdrmvOUeuJ_yHSjWqQAyFVOIz01BFU5A/edit) says one pilot company has seven people on the dashboard and a 52-metric baseline. It names semi-manual data pulls as the biggest thing holding the product back.

## Scope and connectors

AINative Lab, Inc. is the first company, so Paul can see the product working on real data. No other portfolio company can see AINative Lab's data. Release 1 runs on our own tools and sends our first investor update from live data. Release 2 adds more tools, deeper coaching and more companies.

**Investor access:** a company invites its investor, chooses what they can see, and can remove them at any time. AINative Lab tests this first by giving Paul read-only access to our account, which shows how other companies will share with their own investors.

| Area | Release 1: AINative Lab | Release 2: more companies |
| --- | --- | --- |
| Dashboard | Scorecard, role views, Today's Moves, Account Health, alerts | CSV and PDF export |
| Coach | Rulebook search, call scoring, Knowledge Gap Bank, draft follow-ups | Ask-the-coach chat, memory of commitments, rule graph |
| Investor report | Built from live data, edited by asking, approved by the founder | Last month's commitments, shared view for Right Side Capital |
| AI tool access | MCP server and investor update skill for Claude, Cody, Codex and Cursor | New tools as connectors are added |
| Portfolio | AINative Lab, with a Connections page for its own keys and investor access for Paul | Cockpit, private coach notes, 15-minute setup, second company |

### Connectors

Every connector is read-only and follows one shared contract, so each new tool is a small, repeatable job.

Each company connects its own tools on a Connections page in settings, starting with its own Mercury, HubSpot and Stripe keys. Keys are encrypted and never shared between companies. A company with no key for a tool sees it as not connected.

| Tool | What it brings | Release |
| --- | --- | --- |
| HubSpot | Leads, deals, meetings | 1 |
| Stripe | Subscriptions, revenue, churn | 1 |
| Mercury | Cash, transactions, burn | 2 |
| The company's call recorder (Zoom or Fireflies) | Call links, scores, buyer questions | 1 |
| ClickUp or Linear | Onboarding tasks and launch dates | 2 |
| QuickBooks or ZeroBooks | Expenses by category | 2 |
| ZeroPipeline, Salesforce, Pipedrive or Attio | The same funnel data for companies not on HubSpot | 2 |
| Zendesk, Intercom or ServiceOS | Open tickets per account | 2 |
| ZeroInvoice | Invoices sent, paid and overdue | 2 |
| Google Analytics | Visits and signups by source | 2 |
| Google Ads | Spend, clicks and cost per lead | 2 |

Slack delivers moves in release 2. Gong and Fathom are in Paul's brief as call recorders alongside Zoom and Fireflies. Release 1 starts with Zoom or Fireflies, whichever the first company uses, and adds Gong and Fathom when a company needs them. Mercury isn't in his brief; it's here because the investor report needs cash and runway.

ZeroPipeline, ZeroBooks, ZeroInvoice and ServiceOS are AINative products. Each is an option beside the outside tools, never a requirement.

Google Analytics data comes through Google's own read-only MCP server. Google Ads uses AINative's GTM MCP server with only its reading tools switched on, or Google's read-only Ads server.

**Out of scope:** sending sales messages automatically, ranking individual reps, storing call transcripts, and making any change in a connected tool.

## Lead engine and self-serve onboarding

Paul’s second goal is for Sales Doctor to put AINative in front of warm, high-intent founders at the moment they want to automate their stack. The product does this inside the workflow, never as a pop-up ad.

| Feature | It must | Done when |
| --- | --- | --- |
| Help requests | Let a founder or team member ask AINative for help with a gap, such as a connector that doesn’t exist or a custom agent | The request arrives with the company, the gap and the tool involved, and the founder sees it was sent |
| Handoff from gaps | Offer help next to a missing connector, a data gap in the report or a coach finding that needs automation | Each offer names the specific gap and only shows when that gap is real |
| Engagement tracking | Record which companies asked for help and what they asked for | Paul and AINative can see the list, and each company sees only its own requests |
| First Read diagnostic | Run once connections are live and show the biggest leaks found in the data | A new company sees its first findings before setup ends |
| Three agreed changes | Let the coach and founder lock three changes to track | The three changes show on the dashboard and feed Today’s Moves |
| Headline KPIs | Let the company pick five or six headline KPIs from the available set | The scorecard shows the chosen KPIs and their goals |
| 15-minute setup | Connect tools, run the First Read, lock changes and KPIs, then switch on monitoring | A new company finishes in 15 minutes without custom code |

Help requests and engagement tracking are release 1, so the lead path works from the first company. The First Read and three agreed changes are release 1, so the first company gets them from the start. The full 15-minute self-serve setup is release 2, after the first company proves the flow. Who sees the engagement list, and how AINative follows up, is a question for the call with Paul.

## Dashboard and coach requirements

Code calculates every number, and AI only explains, scores and drafts. The [backlog](https://claude.ai/artifact/BGQxSm3xQSXrnrUUnXqvWW) holds the user stories and full acceptance criteria.

| Feature | It must | Done when |
| --- | --- | --- |
| Scorecard | Show the six headline KPIs with goal, change and status | Values match AINative Lab's current numbers, or each difference has a written reason |
| Today's Moves | Give each role at most five moves, most urgent first | Checking one off updates it for the whole team |
| Account Health | Show why an account is at risk and one next action | Every flagged account shows a reason from real data |
| Alerts | Run Paul's four launch rules, with cooldowns and auto-resolve | No duplicate opens while a rule is cooling down |
| Call scoring | Cite a Rulebook rule for every result | A result with no rule is rejected |
| Knowledge Gap Bank | Group questions that mean the same thing | One answer is shared with the whole team |
| Follow-ups | Write drafts only | No code path can send one |

### Data hygiene, metrics and delivery

These requirements come from pillars 1 to 3 of Paul’s brief. They are what turns semi-manual data pulls into a lights-out product.

| Area | It must | Done when |
| --- | --- | --- |
| Data hygiene | Strip test, sandbox and internal rows, normalize non-standard CRM stage IDs, and split out outlier enterprise deals, with rules each company can change | Each rule shows how many rows it removed, and a company’s numbers match its own cleaned data |
| Business metrics | Calculate GRR, NRR and CAC in code, because the pilot CEO asked for them | All three appear on the scorecard with a source and a label |
| Sales metrics | Calculate funnel conversion rates, speed-to-lead against business-hours SLAs, dark deals, onboarding launch velocity and multi-signal churn risk in code | No AI call does any arithmetic |
| Slack and email delivery | Send each person’s daily moves by email and Slack direct message, plus a nudge after a scored call | Nobody has to open the dashboard to see their moves, and Slack reads only approved private channels |
| Self-tuning alerts | Use Useful and Noise votes to quiet rules that people keep marking Noise | A rule with mostly Noise votes fires less for that company, and Paul can see why |
| Account activity | Use anonymized account-level product activity scores, never user details | No customer user personal data is stored |

The morning email and the votes are release 1. Slack delivery, post-call nudges and the tuning loop are release 2.

## Investor report, MCP server and skill

A founder can ask Claude, Cody, Codex or Cursor, "Draft my November investor update," and get a report built from live data. It follows the pattern of AINative's own monthly update, which pulls from Stripe, Mercury and production data.

1. The skill checks that every source is fresh and lists any gaps.
2. The MCP server gives the AI tool that company's saved numbers, read-only.
3. Sales Doctor fills in the template, and the AI tool drafts the commentary.
4. The founder edits by asking: "compare with last month", "add our new hire", "shorten the sales part".
5. The founder approves, and the report goes to the saved investor list.

**Standard sections:** headline results, revenue and customers, cash and runway, sales pipeline, retention and account health, product and team news, what's not working and the plan for it, and asks for investors.

**Rules that can't be bent**

- A prompt can change wording, order and emphasis, never a number from a source.
- A missing source shows as missing, never as zero.
- Every number shows its source, when it was pulled, and a label: verified, watch, corrected or missing.
- Transfers between a company's own accounts don't count as burn.
- Nothing goes to an investor until the founder approves that version.

## Architecture on ZeroDB and AI Kit

The backend is Python FastAPI, the front end is React using Paul's demo design, and ZeroDB replaces Supabase as the data layer. Resend stays as the email sender, as in Paul's prototype, for morning moves, founder reminders and approved investor reports.

*Diagram: ZeroDB sits at the center of every screen, alert and report (architecture · tools to screens, through ZeroDB)*

### What each ZeroDB feature does here

Each feature has a job in the product. A "Built on ZeroDB" page in the sample-data demo will link every one to the screen it powers.

| ZeroDB feature | Job in Sales Doctor | Release |
| --- | --- | --- |
| Dedicated PostgreSQL | Companies, KPIs, accounts, moves, alerts, report figures | 1 |
| Row-level security in PostgreSQL | Keeps each company's rows separate | 1 |
| NoSQL tables | Cleaning rules, report templates, build log | 1 |
| Events | Syncs, live alerts, approvals, reminders | 1 |
| File storage | Approved reports, exports, cleaned sync snapshots | 1 |
| Embeddings and vectors | Paul's Rulebook, buyer questions | 1 |
| Semantic search | Finds the right rule, groups similar questions | 1 |
| RLHF feedback | Useful and Noise votes on alerts | 1 |
| MCP server | Lets Claude, Cody, Codex and Cursor read a company's numbers and draft its report | 2 |
| Knowledge graph and ontology | Links rules to company stage, KPIs and fixes | 2 |
| Contradiction checks | Flags rules that conflict, so Paul decides | 2 |
| GraphRAG | Answers "why did this number move?" with sources | 2 |
| Agent memory | Remembers what each company agreed to do | 2 |
| Lakehouse | Anonymous trends across the portfolio | 2 |

### Platform services already built

Ten more services exist in the AINative platform, so Sales Doctor connects to them instead of building its own. The first sprint proves each one on staging (SD-01).

| Service | Job in Sales Doctor | Release |
| --- | --- | --- |
| Ledger finance numbers | Cash, burn, runway, revenue growth and margins for each company | 1 |
| Ledger investor update report | Holds each month's figures, with a spreadsheet download and a share link | 1 |
| E-signature records | Proves who approved which version of a report, and when | 1 |
| Credential vault | Keeps each company's tool keys encrypted and logs every outside call | 1 |
| Text cleaner | Strips hidden instructions from call transcripts before AI reads them | 1 |
| Automatic memory hooks | Index and link coach notes as they are saved | 2 |
| Past-date recall | Shows what was true about a company on an earlier date | 2 |
| Team invites | Invite people by email and manage members | 1 |
| Email sending | Sends moves, reminders and reports through Resend | 1 |
| Slack connection and sending | Sends each person's moves in Slack | 2 |

### APIs still to build

These don't exist in the platform yet. They are the new FastAPI work for Sales Doctor, and each one maps to issues in the backlog.

Not all of this starts from scratch. The scorecard, KPI trend and weekly changes (SD-19, SD-22, SD-23) adapt working code from smb-dash, AINative’s open-source KPI and operations dashboard for SMBs, built as an example of using ZeroDB and similar to what Paul envisioned. Ledger and ZeroPipeline code also covers parts of the connector rows. The endpoints are still new to Sales Doctor, but the team adapts existing code instead of writing it first. The “Code we can reuse” table below lists each repository and its issues.

| API | What it does | Backlog issues | Release |
| --- | --- | --- | --- |
| Companies and teams | Companies, members, roles and invited investors, with what each person can see | SD-02 to SD-06, SD-80 | 1 |
| Connections | Saves, tests and removes each company's own keys, using the credential vault | SD-07 to SD-10 | 1 |
| Connector syncs | Pulls HubSpot, Stripe subscriptions and call recorder data on a schedule, with a log of every run | SD-11 to SD-18 | 1 |
| KPIs and goals | Calculates sales, launch and churn KPIs, goals and weekly changes | SD-19 to SD-32, SD-49 to SD-51 | 1 |
| Accounts, moves and alerts | Account health, Today's Moves, alert rules, votes and the morning email | SD-33 to SD-40 | 1 |
| Coach | Finds rules, scores calls, groups buyer questions and drafts follow-ups | SD-41 to SD-48 | 1 |
| Investor report | Builds, edits, approves and sends the monthly report | SD-71 to SD-77 | 2 |
| Sales Doctor MCP server | Gives AI tools read-only access to a company's numbers and report | SD-78, SD-79 | 2 |
| More connectors | ClickUp, Linear, QuickBooks, ZeroBooks, ZeroInvoice, more CRMs, support tools, Google Analytics and Google Ads | SD-64 to SD-68, SD-85 to SD-88, SD-91 to SD-97 | 2 |
| Coach chat and memory | Answers questions and remembers each company's commitments | SD-89, SD-90 | 2 |
| Cockpit and setup | Portfolio view, private coach notes and new company setup | SD-62, SD-63, SD-82 to SD-84 | 2 |
| Slack messages | Decides who gets which move, then uses the existing Slack connection to send it | SD-57, SD-58 | 2 |

Every endpoint, existing and new, is listed in Sales Doctor API endpoints.

### Code we can reuse

These AINative repositories already hold working parts, so the team adapts them instead of starting from zero. Screens keep Paul's design: the code supplies logic and parts, not the look.

| Repository | What it gives Sales Doctor | Backlog issues |
| --- | --- | --- |
| smb-dash (open source) | KPI cards, trend chart, period comparison and number formatting, from an SMB dashboard built as an example of using ZeroDB | SD-19, SD-22, SD-23 |
| Ledger | Mercury, Stripe and QuickBooks connections, and saved connections for ZeroPipeline, ZeroBooks and ZeroInvoice | SD-15, SD-68, SD-69, SD-70, SD-86, SD-96 |
| ZeroPipeline | Deals and pipeline data through its own API | SD-85 |

### What AI Kit does here

| Package | Job |
| --- | --- |
| AI Kit (React) | Streams coach answers, drafts and report edits |
| AI Kit Safety | Masks personal data and blocks prompt injection before any AI call |
| AI Kit Auth | Signs people in with AINative Auth |
| AI Kit A2UI (alpha) | Lets the coach open a live checklist or form in release 2 |

AI Kit covers the AI parts of the interface. The scorecard, tables and charts stay as Paul designed them. The A2UI renderer is an alpha release and targets React 18, so the first sprint tests it against the demo's React version.

## Privacy and security rules

These carry over the trust rules in Paul's brief and add rules for financial data.

- **Separate companies:** one company can never read another's data. Tests prove this in the database as well as the API, before any real data is connected.
- **Read-only:** connectors ask only for read access. Mercury and Stripe connections can't move money.
- **No transcripts kept:** calls are scored, then the transcript is discarded.
- **No individual rankings:** shared views stay at team level.
- **No patient data:** Paul’s seeded healthcare pilot runs under a strict zero patient personal data rule. No patient data is ever pulled, stored or shown, and its connectors are limited to non-patient sources until the rules are agreed in writing.
- **Encrypted credentials:** tokens are encrypted and never logged.
- **Founder approval:** a person approves every investor report and sends every sales message.

AINative's SOC 2 work is in progress, not complete. Product pages and pitches must say so.

## Release plan and success measures

Everything Paul asked for in his brief for the first company fits in sprints 1 and 2, at 122 points across 56 stories. The whole [backlog](https://claude.ai/artifact/BGQxSm3xQSXrnrUUnXqvWW) is 97 stories and 221 points, and no story is larger than 3.

| Sprint | Stories | Points | Ships when |
| --- | --- | --- | --- |
| 1: Data and dashboard | 26 | 56 | The first company signs in, connects HubSpot, Stripe and its call recorder, and sees its real scorecard |
| 2: Actions and coach | 30 | 66 | Every role gets daily moves, calls are scored against Paul’s Rulebook, and the company can ask AINative for help |
| 3: Delivery and onboarding | 17 | 38 | Moves arrive in Slack, alerts tune themselves, a new company sets itself up in 15 minutes, and Paul’s other named tools are connected |
| 4: Investor report | 9 | 20 | The founder approves and sends one investor update built from live data |
| 5: AI tools and AINative products | 15 | 41 | AI tools read a company’s numbers, investors see their portfolio, and AINative’s own products connect |

### Sprint plan

The team ships in one-day sprints, starting with sprint 1 today and sprint 2 tomorrow. The scope below is a draft until the call with Paul. The [Sales Doctor 3.0 Backlog](https://claude.ai/artifact/BGQxSm3xQSXrnrUUnXqvWW) holds the user stories for every sprint, each sized 3 points or less.

| Sprint | Goal | What ships |
| --- | --- | --- |
| 1 | Data and dashboard | Companies and access, ZeroDB tables with row-level security, HubSpot, Stripe and call recorder connectors with sync log, Connections page in settings where each company pastes its own API key or access token, or signs in with OAuth (Google tools use OAuth), weekly report import, KPI scorecard with role views, goals and weekly changes |
| 2 | Actions and coach | Today’s Moves, Account Health, Paul’s four alert rules with Useful and Noise votes, morning email, Rulebook search, call scoring, Knowledge Gap Bank, draft follow-ups, GRR, NRR and CAC, data hygiene rules, help requests to AINative, First Read diagnostic and three agreed changes |
| 3 | Delivery and onboarding | Slack delivery and post-call nudges, self-tuning alerts, 15-minute self-serve setup, ClickUp or Linear, Zendesk or Intercom, Salesforce, Pipedrive or Attio |
| 4 | Investor report | Report template, build from live data, edit by asking, founder approval and send, Mercury connector, QuickBooks |
| 5 | AI tools, portfolio and AINative products | MCP server and investor update skill for Claude, Cody, Codex and Cursor, investor access for Paul, portfolio cockpit, ZeroPipeline, ZeroBooks, ZeroInvoice and ServiceOS connectors, showcase feed, second company |

Sprint 1 is mostly reuse. The HubSpot connector is the one piece built fresh. Stripe uses Ledger code, per-company keys use the credential vault, and the scorecard adapts smb-dash. Sprint 1 also shows the team’s real pace, which sets the dates for later sprints. Sprints 1 and 2 hold everything Paul asked for in his brief for the first portfolio company. Sprints 3 to 5 hold the rest of his list and then the items that matter less to him, including AINative’s own products. Every story in the backlog is 3 points or less. The sprints get reshaped once sprint 1 shows the team’s real pace.

**Paul’s pilot CEO asked for GRR, NRR and CAC.** All three are on the scorecard in sprint 2, calculated in code (story SD-27). Gross revenue retention, net revenue retention and customer acquisition cost are customer requests from the first pilot, not extras.

Dates get set after the first sprint shows the team's real pace. Every issue starts with a failing test.

**Success measures**

- Every headline KPI matches AINative Lab's current number or has a written reason.
- Daily syncs finish before the team starts work.
- Most alert votes are Useful. Set the target with Paul after two weeks of votes.
- The founder approves the monthly report in one sitting, with every gap listed.
- A new company completes setup in 15 minutes, the target in Paul's brief.
- GRR, NRR and CAC appear on the scorecard with a source and a label, as the pilot CEO asked.
- A founder can ask AINative for help with a gap, and the request reaches AINative with the company, the gap and the tool.
- Paul’s first company sees its First Read findings and locks three agreed changes before setup ends.

## Build log for the showcase

The log starts with the first commit and gives Paul and the other partners real numbers to share with founders.

- Start date, finish date and hours for each milestone
- What was built, and which ZeroDB and AI Kit features it used
- Before and after: time spent on the weekly report and the investor update
- What went wrong and how it was fixed

## Questions for the call with Paul

- [ ] Can we have the demo's code and the Rulebook, and may the Rulebook be stored in ZeroDB?
- [ ] Which sections does Right Side Capital want in every monthly investor report?
- [ ] Which company should go second?
- [ ] How should the handoff work so portfolio founders who want deeper connectors, custom agents or compliance-ready AI infrastructure reach AINative, and who sees the list of requests?
- [ ] Is Sales Doctor also a lead generation tool for Right Side’s portfolio, and how should that be described to founders?
- [ ] Which companies make up the first wave of 10 to 25, and which call recorder and CRM does the first company use?
- [ ] How should the seeded healthcare pilot connect under its zero patient personal data rule?
- [ ] What is the leanest first version Paul wants in front of the first wave?
