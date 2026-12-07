# Coral

**Many small things. One big impact.**

Try it: **[moaesmaeili.github.io/micro-campaign-agent](https://moaesmaeili.github.io/micro-campaign-agent/)**
(sign in with your email, 15 free credits).

[![tests](https://github.com/moaesmaeili/micro-campaign-agent/actions/workflows/tests.yml/badge.svg)](https://github.com/moaesmaeili/micro-campaign-agent/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)

By **Moa Esmaeili** · [LinkedIn](https://www.linkedin.com/in/moaesmaeili/) · **[Read the case study](docs/case-study.md)**

Most lifecycle programs run 10–15 campaigns and journeys. Everyone in a segment of
2,000 gets the same email, even though they have different problems. This project
is Coral, an AI agent that does the opposite. It reads the CRM, finds **small cohorts of
customers who are near-identical** on the signals that matter for a business goal,
and writes one email that is right for each group.

The idea is the shape, not a fixed number: **many campaigns, each to a small list
of people in the same situation.** Think hundreds of campaigns of a handful of
people each. Cohort size is a setting (default 5–10 people), and so is how
similar people must be to share an email (default 85%).

> All data here is **synthetic**. "Acme Analytics" and every company, person and
> email address in `data/` are made up. No real customer data was used.

## Why I built this

I've spent my career in lifecycle and CRM marketing, building cohorts by hand.
The best emails I ever sent went to tiny groups of people in exactly the same
situation. They didn't scale, because every one of them took a person to find
the group, check the data and write the copy. AI changes that maths. This
project is my test of how far it goes: can an agent find those groups, write
the email a good CSM would write, and learn what works, while a human still
approves every send? I also wanted to show how I'd measure it, because "the AI
wrote an email" is not a result.

## Status

| Phase | What | Status |
|---|---|---|
| 1 | Synthetic CRM with hidden patterns + playbook library | ✅ done |
| 2 | Agent core: goal intake → playbook choice → small cohorts → drafts | ✅ done |
| 3 | Scoring against hidden patterns + simulated learning loop | ✅ done |
| 4 | Web demo: recorded session, cohort explorer, live agent with spending limits | ✅ done |
| 5 | [Case study](docs/case-study.md) + [walkthrough video script](docs/video-script.md) | ✅ case study · video: script ready, recording next |

## Quick start

Most of the project runs **without an API key**: the CRM, the cohort builder,
the scorecards and the learning simulation are plain Python.

```bash
git clone https://github.com/moaesmaeili/micro-campaign-agent.git
cd micro-campaign-agent
uv sync                                     # needs uv: https://docs.astral.sh/uv/

# No API key needed
uv run microcohort cohorts renewal_at_risk                       # cohorts for one playbook
uv run microcohort cohorts renewal_at_risk --min-size 3 --max-size 6   # smaller lists
uv run python scripts/evaluate.py           # CRM-reading scorecard
uv run python scripts/simulate_learning.py  # 12-month learning simulation (~2 min)
uv run pytest -q                            # tests

# Needs an Anthropic API key
export ANTHROPIC_API_KEY=...
uv run microcohort chat                     # talk to the agent
uv run microcohort web                      # web demo at http://127.0.0.1:8000 (sign-in codes print in the log)
uv run python scripts/eval_playbook_choice.py   # ~9 agent turns
uv run python scripts/eval_copy.py          # ~20 Claude calls
```

The synthetic CRM is already in `data/crm/`. To rebuild it (same output every
run: fixed seed, "today" = 2026-12-01): `uv run python scripts/generate_crm.py`.

## Web demo

`uv run microcohort web` starts the demo at http://127.0.0.1:8000. Visitors sign in
with their email and a 6-digit code, then get:

| View | What it shows | Uses Claude? |
|---|---|---|
| Chat | A simple chat with the agent. **Results first:** one message with a goal gets the playbook choice, the cohorts and **three versions of the email for the top 3 cohorts**, each reply ends with three next steps to click. You pick the best version on each card, then download the plan (`.md`) and the recipient list with every email filled in per person (`.csv`) | Yes: 1 credit per message, 15 credits per email address |
| Cohorts | One card per cohort with who's in it and why; move the similarity and size settings | No |
| Example | The recorded four-turn session below, with its drafted emails | No |

When a visitor runs out of credits, a short note says it's a demo, links to this repo and
to my LinkedIn. Downloads and session files are deleted after 24 hours, and old sign-in
codes and logins are cleaned up, so nothing piles up on the server.

Settings (environment variables):

| Variable | Default | What it does |
|---|---|---|
| `DEMO_CREDITS` | 15 | messages per email address |
| `DEMO_DAILY_BUDGET_USD` | 10 | live chat pauses for everyone once today's spend passes this |
| `DEMO_FILE_TTL_HOURS` | 24 | when downloads and session files are deleted |
| `DEMO_ALLOWED_ORIGINS` | none | sites allowed to call the API, e.g. the GitHub Pages address |
| `BREVO_API_KEY` + `DEMO_EMAIL_FROM` | | send sign-in codes through Brevo's HTTPS API (free: 300 emails a day) |
| `SMTP_USER` + `SMTP_PASSWORD` | | or through SMTP, e.g. Gmail with an app password (`SMTP_HOST`, `SMTP_PORT` default to Gmail) |

With no email settings, codes are printed in the server log, which is fine for local use.

### Hosting it yourself

The page is static and the API is one small Python service, so they can live apart:

- **Page: GitHub Pages.** `.github/workflows/pages.yml` publishes `src/microcohort/web/static/`
  and points it at the API (repository variable `CORAL_API_URL`, default
  `https://coral-agent.onrender.com`).
- **API: Render** (free plan) from `render.yaml`. In Render's dashboard, add
  `ANTHROPIC_API_KEY`, `BREVO_API_KEY` and `DEMO_EMAIL_FROM`. Render's free plan blocks
  SMTP, which is why the default sender there is Brevo's HTTPS API.
- Sign-in uses a bearer token kept in the browser, so the page and the API can be on
  different domains.

Two things to know about the free plan: the service sleeps after 15 idle minutes (the
first request takes up to a minute, and the page says so), and its disk is wiped on every
restart, which resets credits. Set a monthly spend limit in the Anthropic Console as the
hard cap.

### Which model does what

Each role can run on a different Claude model. The defaults come from running the same
evals on both (`eval/results/*_haiku*.json`), with the judge fixed on Opus:

| Role | Opus 5.5 | Haiku 5.5 | Default |
|---|---|---|---|
| Agent: choosing playbooks (9 briefs) | 9/9 first choice, 74% precision | **9/9, 74%: same** (80% on the 5,000-company CRM) | **Haiku** |
| Writer: emails passing the judge | **8/9** | 6/9 (generic copy, a misread fact) | **Opus** |
| Writer: angle follows send history | 9/9 | 6/9 | Opus |

### What a visitor costs

Measured with `scripts/measure_cost.py`: a typical visitor states a goal, builds
cohorts, and drafts 3 emails. List prices. The default row is remeasured on the 5,000-company CRM; the other two rows are from the 2,000-company one.

| Setup | Goal → plan | Build cohorts | Draft 3 emails | Session |
|---|---:|---:|---:|---:|
| Everything on Opus | $0.063 | $0.079 | $0.151 | $0.29 |
| **Haiku agent + Opus writer (default)** | **$0.001** | **$0.002** | **$0.109** | **$0.11** |
| Everything on Haiku | $0.001 | $0.002 | $0.004 | $0.008 |

With the default, chatting costs a fraction of a cent per message; each drafted email
costs about $0.03. In the web demo (results first, three versions per cohort), a
message that builds cohorts and drafts 3 cohorts cost **$0.18** in testing, and so did
a follow-up that drafted 3 more. So a visitor costs about $0.20 for a first look and at
most around $2.50 if they use all 15 credits on drafting; the daily budget caps the total.

## How we know the agent is good

Most AI email demos stop at "look, it wrote an email." This one is scored.

The demo company, **Acme Analytics**, is a fictional B2B SaaS with 5,000 customer
accounts and about 18,800 contacts, with six months of product usage, support tickets,
NPS comments and CSM call notes. Its CRM is generated with **known patterns hidden
inside**: 100 accounts whose champion just left, 300 accounts about to outgrow their
seats, 200 renewals quietly cooling, and so on. Each pattern also shows up in the
softer signals, the way it would in a real CRM: a cooling renewal has falling usage,
tickets about slow reports, and a CSM note about frustration. The agent never sees the answer key.
We measure how much of it the agent finds, and how much revenue those accounts represent.

| Playbook | Accounts that qualify | Contacts to email | ARR at stake |
|---|---:|---:|---:|
| Expansion-ready | 319 | 679 | $8.3M |
| Cross-department spread | 153 | 153 | $9.3M |
| Advocacy ask | 237 | 237 | $8.2M |
| Onboarding stall | 175 | 515 | $4.3M |
| Silent champion | 150 | 150 | $4.2M |
| Win back lost expansion | 125 | 221 | $3.1M |
| Champion left | 100 | 100 | $2.9M |
| Renewal at risk | 201 | 469 | $2.1M |
| Plan-tier upgrade | 200 | 451 | $1.5M |
| Webinar invite* | 1,908 | 3,688 | $48.9M |

\* Webinar invite was added after the CRM was generated, so it has no hidden pattern or answer key and isn't scored on CRM reading. Its ARR is the accounts invited, not revenue at risk.

## How the agent works

**Claude reasons, code computes.** The LLM never touches raw CRM rows.

```
you: "NRR slipped. Protect upcoming renewals. CSMs can handle ~15 cohorts."
        │
        ▼
 Agent (Claude Haiku 5.5, tool use; emails written by Claude Opus 5.5)
  1. get_crm_overview     what data do we have, how clean is it
  2. list_playbooks       size every playbook in $ARR
     record_recommendation  recommend 1-3 playbooks for the goal (logged, scored)
  3. build_cohorts        small cohorts (size and similarity are settings);
                          explains coverage vs. tightness
  4. draft_emails         one email per cohort: fact sheet + peer benchmark +
                          send history by trait, then checked in code
  5. save_campaign_plan   selected cohorts vs backlog, recipient + 1:1 lists
```

| Step | Who does it | How |
|---|---|---|
| Job titles → department + seniority | Claude, once per unique title (cached) | 434 unique titles in ~100 s |
| Who qualifies for a playbook | Code | Rules from `playbooks.yaml` |
| Cohorts | Code | Exact match on the playbook's traits, relaxed step by step; a cohort is kept only above a similarity threshold, and everyone else goes to a **1:1 list** instead of a poorly fitting email |
| Which angle tends to work | Code | Learned per trait from send history (`learning.py`) |
| Choosing the angle and writing copy | Claude | Sees only a fact sheet (including a real peer benchmark) and the send history; personal details are merge tags filled per person |
| Checking the copy | Code | Flags numbers not in the fact sheet, merge tags that would be empty, and length |
| Holdout | Code | 10% of each playbook's accounts get no email, so the outcome can be compared (`measurement.py`) |
| Sending | Nobody | Drafts wait for human review |

**Goals Coral doesn't cover.** Playbooks are for existing customers: retention, expansion, activation, engagement, advocacy and event registration. For anything else (new leads, ads, pricing), the agent says so, names the closest playbook and why it only partly fits, and asks the user to choose instead of forcing a weak match.

**Contact lock:** once a playbook claims a contact, later playbooks in the session skip them, so nobody gets two campaigns at once. The agent picks the build order and explains why.

**The coverage vs. tightness trade-off.** At 85% similarity and the default size
of 5–10, broad playbooks put about 70% of contacts into tight cohorts. Playbooks
with one person per account (silent champion, advocacy) only reach 6–10%, because
60–100 people spread across 4 traits rarely make groups of 5. The agent shows
coverage at 75% / 85% / 95% and lets the lifecycle owner choose. Smaller minimum
sizes raise coverage too.

**Holdout groups: how we'll know it worked.** Every playbook build keeps back a random 10%
of its qualifying accounts (whole accounts, so colleagues are never split; repeatable, by a
hash of playbook and account). They get no email from this playbook or any later one in the
session. The plan says what to compare after the window: the playbook's business outcome
(renews on time, opens an expansion deal, registers for the webinar), not replies, because
people who got no email can't reply to it. It also gives the smallest effect the test can
detect. That number is the honest part: at 10%, most B2B playbooks here are too small to read
in one send (Expansion-ready detects 15.7 points from a 10% base; Webinar invite detects
2.8 points), so the plan says to keep the same holdout across several sends. The base rates
in `playbooks.yaml` are planning assumptions to replace with your own history.

**Learning from the versions people pick.** In the web demo every cohort gets three versions
and the visitor picks one. Each pick is saved with the cohort's traits (role, seniority,
company size), and the counts are learned per trait, like the send history: a pick for
Finance Directors also informs the next Finance cohort. Once a trait has been shown at least
3 times, the writer sees which angles people chose next to the reply history ("picks say what
a lifecycle person would send; replies say what customers answer"), and the picker shows
"Earlier picks for people like these". One pick per visitor per cohort counts.

## Scorecard

Every number below comes from a script in `scripts/` and can be reproduced. Raw
results are in `eval/results/`.

### 1. Does it learn what works? (`simulate_learning.py`)

The thesis of micro-campaigns: **a 10-person campaign is too small to learn from,
so learn from traits shared across hundreds of campaigns.** Twelve simulated months
of sends to about 420 cohorts (2,758 people). Replies come from a hidden reply model
that the learners never see. Each result is the average of 30 runs.

![Extra replies versus no learning, by month: learning per trait reaches +79 by month 12, learning per campaign +19, the ceiling +165](docs/learning_curve.png)

| Strategy | Replies in 12 months | Share of the possible gain |
|---|---:|---:|
| Random angle (no learning, how most teams work) | 1,030 | — |
| Learn per campaign (each cohort's own history) | 1,050 | 12% |
| **Learn per trait across cohorts (this agent)** | **1,110** | **48%** |
| Perfect knowledge of the reply model (ceiling) | 1,196 | 100% |

- **Learning per campaign barely beats random.** Ten people is noise. Learning across traits closes about half the gap to perfect, four times what per-campaign learning gets.
- **Tight cohorts trade reach for relevance.** At 95% similarity the reply rate is 3.9%, against 3.3% at 75%, but there are 1.6× fewer total replies. That's why people who don't fit a tight cohort go to a 1:1 list instead of a worse email.
- **It recovered 4 of the 7 hidden preferences** (e.g. Finance × ROI framing, 1.5× learned vs 2.5× true; IT × capacity warning, 1.6× vs 2.0×). Of the 3 it missed, one can't be learned from this data: the only playbook that offers "feedback ask" only emails champions, never individual contributors. The other two stayed too thin, e.g. Sales × ROI framing got 10 replies in 322 sends.
- The learner's one tuning setting (200 pseudo-sends) was fixed before the sweep, on the smaller CRM. On this data the sweep is flat (30 → 51%, 100 → 50%, **200 → 48%**, 400 → 47%), so the setting doesn't drive the result.

### 2. Does it pick the right playbook for a goal? (`eval_playbook_choice.py`)

Ten business briefs ("protect next quarter's renewals", "we need G2 reviews",
"NRR above 110%"...), each with the playbooks a lifecycle lead would accept.

| Check | Result |
|---|---|
| First choice is acceptable | **10 / 10** |
| Share of all recommendations that are acceptable | 73% (80% before the webinar playbook; 74% on the smaller CRM) |

Run with the default Haiku agent on the 5,000-company CRM. The other 27% are second or third picks outside the strict answer list (for example, webinars as a second pick for slow onboarding). Some are
reasonable (cross-department for an expansion goal), some are weak (see
*Known issues*). The answer lists were fixed before running.

### 3. Is each email right for its cohort? (`eval_copy.py`)

One email per playbook for its top cohort, scored 1–5 by a judge on cohort fit,
groundedness, guardrails, clear ask and tone. A draft passes only if every score
is 4 or higher. To prove the judge catches problems, two deliberately bad emails
must fail: generic copy with invented stats, and a good email sent to the wrong cohort.

| Check | v1 | v2 | v3: richer CRM |
|---|---:|---:|---:|
| Agent drafts passing | 7 / 9 | **8 / 9** | **8 / 9** |
| Bad emails caught by the judge | 2 / 2 | 2 / 2 | 2 / 2 |
| Angle matches the send history's top pick | 9 / 9 | 9 / 9 | 6 / 9 |

The v1 failures were real: a fact about 10 people presented as an industry
trend, and an invented claim about buyer behaviour. Two general rules were added
to the writer. The remaining failure was an advocacy email the judge called
generic. The cause was the playbook, not the writer: its goal said "referral"
and it gave no reason why these people were asked. The playbook is now fixed
(see *Known issues*).

v3 is the 5,000-company CRM with usage trends, ticket text, NPS comments and CSM
notes in the fact sheet. Advocacy now passes. The one failure is a win-back email the
judge called mail-merged (it lists seat numbers instead of telling a story). With more
facts, the writer overrides the send history more often (6 / 9 instead of 9 / 9), and
says why: e.g. history favours value recap for one renewal cohort, but every account
in it has open tickets, so it leads with the problem instead.

### 4. Does it read the CRM correctly? (`evaluate.py`)

| Check | Result |
|---|---|
| Department from messy job titles | 100% |
| Seniority from messy job titles | 93.5% (misses are genuinely ambiguous: Controller, President) |
| Qualifying accounts found | 100% per playbook |
| Right people to email at those accounts | 95–100% per playbook |

## Example session

`runs/20261204-141626/` (recorded on the earlier 2,000-company CRM, in the guided CLI flow) is a complete four-turn conversation: the goal, the
plan, the cohorts, three drafted emails and the saved plan.
In it, the agent:
- chose Champion left before Renewal at risk, so that newly inherited contacts get the right email;
- trimmed 24 cohorts to the 15 the CSMs can handle;
- said when the send history drove an angle (3.9% vs 2.8%) and when a near-tie was decided by the playbook rule instead;
- flagged two drafts where the code check caught invented call lengths ("20-minute").

## Limitations

- **Synthetic data.** The CRM and the reply model are generated, so the scores
  show the method works when the patterns exist. They don't say how often those
  patterns exist in a real CRM.
- **Picks reset with the demo server.** Picks live in the demo's SQLite file, which Render's
  free plan wipes on restart. Measured outcomes for the holdouts need a real send and a real CRM.
- **Simulated learning.** The learning results come from a simulated year of
  sends, not real replies. The learner is simple on purpose (per-trait Beta
  estimates with Thompson sampling) and can't see interactions between traits.
- **The judge is the same model as the writer.** The two bad-email checks show it
  isn't rubber-stamping, but a human-labelled sample would be stronger. With 9
  cases per eval, a single case moves a score by 11 points.
- **Nothing is sent.** There is no email-service integration. Drafts and
  recipient lists are files (`.md` plan, `.csv` list) for a human to review and upload.
- **One CRM shape.** The loader expects HubSpot-style CSV exports with the
  columns in `data/crm/`. Another CRM needs a small mapping layer in `data.py`.

## Known issues

- **Silent champion for multi-threading.** For "more relationships per account",
  the agent sometimes adds Silent champion as a second pick. That playbook
  re-engages one existing contact, so it doesn't add relationships.
- **Win back lost expansion for tier upgrades.** For "move customers to higher
  tiers", the agent sometimes adds the win-back playbook. It's about reopening
  lost deals, which is only partly the same goal.
- **Advocacy playbook fixed after scoring.** Its goal is now `advocacy` (was
  `referral`), and its guardrails ask the writer to say why these people are
  asked and to name the review site (G2). The copy eval above predates the fix
  and hasn't been rerun.
- **Low coverage for one-person-per-account playbooks** at the default settings
  (see the trade-off above). Lower the minimum size or similarity, or use the 1:1 list.

## Repo layout

```
playbooks/playbooks.yaml     the lifecycle playbooks (the domain expertise)
src/microcohort/
  config.py                  settings: model, cohort size, default similarity
  data.py                    load CRM, derive lifecycle signals
  roles.py                   job title -> department + seniority (Claude)
  playbooks.py               playbook rules + who to email
  cohorts.py                 cohort builder + similarity score
  drafting.py                fact sheet + peer benchmark + send history -> email -> code checks
  learning.py                per-trait angle learner (Thompson sampling)
  agent.py                   the conversational agent and its tools
  cli.py                     `microcohort` command
  web/                       web demo: FastAPI app, email sign-in, credits, downloads, static page
scripts/generate_crm.py      builds the synthetic CRM + answer key
scripts/evaluate.py          scores CRM reading against the answer key
scripts/simulate_learning.py 12-month learning simulation (+ builds the send history)
scripts/eval_playbook_choice.py  goal -> playbook eval
scripts/eval_copy.py         email quality judge with negative controls
scripts/plot_learning_curve.py   draws docs/learning_curve.png
scripts/measure_cost.py      tokens and USD of one typical visitor session
tests/                       offline tests (no API key)
render.yaml                  the API on Render; .github/workflows/pages.yml puts the page on GitHub Pages
eval/results/                raw results of every eval
data/crm/                    what the agent sees (HubSpot-style export)
data/cache/                  cached title classifications + trained send history
data/ground_truth/           answer key: the agent never reads this
runs/                        one folder per session: plan, drafts, lists, transcript
```

## The data

HubSpot-style properties, messy on purpose: free-text job titles ("VP, Operations",
"Head of Ops", "vp ops"), about 4% blank titles, contacts with bounced emails, and noise
records built to look like a pattern without matching it.

| File | Rows | Key fields |
|---|---:|---|
| `companies.csv` | 5,000 | industry, employees, plan tier, seats purchased/active, MRR, renewal date, last login, features adopted, usage % of plan limit, health score, NPS, CSM |
| `contacts.csv` | 18,809 | job title, champion / billing flags, status (active / bounced / left), last email open / click / reply |
| `deals.csv` | 18,251 | new business, renewals, expansions (won / lost + reason / open) |
| `tickets.csv` | 4,538 | category, priority, subject and description text, created date, status |
| `usage_monthly.csv` | 115,951 | events and active users per account, feature (dashboards, reports, alerts, data sources, API, sharing) and month, June–November |
| `nps_responses.csv` | 5,899 | score and free-text comment per contact (3,812 with comments) |
| `notes.csv` | 4,169 | CSM call and meeting notes per account |

The answer key (`data/ground_truth/`) holds each contact's true role and seniority,
the accounts and contacts that qualify for each playbook, and a hidden reply model.
Only the eval and simulation scripts read it.

## License

[MIT](LICENSE) © 2026 Moa Esmaeili
