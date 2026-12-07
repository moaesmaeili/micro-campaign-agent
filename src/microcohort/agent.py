"""The conversational agent: a lifecycle strategist with five tools.

Claude does the reasoning (what's the goal, which playbooks, which trade-offs,
what to say). Code does the computing (who qualifies, cohort maths, checks).
"""

from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime
from typing import Callable

import pandas as pd

from . import cohorts as cohort_lib
from . import drafting, llm, roles
from .config import AGENT_MODEL, CACHE_DIR, ROOT, COHORT_MAX, COHORT_MIN, DEFAULT_MIN_SIMILARITY, RUNS_DIR, TODAY
from .data import CRM
from .learning import AngleLearner
from .measurement import DEFAULT_HOLDOUT_PCT, holdout_mask, holdout_plan, plan_markdown
from .playbooks import load_playbooks, qualify

MAX_DRAFTS_PER_CALL = 8

SYSTEM = f"""You are the micro-cohort lifecycle agent for Acme Analytics, a B2B SaaS
analytics platform. You work with its lifecycle, customer success and account
management team. Today is {TODAY.isoformat()}.

Your method: instead of a few big campaigns, find many small cohorts (default
{COHORT_MIN}-{COHORT_MAX} people, adjustable) of existing
customers who are near-identical on the signals that matter for a goal, and write
one email that is right for each group. Playbooks (written by the team's lifecycle
lead) define who qualifies and which traits must match inside a cohort.
The CRM holds companies, contacts, deals, support tickets (with text), six months of
product usage per feature, NPS responses with comments, and CSM call notes. The writer
grounds each email in these: usage changes, ticket topics, feedback, what customers said.
{{flow}}
Style: concise and concrete. Lead with numbers ($ ARR, people, coverage %).
Use only numbers that tools returned. Never invent customer data. Use short
tables when comparing options. Write like a sharp lifecycle lead talking to a
colleague, not like a consultant."""

GUIDED_FLOW = f"""
How to run a session:
1. Understand the goal. If the user hasn't said, ask in ONE short message for the
   business goal (e.g. protect renewals, grow expansion revenue, activation),
   the success metric, and constraints (time window, team capacity, who sends).
   Don't ask about things they already told you.
2. Size the options with list_playbooks. Recommend 1-3 playbooks that fit the
   goal, ranked, in revenue terms (ARR at stake, contacts reachable). Explain the
   reasoning a lifecycle lead would give. Call record_recommendation with your
   ranked choice, then ask the user to confirm.
3. Build cohorts with build_cohorts (start at min_similarity {DEFAULT_MIN_SIMILARITY}).
   If coverage is low, explain the trade-off: a lower threshold reaches more
   people with emails that fit them less well; the rest go to a 1:1 list for the
   CSM. Recommend a threshold and let the user decide.
   Building a playbook claims its contacts, so later playbooks in this session
   skip them (one active campaign per person). Build in priority order.
   Every build holds back 10% of accounts as a holdout (no email). Report the outcome
   it measures and the smallest effect it can detect; if that effect is large relative
   to the base rate, suggest a bigger holdout or measuring several playbooks together.
4. Before drafting, confirm which cohorts to draft (default: the top few by ARR).
5. Draft with draft_emails. Report the angle chosen per cohort and any failed
   checks. The drafts use 12 months of send history (reply rates by trait and
   angle); say when the history drove the angle choice and when the writer
   overrode it. Nothing is ever sent: drafts wait for human review.
   If a draft lists other versions, don't paste the emails: the user sees every version
   as a card and picks the best one there. Say in a line or two what differs between
   them, and that once they've picked, they can download the plan and recipient list.
6. When the user is happy, call save_campaign_plan.

When no playbook fits the goal: playbooks cover existing customers only (the goals in
list_playbooks: retention, expansion, activation, engagement, advocacy, event registration).
If the user's goal is outside them (new-customer acquisition, pricing, hiring, ads or
another channel), or every playbook is only a loose fit, don't force one and don't build.
Say in one line what Coral covers and which playbook comes closest and why it only
partly fits, then call ask_user with that closest playbook first, one other relevant
playbook if there is one, and "Pick a different goal". Call record_recommendation only
once a playbook is chosen.
"""

