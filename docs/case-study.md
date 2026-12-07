# Case study: Coral, an AI agent for micro-cohort lifecycle email

**Moa Esmaeili** · Lifecycle & CRM marketing · [Live demo](https://moaesmaeili.github.io/micro-campaign-agent/) · [Code](https://github.com/moaesmaeili/micro-campaign-agent) · [LinkedIn](https://www.linkedin.com/in/moaesmaeili/)

> **In one line:** I built an agent that turns one business goal into many small, grounded
> email campaigns for existing B2B customers, and I measured it like a lifecycle program,
> not like a chatbot.

| | |
|---|---|
| **Goal** | Protect and grow revenue from existing customers with emails written for the exact situation a small group is in |
| **What it does** | Reads the CRM, picks the right playbook, builds cohorts of 5–10 near-identical people, writes three grounded versions per cohort, keeps a holdout |
| **Result** | Finds 100% of the qualifying accounts hidden in a 5,000-company CRM; 8 of 9 emails pass a strict judge; learning per trait captures **48%** of the possible reply gain vs **12%** for learning per campaign |
| **Cost** | About $0.20 per visitor session; $0.03 per drafted email |
| **Built with** | Claude Haiku 5.5 (agent) + Claude Opus 5.5 (writer and judge), Python, FastAPI; live on GitHub Pages + Render |

---

## 1. The problem

Most lifecycle programs run 10–15 campaigns and journeys. A segment of 2,000 customers gets the
same email, even though inside it there are dozens of different situations: a renewal cooling
because reports are slow, a champion who just left, a team about to run out of seats.

Everyone in lifecycle knows the best emails go to tiny groups in exactly the same situation.
They don't scale because each one takes a person to find the group, check the data and write
the copy. That is a cost problem, and AI changes the cost.

**The bet:** many campaigns, each to a handful of people who share the signals that matter for
the goal. Hundreds of 5–10-person campaigns instead of a dozen big ones, with a human still
approving every send.

## 2. What I built

You give Coral a goal in plain words: *"Protect renewals coming up in the next 90 days. CSMs can
handle about 15 cohorts."* In one turn it:

1. **Reads the CRM**: accounts, contacts, deals, tickets, six months of product usage, NPS comments and CSM notes.
2. **Sizes every playbook in ARR** and recommends one to three that fit the goal, with the reason. Ten playbooks cover retention, expansion, activation, advocacy and events.
3. **Builds small cohorts.** People are grouped only if they match on the playbook's traits (role, seniority, company size, usage trend…) above a similarity threshold. Anyone who doesn't fit a tight group goes to a **1:1 list** for a CSM, instead of getting a worse email.
4. **Writes three versions per cohort**, each from a fact sheet: real usage changes, ticket subjects, NPS feedback, a peer benchmark and what worked before for people like these.
5. **Checks the copy in code**: no number that isn't in the data, no empty merge tags, the right length.
6. **Keeps a 10% holdout** per playbook so the outcome can be measured, and explains how big an effect the test can detect.

In the web demo you then choose one email per cohort, step by step, download the plan and the
recipient list, and see the hand-off to an email tool (HubSpot, simulated).

**The design rule: Claude reasons, code computes.** The model never touches raw CRM rows.
Code finds who qualifies, builds the cohorts, learns from history and checks the copy.
The model chooses the playbook, the angle and the words.

## 3. How I measured it

"The AI wrote an email" is not a result. So the demo CRM, a fictional B2B SaaS with 5,000
accounts and about 18,800 contacts, is generated with **known patterns hidden inside**: 100 accounts
whose champion just left, 300 about to outgrow their seats, 200 renewals quietly cooling. Each
pattern also shows up in the softer signals, the way it would in real life: a cooling renewal
has falling usage, tickets about slow reports and a frustrated CSM note.

The agent never sees the answer key. Four scorecards check it:

| Question | How it's tested | Result |
|---|---|---|
| Does it read the CRM right? | Against the hidden answer key | **100%** of qualifying accounts found; 95–100% of the right people; 100% of departments from messy job titles |
| Does it choose the right playbook? | 10 business briefs, answer lists fixed before running | **10 / 10** first choices acceptable |
| Is each email right for its cohort? | A judge scores fit, groundedness, guardrails, ask and tone; a pass needs 4+ on all five | **8 / 9** pass; the judge also fails **2 / 2** deliberately bad emails |
| Does it learn what works? | 12 simulated months, ~420 cohorts, a hidden reply model, 30 runs | Per-trait learning gets **48%** of the possible gain; per-campaign learning gets **12%** |

The last result is the core of the idea. **A 10-person campaign is too small to learn from.**
Learning per campaign barely beats picking angles at random. Learning per trait (what works for
Finance directors, for growing accounts) shares what's learned across hundreds of small campaigns
and gets four times more of the gain.

## 4. Decisions and trade-offs

**Two models, chosen by eval, not by default.** I ran the same evals on both. Haiku chose
playbooks exactly as well as Opus (9/9), so the agent runs on Haiku. Opus wrote clearly better
emails (8/9 vs 6/9), so it writes. That cut the cost of a session from $0.29 to $0.11 with no
loss where it matters.

**Tight cohorts trade reach for relevance.** At 95% similarity, reply rate rises (3.9% vs 3.3%
at 75%) but total replies fall 1.6×. So similarity is a setting with a sensible default (85%),
the agent shows coverage at three levels, and people who don't fit go to a 1:1 list. The
lifecycle owner decides, not the model.

**Grounded or nothing.** Early drafts invented details ("a 20-minute call"). A code check now
flags any number not in the fact sheet, and the writer is told to say "a short call". Groundedness
is checked by code, then judged.

**Holdouts that tell the truth.** At 10%, most B2B playbooks are too small to read in one send.
For example, Expansion-ready can only detect a 15.7-point lift. The plan says so and recommends
keeping the same holdout across several sends. It measures the business outcome (renewed on time,
expansion opened), not replies, because people who got no email can't reply.

**Human in the loop by design.** Nothing is sent. Every cohort gets three versions and a person
picks one. Those picks are learned per trait too: they show what a lifecycle person would send,
next to what customers actually answer.

**Built to be shown.** It's a public demo on my API key: email sign-in, 15 credits per person,
a daily spending cap, files that expire in 24 hours, about $0.20 per visitor.

## 5. What I learned

- **The playbooks are the product.** Most quality gains came from sharper playbook rules and
  guardrails, not from prompt tricks. One email kept failing as "generic" until I fixed the
  playbook: its goal said "referral" but gave no reason why these people were asked.
- **More data changes behaviour.** With usage, tickets and notes in the fact sheet, the writer
  overrides the send history more often (6/9 instead of 9/9), and explains why: history favours a
  value recap, but every account in the cohort has open tickets, so it leads with the problem.
  That's what a good CSM would do.
- **Measure the agent like a program.** Answer keys, negative controls, holdouts and cost per
  session made every change a decision instead of a guess.

## 6. Limits, and what I'd do with real data

The data and the reply model are synthetic, so the scores show the method works *when the
patterns exist*, not how often they exist in a real CRM. The judge is the same model family as
the writer; the bad-email checks show it isn't rubber-stamping, but a human-labelled sample would
be stronger.

With a real CRM, the next steps are clear:

1. Map the real CRM fields (the loader expects HubSpot-style exports; others need a small mapping).
2. Replace the planning base rates with the company's own history.
3. Run two or three playbooks with holdouts for a full cycle and read the business outcome.
4. Connect the email tool for real, still with human approval before every send.

---

**Try it:** [moaesmaeili.github.io/micro-campaign-agent](https://moaesmaeili.github.io/micro-campaign-agent/) ·
**Read the code and evals:** [github.com/moaesmaeili/micro-campaign-agent](https://github.com/moaesmaeili/micro-campaign-agent) ·
**Talk to me:** [LinkedIn](https://www.linkedin.com/in/moaesmaeili/)
