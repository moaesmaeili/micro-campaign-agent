# Coral

**Many small things. One big impact.**

Try it: **[moaesmaeili.github.io/micro-campaign-agent](https://moaesmaeili.github.io/micro-campaign-agent/)**
(sign in with your email, 5 free messages).

[![tests](https://github.com/moaesmaeili/micro-campaign-agent/actions/workflows/tests.yml/badge.svg)](https://github.com/moaesmaeili/micro-campaign-agent/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)

By **Moa Esmaeili** · [LinkedIn](https://www.linkedin.com/in/moaesmaeili/)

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
| 5 | Case study + walkthrough video | next |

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
| Chat | A simple chat with the agent: give it a goal, it picks playbooks, builds cohorts and writes **three versions of the email per cohort**. You pick the best one on each card, then download the plan (`.md`) and the recipient list with every email filled in per person (`.csv`) | Yes: 1 credit per message, 5 credits per email address |
| Cohorts | One card per cohort with who's in it and why; move the similarity and size settings | No |
| Example | The recorded four-turn session below, with its drafted emails | No |

When a visitor runs out of credits, a short note says it's a demo, links to this repo and
to my LinkedIn. Downloads and session files are deleted after 24 hours, and old sign-in
codes and logins are cleaned up, so nothing piles up on the server.

Settings (environment variables):

| Variable | Default | What it does |
|---|---|---|
| `DEMO_CREDITS` | 5 | messages per email address |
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
| Agent: choosing playbooks (9 briefs) | 9/9 first choice, 74% precision | **9/9, 74%: same** | **Haiku** |
| Writer: emails passing the judge | **8/9** | 6/9 (generic copy, a misread fact) | **Opus** |
| Writer: angle follows send history | 9/9 | 6/9 | Opus |

### What a visitor costs

Measured with `scripts/measure_cost.py`: a typical visitor states a goal, builds
cohorts, and drafts 3 emails. List prices.

| Setup | Goal → plan | Build cohorts | Draft 3 emails | Session |
|---|---:|---:|---:|---:|
| Everything on Opus | $0.063 | $0.079 | $0.151 | $0.29 |
| **Haiku agent + Opus writer (default)** | **$0.001** | **$0.002** | **$0.085** | **$0.09** |
| Everything on Haiku | $0.001 | $0.002 | $0.004 | $0.008 |

With the default, chatting costs a fraction of a cent per message; each drafted email
costs about $0.03. A visitor's 5 credits typically cost $0.05 to $0.30 in total.
The web demo writes three versions per cohort in one call, which costs more per cohort
than one version (not yet measured; expect roughly two to three times the writer cost).

## How we know the agent is good

Most AI email demos stop at "look, it wrote an email." This one is scored.

The demo company, **Acme Analytics**, is a fictional B2B SaaS with 2,000 customer
accounts and about 7,500 contacts. Its CRM is generated with **known patterns hidden
inside**: 40 accounts whose champion just left, 120 accounts about to outgrow their
seats, 80 renewals quietly cooling, and so on. The agent never sees the answer key.
We measure how much of it the agent finds, and how much revenue those accounts represent.

| Playbook | Accounts that qualify | Contacts to email | ARR at stake |
|---|---:|---:|---:|
| Expansion-ready | 131 | 274 | $3.5M |
| Cross-department spread | 61 | 61 | $4.0M |
| Advocacy ask | 101 | 101 | $2.7M |
| Silent champion | 60 | 60 | $1.5M |
| Onboarding stall | 70 | 206 | $1.2M |
| Win back lost expansion | 50 | 99 | $1.2M |
| Champion left | 40 | 40 | $0.8M |
| Renewal at risk | 80 | 198 | $0.7M |
| Plan-tier upgrade | 80 | 184 | $0.7M |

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
| Sending | Nobody | Drafts wait for human review |

**Contact lock:** once a playbook claims a contact, later playbooks in the session skip them, so nobody gets two campaigns at once. The agent picks the build order and explains why.

**The coverage vs. tightness trade-off.** At 85% similarity and the default size
of 5–10, broad playbooks put about 70% of contacts into tight cohorts. Playbooks
with one person per account (silent champion, advocacy) only reach 6–10%, because
60–100 people spread across 4 traits rarely make groups of 5. The agent shows
coverage at 75% / 85% / 95% and lets the lifecycle owner choose. Smaller minimum
sizes raise coverage too.

## Scorecard

Every number below comes from a script in `scripts/` and can be reproduced. Raw
results are in `eval/results/`.

### 1. Does it learn what works? (`simulate_learning.py`)

The thesis of micro-campaigns: **a 10-person campaign is too small to learn from,
so learn from traits shared across hundreds of campaigns.** Twelve simulated months
of sends to 148 cohorts (1,034 people). Replies come from a hidden reply model
that the learners never see. Each result is the average of 30 runs.

![Extra replies versus no learning, by month: learning per trait reaches +34 by month 12, learning per campaign +3, the ceiling +62](docs/learning_curve.png)

| Strategy | Replies in 12 months | Share of the possible gain |
|---|---:|---:|
| Random angle (no learning, how most teams work) | 346 | — |
| Learn per campaign (each cohort's own history) | 349 | 5% |
| **Learn per trait across cohorts (this agent)** | **380** | **55%** |
| Perfect knowledge of the reply model (ceiling) | 408 | 100% |

- **Learning per campaign is no better than random.** Ten people is noise. Learning across traits closes more than half the gap to perfect.
- **Tight cohorts trade reach for relevance.** At 95% similarity the reply rate is 3.5%, against 3.0% at 75%, but there are 3× fewer total replies. That's why people who don't fit a tight cohort go to a 1:1 list instead of a worse email.
- **It recovered 4 of the 7 hidden preferences** (e.g. Finance × ROI framing, 1.8× learned vs 2.5× true). Of the 3 it missed, one can't be learned from this data: the only playbook that offers "feedback ask" only emails champions, never individual contributors. The other two were too thin to learn, e.g. IT × capacity warning got 1 reply in 75 sends.
- The learner's one tuning setting was fixed before the sweep. The sweep confirms it is the best value tested (30 → 17%, 100 → 43%, **200 → 55%**, 400 → 46%).

### 2. Does it pick the right playbook for a goal? (`eval_playbook_choice.py`)

Nine business briefs ("protect next quarter's renewals", "we need G2 reviews",
"NRR above 110%"...), each with the playbooks a lifecycle lead would accept.

| Check | Result |
|---|---|
| First choice is acceptable | **9 / 9** |
| Share of all recommendations that are acceptable | 74% |

The 26% are second or third picks outside the strict answer list. Some are
reasonable (cross-department for an expansion goal), some are weak (see
*Known issues*). The answer lists were fixed before running.

### 3. Is each email right for its cohort? (`eval_copy.py`)

One email per playbook for its top cohort, scored 1–5 by a judge on cohort fit,
groundedness, guardrails, clear ask and tone. A draft passes only if every score
is 4 or higher. To prove the judge catches problems, two deliberately bad emails
must fail: generic copy with invented stats, and a good email sent to the wrong cohort.

| Check | v1 | v2 |
|---|---:|---:|
| Agent drafts passing | 7 / 9 | **8 / 9** |
| Bad emails caught by the judge | 2 / 2 | 2 / 2 |
| Angle matches the send history's top pick | 9 / 9 | 9 / 9 |

The v1 failures were real: a fact about 10 people presented as an industry
trend, and an invented claim about buyer behaviour. Two general rules were added
to the writer. The remaining failure was an advocacy email the judge called
generic. The cause was the playbook, not the writer: its goal said "referral"
and it gave no reason why these people were asked. The playbook is now fixed
(see *Known issues*).

### 4. Does it read the CRM correctly? (`evaluate.py`)

| Check | Result |
|---|---|
| Department from messy job titles | 100% |
| Seniority from messy job titles | 93.4% (misses are genuinely ambiguous: Controller, President) |
| Qualifying accounts found | 98–100% per playbook |
| Right people to email at those accounts | 95–100% per playbook |

## Example session

`runs/20261204-141626/` is a complete four-turn conversation: the goal, the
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
| `companies.csv` | 2,000 | industry, employees, plan tier, seats purchased/active, MRR, renewal date, last login, features adopted, usage % of plan limit, health score, NPS, CSM |
| `contacts.csv` | 7,545 | job title, champion / billing flags, status (active / bounced / left), last email open / click / reply |
| `deals.csv` | 7,276 | new business, renewals, expansions (won / lost + reason / open) |
| `tickets.csv` | 1,808 | category, priority, created date, status |

The answer key (`data/ground_truth/`) holds each contact's true role and seniority,
the accounts and contacts that qualify for each playbook, and a hidden reply model.
Only the eval and simulation scripts read it.

## License

[MIT](LICENSE) © 2026 Moa Esmaeili