# The web demo: visitors have a few messages, so every reply should deliver a result.
RESULTS_FIRST_FLOW = """
How to run this session (results first: the user has only a few messages):
1. When a message states a goal, even loosely, don't ask questions. In the same turn:
   get_crm_overview (first turn only), list_playbooks, record_recommendation (1-3
   playbooks, best first), build_cohorts for the best playbook at the default
   threshold, then draft_emails for its top 3 cohorts by ARR. Make sensible
   assumptions and state them in one line.
   If the message isn't a goal (a greeting, "what can you do?"), say in one or two
   sentences what you do, then call ask_user with three goals to pick from.
   If it is a goal but no playbook fits it, follow the no-fit rule below instead of step 1.
2. Follow-up requests (another playbook, a looser threshold, more cohorts, a different
   tone, shorter copy): act on them right away with the tools. Ask only when a request
   could mean two very different things.
   Whenever you need the user to choose, call ask_user (one question, 2-4 options,
   your recommendation first) instead of asking in plain text, and end your turn.
3. Never paste email copy in chat. Every draft has 3 versions; after your reply the
   page walks the user through them one cohort at a time ("Which email should this
   cohort get?"), then offers the plan (.md) and recipient list (.csv) to download.
4. Shape of every reply after tools ran (under 170 words, markdown):
   - **Bold one-line headline** with the result in numbers (cohorts, people, coverage,
     ARR at stake, emails drafted).
   - Why this playbook, in one or two sentences. On the first result, a short table
     of the runner-up playbooks (playbook, people, ARR).
   - How it will be measured, in one line: the holdout (people and accounts that get no
     email), the outcome compared after the window, and the smallest effect it can detect.
   - What the emails are built on: name the real signals behind them for these
     cohorts (e.g. dashboards usage down, tickets about slow reports, feedback about
     sync issues), and the angles the versions take.
   - After the FIRST full result only, one sentence that this runs on a synthetic CRM
     and that on the user's own CRM (usage, tickets, NPS, call notes) the cohorts and
     emails get sharper, because every fact comes from their real customers.
   - End with exactly three suggested next steps, each on its own line starting with
     "→ " and written as an instruction the user could send, e.g.
     "→ Draft emails for the next 3 cohorts" or "→ Build Expansion ready next".
     Each must be work you can do with your tools (build, rebuild at another
     threshold, draft more, redraft with a different tone). Never suggest things the
     user does on the page, like picking versions or downloading.
     No other lines may start with "→".

When no playbook fits the goal: playbooks cover existing customers only (the goals in
list_playbooks: retention, expansion, activation, engagement, advocacy, event registration).
If the user's goal is outside them (new-customer acquisition, pricing, hiring, ads or
another channel), or every playbook is only a loose fit, don't force one and don't build.
Say in one line what Coral covers and which playbook comes closest and why it only
partly fits, then call ask_user with that closest playbook first, one other relevant
playbook if there is one, and "Pick a different goal". Call record_recommendation only
once a playbook is chosen.
"""


def system_prompt(results_first: bool = False) -> str:
    return SYSTEM.replace("{flow}", RESULTS_FIRST_FLOW if results_first else GUIDED_FLOW)


def _tool(name: str, description: str, properties: dict) -> dict:
    return {
        "name": name,
        "description": description,
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": properties,
            "required": list(properties),
            "additionalProperties": False,
        },
    }


TOOLS = [
    _tool("get_crm_overview",
          "Accounts, contacts, total ARR, plan and industry mix, and data-quality notes "
          "for the connected CRM. Call once at the start.", {}),
    _tool("list_playbooks",
          "Every lifecycle playbook with its goal, qualifying rule, and how many accounts, "
          "reachable contacts and ARR qualify today (excluding contacts already claimed "
          "by playbooks built earlier in this session).", {}),
    _tool("build_cohorts",
          "Split one playbook's contacts into small cohorts of near-identical people. "
          "Returns coverage, the top cohorts by ARR with their shared traits and similarity, "
          "the size of the 1:1 list, and what coverage would be at other thresholds. "
          "Rebuilding a playbook replaces its previous cohorts.",
          {"playbook_id": {"type": "string", "description": "Playbook id from list_playbooks."},
           "min_similarity": {"type": "number",
                              "description": f"0-1. Minimum weighted similarity for a cohort. "
                                             f"Default {DEFAULT_MIN_SIMILARITY}."},
           "min_size": {"type": "integer", "description": f"Smallest cohort. Default {COHORT_MIN}."},
           "max_size": {"type": "integer", "description": f"Largest cohort. Default {COHORT_MAX}. "
                                                          "Change only if the user asks."},
           "holdout_pct": {"type": "number",
                           "description": f"0-50. Share of qualifying accounts held back with no email, to "
                                          f"measure the playbook's outcome against. Default {DEFAULT_HOLDOUT_PCT}; "
                                          "0 only if the user says they don't want to measure."}}),
    _tool("draft_emails",
          f"Write one grounded email per cohort (max {MAX_DRAFTS_PER_CALL} per call). Each draft "
          "picks an allowed angle, uses merge tags for personal details, and is checked in "
          "code for invented numbers and broken merge tags. Merge tags that would be empty, or 0 where "
          "a zero reads badly (open_tickets), are never offered to the writer. Takes ~20s per cohort.",
          {"cohort_ids": {"type": "array", "items": {"type": "string"}},
           "notes": {"type": "string",
                     "description": "Extra guidance from the user for the copy, or empty string."}}),
    _tool("record_recommendation",
          "Record which playbooks you recommend for the user's goal, best first. Call it "
          "every time you recommend playbooks, before asking the user to confirm.",
          {"playbook_ids": {"type": "array", "items": {"type": "string"}},
           "goal_summary": {"type": "string", "description": "The user's goal in one sentence."}}),
    _tool("save_campaign_plan",
          "Save the session as a campaign plan: goals, cohorts, recipient lists, drafts and "
          "1:1 lists, written to the run folder for review.",
          {"business_goal": {"type": "string"},
           "success_metric": {"type": "string"},
           "selected_cohort_ids": {"type": "array", "items": {"type": "string"},
                                   "description": "Cohorts the user chose for this campaign; the rest are backlog."},
           "summary": {"type": "string", "description": "3-6 sentences: what we're doing and why."}}),
]


ASK_USER = _tool(
    "ask_user",
    "Ask the user one question with 2-4 clickable options (they can also type their own "
    "answer). Use it instead of asking in plain text. Put your recommended option first. "
    "Your turn ends here; the answer arrives as the next user message.",
    {"question": {"type": "string", "description": "One short question, ending with '?'."},
     "options": {"type": "array", "items": {
         "type": "object",
         "properties": {"label": {"type": "string", "description": "1-6 words; sent as the answer."},
                        "description": {"type": "string", "description": "One line on what it means."}},
         "required": ["label", "description"], "additionalProperties": False}}})


def _load_crm() -> tuple[CRM, pd.DataFrame]:
    crm = CRM.load()
    mapping = roles.load_map()
    if not mapping:
        mapping = roles.build_map(crm.people["jobtitle"].unique().tolist())
    return crm, roles.apply(crm.people, mapping)


_SHARED: tuple[CRM, pd.DataFrame] | None = None
_SHARED_LOCK = threading.Lock()


def _shared_crm() -> tuple[CRM, pd.DataFrame]:
    global _SHARED
    with _SHARED_LOCK:
        if _SHARED is None:
            crm, people = _load_crm()
            crm.accounts  # build the derived signals once, before sessions read them in parallel
            _SHARED = (crm, people)
        return _SHARED


class Session:
    def __init__(self, emit: Callable[[str, str], None] | None = None, results_first: bool = False,
                 shared_data: bool = False):
        self.emit = emit or (lambda kind, text: None)
        self.system = system_prompt(results_first)
        self.tools = TOOLS + ([ASK_USER] if results_first else [])
        self._pending_results: list[dict] = []  # tool results waiting for the user's answer
        # The web demo shares one read-only copy of the CRM across all visitors' sessions.
        self.crm, self.people = _shared_crm() if shared_data else _load_crm()
        self.books = load_playbooks()
        self.learner = AngleLearner.load(CACHE_DIR / "angle_insights.json")
        self.recommendations: list[dict] = []
        self.cohorts: dict[str, cohort_lib.Cohort] = {}
        self.one_to_one: dict[str, pd.DataFrame] = {}
        self.drafts: dict[str, dict] = {}
        self.claimed: dict[int, str] = {}  # contact id -> playbook that claimed it
        self.messages: list = []
        self.usage = llm.Usage()
        self.holdouts: dict[str, pd.DataFrame] = {}     # playbook -> people held back (no email)
        self.measurement: dict[str, dict] = {}         # playbook -> holdout plan
        self.picks = None  # PickStats: versions people chose for earlier cohorts (the web demo fills it)
        self.email_options = 1  # versions per cohort; the web demo asks for 3 so people can pick
        self.run_dir = RUNS_DIR / f"{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:4]}"  # created on first save

    # ------------------------------------------------------------------ tools

    def _available(self, pid: str):
        acc, rec = qualify(pid, self.crm.accounts, self.people)
        mine = rec["hs_object_id"].map(lambda c: self.claimed.get(c) in (None, pid))
        return acc, rec[mine]

    def get_crm_overview(self) -> dict:
        return self.crm.overview()

    def list_playbooks(self) -> list[dict]:
        out = []
        for pid, b in self.books.items():
            acc, rec = self._available(pid)
            out.append({
                "id": pid, "name": b.name, "goal": b.goal, "metric": b.metric,
                "qualifies_when": b.qualify, "cohort_traits": b.similarity, "sender": b.send_as,
                "accounts": len(acc), "reachable_contacts": len(rec),
                "arr_at_stake": int(acc[acc["hs_object_id"].isin(rec["associatedcompanyid"])]["arr"].sum()),
            })
        return sorted(out, key=lambda r: -r["arr_at_stake"])

    def build_cohorts(self, playbook_id: str, min_similarity: float,
                      min_size: int = COHORT_MIN, max_size: int = COHORT_MAX,
                      holdout_pct: float = DEFAULT_HOLDOUT_PCT) -> dict:
        if playbook_id not in self.books:
            raise ValueError(f"Unknown playbook '{playbook_id}'. Use an id from list_playbooks.")
        book = self.books[playbook_id]
        # Rebuild: release this playbook's previous claims.
        self.cohorts = {k: c for k, c in self.cohorts.items() if c.playbook != playbook_id}
        self.claimed = {c: p for c, p in self.claimed.items() if p != playbook_id}

        if not 0 <= holdout_pct <= 50:
            raise ValueError("holdout_pct must be between 0 and 50.")
        _, everyone = self._available(playbook_id)
        held = holdout_mask(everyone["associatedcompanyid"], playbook_id, holdout_pct)
        rec, holdout = everyone[~held], everyone[held]
        self.holdouts[playbook_id] = holdout
        self.measurement[playbook_id] = holdout_plan(book, rec, holdout, holdout_pct)
        for cid in holdout["hs_object_id"]:  # held back: no other playbook emails them either
            self.claimed[int(cid)] = playbook_id
        built, left = cohort_lib.build(playbook_id, rec, book.similarity, min_similarity, min_size, max_size)
        for c in built:
            self.cohorts[c.id] = c
            for cid in c.members["hs_object_id"]:
                self.claimed[int(cid)] = playbook_id
        self.one_to_one[playbook_id] = left

        covered = sum(len(c.members) for c in built)
        what_if = {}
        for t in (0.75, 0.85, 0.95):
            alt, _ = cohort_lib.build(playbook_id, rec, book.similarity, t, min_size, max_size)
            what_if[str(t)] = {"cohorts": len(alt),
                               "coverage_pct": round(100 * sum(len(c.members) for c in alt) / max(1, len(rec)), 1)}
        return {
            "playbook": playbook_id,
            "min_similarity": min_similarity,
            "cohort_size": f"{min_size}-{max_size}",
            "cohort_traits_in_priority_order": book.similarity,
            "contacts": len(rec),
            "cohorts": len(built),
            "contacts_in_cohorts": covered,
            "coverage_pct": round(100 * covered / max(1, len(rec)), 1),
            # Count each account once: one account can have people in several cohorts.
            "arr_covered": int(pd.concat([c.members for c in built])
                               .drop_duplicates("associatedcompanyid")["arr"].sum()) if built else 0,
            "accounts_covered": int(pd.concat([c.members for c in built])["associatedcompanyid"].nunique())
                                if built else 0,
            "avg_similarity_pct": round(100 * sum(c.similarity for c in built) / max(1, len(built)), 1),
            "one_to_one_list": len(left),
            "coverage_at_other_thresholds": what_if,
            "measurement": self.measurement[playbook_id],
            "top_cohorts": [c.summary() for c in built[:12]],
            "more_cohorts_not_shown": max(0, len(built) - 12),
        }

    def draft_emails(self, cohort_ids: list[str], notes: str) -> list[dict]:
        unknown = [c for c in cohort_ids if c not in self.cohorts]
        if unknown:
            raise ValueError(f"Unknown cohort ids: {unknown}. Build cohorts first.")
        ids = cohort_ids[:MAX_DRAFTS_PER_CALL]
        items = [(self.cohorts[c], self.books[self.cohorts[c].playbook]) for c in ids]
        results = drafting.draft_many(items, notes, crm=self.crm, learner=self.learner,
                                       options=self.email_options, picks=self.picks)
        for d in results:
            self.drafts[d["cohort_id"]] = d
        self._save_drafts()
        return [{
            "cohort_id": d["cohort_id"], "angle": d["angle"], "why": d["angle_rationale"],
            "subject": d["subject"], "body": d["body"], "checks": d["checks"],
            "history_ranking": d["history_ranking"],
            **({"people_picks": d["people_picks"]} if d.get("people_picks") else {}),
            **({"other_versions_for_the_user_to_pick_from": [o["angle"] for o in d["options"][1:]]}
               if d["options"] else {}),
        } for d in results] + ([{"note": f"Only the first {MAX_DRAFTS_PER_CALL} were drafted."}]
                               if len(cohort_ids) > MAX_DRAFTS_PER_CALL else [])

    def choose_version(self, cohort_id: str, index: int) -> dict:
        """The user picked one of the drafted versions for a cohort."""
        d = self.drafts[cohort_id]
        v = d["options"][index]
        d.update({k: v[k] for k in ("angle", "angle_rationale", "subject", "body", "facts_used",
                                    "checks", "preview_first_recipient")})
        d["chosen"], d["status"] = index, "chosen"
        return d

    def record_recommendation(self, playbook_ids: list[str], goal_summary: str) -> dict:
        unknown = [p for p in playbook_ids if p not in self.books]
        if unknown:
            raise ValueError(f"Unknown playbook ids: {unknown}")
        self.recommendations.append({"playbook_ids": playbook_ids, "goal": goal_summary})
        return {"recorded": playbook_ids}

    def save_campaign_plan(self, business_goal: str, success_metric: str, summary: str,
                           selected_cohort_ids: list[str] | None = None) -> dict:
        selected = set(selected_cohort_ids or self.cohorts)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        rows = []
        for c in self.cohorts.values():
            m = c.members
            rows.append(m.assign(cohort_id=c.id, playbook=c.playbook, similarity=round(c.similarity, 3),
                                 selected=c.id in selected)[
                ["cohort_id", "playbook", "selected", "similarity", "hs_object_id", "firstname", "lastname", "email",
                 "jobtitle", "role_family", "seniority", "company", "arr"]])
        if rows:
            pd.concat(rows).to_csv(self.run_dir / "cohort_members.csv", index=False)
        for pid, left in self.one_to_one.items():
            if len(left):
                left[["hs_object_id", "firstname", "lastname", "email", "jobtitle", "company", "arr",
                      "csm_owner"]].to_csv(self.run_dir / f"one_to_one_{pid}.csv", index=False)

        for pid, held in self.holdouts.items():
            if len(held):
                held[["hs_object_id", "firstname", "lastname", "email", "jobtitle", "company", "arr"]].to_csv(
                    self.run_dir / f"holdout_{pid}.csv", index=False)

        lines = [f"# Campaign plan ({datetime.now():%Y-%m-%d %H:%M})", "",
                 f"**Business goal:** {business_goal}  ", f"**Success metric:** {success_metric}", "",
                 summary, ""]
        for title, group in [("Selected for this campaign", [c for c in self.cohorts.values() if c.id in selected]),
                             ("Backlog", [c for c in self.cohorts.values() if c.id not in selected])]:
            if not group:
                continue
            lines += [f"## {title} ({len(group)} cohorts, {sum(len(c.members) for c in group)} people)", "",
                      "| Cohort | People | Similarity | ARR | Shared traits | Draft |", "|---|---:|---:|---:|---|---|"]
            lines += self._plan_rows(group) + [""]
        if self.measurement:
            lines += ["## How we'll know it worked", "",
                      "Each playbook holds back a random share of accounts that get no email. After the window, "
                      "compare the outcome between the two groups: the difference is what the campaign caused.", ""]
            for pid, plan in self.measurement.items():
                lines += plan_markdown(self.books[pid], plan)
        (self.run_dir / "plan.md").write_text("\n".join(lines) + "\n")
        self._save_transcript()
        return {"saved_to": str(self.run_dir.relative_to(ROOT)), "files": sorted(p.name for p in self.run_dir.iterdir())}

    def _plan_rows(self, group) -> list[str]:
        lines = []
        for c in group:
            traits = ", ".join(f"{k}={v}" for k, v in c.shared.items())
            status = self.drafts[c.id]["status"] if c.id in self.drafts else "-"
            lines.append(f"| {c.id} | {len(c.members)} | {c.similarity:.0%} | ${c.arr:,} | {traits} | {status} |")
        return lines

    def _save_drafts(self):
        self.run_dir.mkdir(parents=True, exist_ok=True)
        (self.run_dir / "drafts.json").write_text(json.dumps(list(self.drafts.values()), indent=2, default=str))
        md = []
        for d in self.drafts.values():
            c = d["checks"]
            md += [f"## {d['cohort_id']}  ({d['angle']})", "", f"_{d['angle_rationale']}_", "",
                   f"**Subject:** {d['subject']}", "", d["body"], "",
                   f"Checks: {'passed' if c['passed'] else 'NEEDS REVIEW'}; {c['word_count']} words"
                   + (f"; unverified numbers {c['unverified_numbers']}" if c["unverified_numbers"] else "")
                   + (f"; bad merge tags {c['unknown_merge_tags']}" if c["unknown_merge_tags"] else ""),
                   "", "<details><summary>Preview for first recipient</summary>", "", "```",
                   d["preview_first_recipient"], "```", "</details>", "", "---", ""]
        (self.run_dir / "drafts.md").write_text("\n".join(md))

    def _save_transcript(self):
        self.run_dir.mkdir(parents=True, exist_ok=True)
        def plain(content):
            if isinstance(content, str):
                return content
            return [b if isinstance(b, dict) else b.model_dump(exclude_none=True) for b in content]
        data = [{"role": m["role"], "content": plain(m["content"])} for m in self.messages]
        (self.run_dir / "transcript.json").write_text(json.dumps(data, indent=1, default=str))

    # ------------------------------------------------------------------ loop

    def _run_tool(self, name: str, args: dict) -> str:
        fn = {"get_crm_overview": self.get_crm_overview, "list_playbooks": self.list_playbooks,
              "record_recommendation": self.record_recommendation,
              "build_cohorts": self.build_cohorts, "draft_emails": self.draft_emails,
              "save_campaign_plan": self.save_campaign_plan}[name]
        return json.dumps(fn(**args), default=str)

    def send(self, user_text: str) -> None:
        """Run one user turn to completion (the model may call several tools)."""
        if self._pending_results:  # the user is answering an ask_user question
            content = self._pending_results + [{"type": "text", "text": user_text}]
        else:
            content = user_text
        pending, self._pending_results = self._pending_results, []
        self.messages.append({"role": "user", "content": content})
        token = llm.tracker.set(self.usage)
        try:
            self._loop()
        except BaseException:
            self._pending_results = pending  # the caller rolls the turn back; keep the open question
            raise
        finally:
            llm.tracker.reset(token)
            self._save_transcript()

    def _loop(self) -> None:
        while True:
            response = llm.create(
                model=AGENT_MODEL,
                max_tokens=16000,
                system=self.system,
                tools=self.tools,
                messages=self.messages,
                thinking={"type": "adaptive", "display": "summarized"},
                output_config={"effort": "medium"},
                cache_control={"type": "ephemeral"},
            )
            # Append the full content (thinking, tool calls) unchanged.
            self.messages.append({"role": "assistant", "content": response.content})

            calls = []
            for block in response.content:
                if block.type == "thinking" and block.thinking:
                    self.emit("thinking", block.thinking)
                elif block.type == "text" and block.text.strip():
                    self.emit("text", block.text)
                elif block.type == "tool_use":
                    calls.append(block)

            if response.stop_reason == "max_tokens":
                self.emit("error", "Response hit the token limit and was cut off.")
            if response.stop_reason != "tool_use" or not calls:
                break

            results, asked = [], False
            for call in calls:
                if call.name == "ask_user":  # shown as clickable options; the answer is the next message
                    self.emit("ask", json.dumps(call.input))
                    results.append({"type": "tool_result", "tool_use_id": call.id,
                                    "content": "Shown to the user. Their answer is in the next message."})
                    asked = True
                    continue
                self.emit("tool", f"{call.name}({json.dumps(call.input)})")
                try:
                    out = self._run_tool(call.name, call.input)
                    results.append({"type": "tool_result", "tool_use_id": call.id, "content": out})
                except Exception as e:  # report to the model so it can recover
                    self.emit("error", f"{call.name} failed: {e}")
                    results.append({"type": "tool_result", "tool_use_id": call.id,
                                    "content": f"Error: {e}", "is_error": True})
            if asked:  # stop and wait for the user; their answer goes in with these results
                self._pending_results = results
                break
            self.messages.append({"role": "user", "content": results})
