"""Write one email per micro-cohort, grounded in facts from the CRM.

The writer only sees a fact sheet built in code. Personal details go in as
merge tags ({{first_name}}, {{seats_active}} ...) that are filled per contact at
send time, so one email fits ten people without inventing anything about them.
After drafting, code checks the copy: unknown merge tags, numbers that are not
in the fact sheet, and length.
"""

from __future__ import annotations

import contextvars
import re
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

from . import llm
from .cohorts import Cohort
from .config import WRITER_MODEL
from .data import TODAY_TS
from .learning import TRAITS, AngleLearner
from .playbooks import Playbook

# Merge tags the writer may use, and the CRM column behind each one.
MERGE_FIELDS = {
    "first_name": "firstname",
    "company": "company",
    "plan_tier": "plan_tier",
    "seats_active": "seats_active",
    "seats_purchased": "seats_purchased",
    "seat_utilization_pct": "seat_utilization_pct",
    "usage_pct_of_limit": "usage_pct_of_limit",
    "limit_feature": "limit_feature",
    "key_features_adopted": "key_features_adopted",
    "open_tickets": "open_tickets",
    "top_ticket_category": "top_ticket_category",
    "industry": "industry",
    "csm_owner": "csm_owner",
    "account_manager": "account_manager",
    # From product usage (last 3 months vs the 3 before)
    "usage_change": "usage_change",            # e.g. "down 42%", "up 18%", "about the same"
    "top_feature": "top_feature",
    "declining_feature": "declining_feature",
    "declining_feature_drop": "declining_feature_drop",   # e.g. "48%"
    "growing_feature": "growing_feature",
}
TAG_RE = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}")
NUM_RE = re.compile(r"\d+(?:[.,]\d+)?")
MAX_WORDS = 150

SYSTEM = """You are a senior lifecycle marketer writing to existing B2B SaaS customers
of Acme Analytics (an analytics platform). Each email goes to a small cohort of
people who share the same situation, so it should read like a personal note
from their CSM or account manager, not a newsletter.

Rules:
- Use only facts from the fact sheet. Never invent events, features, customer
  names, results or numbers. If a number is not in the fact sheet, don't use it.
- Facts describe THIS cohort only. Never generalize them into claims about a
  wider group ("finance teams on Pro..."), and no claims about how buyers or
  markets behave in general.
- A cohort-level fact (a range, "most common topic") is not true of every
  person. Don't pair it with a merge tag in a way that could contradict it, and
  state ranges exactly ("two years or more", not "more than two years").
- Personal details go in merge tags exactly as listed, e.g. {{first_name}}.
  Write around numeric tags so the sentence works for any value, including 1
  ("open tickets: {{open_tickets}}" rather than "your {{open_tickets}} tickets").
- No numbers that aren't in the fact sheet, including meeting lengths and dates:
  write "a short call", not "a 20-minute call".
- Plain text. Under 120 words in the body. One clear ask. No exclamation marks,
  no "I hope this email finds you well", no "just checking in".
- The best emails point at something real about these customers: a usage change,
  a ticket topic, feedback they gave, what they told their CSM. Use those facts when
  they fit the angle. Refer to feedback and call notes in general terms ("a few of
  you have told us..."), never attribute one person's words to the whole cohort,
  and never mention internal notes, health scores or NPS scores.
- Follow every playbook guardrail.
- Sign off with the sender merge tag given in the fact sheet."""

SCHEMA = {
    "type": "object",
    "properties": {
        "angle": {"type": "string"},
        "angle_rationale": {"type": "string"},
        "subject": {"type": "string"},
        "body": {"type": "string"},
        "facts_used": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["angle", "angle_rationale", "subject", "body", "facts_used"],
    "additionalProperties": False,
}
# Several versions in one call, so a human can pick the best one.
OPTIONS_SCHEMA = {
    "type": "object",
    "properties": {"options": {"type": "array", "items": SCHEMA}},
    "required": ["options"],
    "additionalProperties": False,
}


def _prepare(members: pd.DataFrame) -> pd.DataFrame:
    m = members.copy()
    m["seat_utilization_pct"] = (m["seat_utilization"] * 100).round().astype(int)
    m["usage_pct_of_limit"] = m["usage_pct_of_limit"].round().astype("Int64")
    if "usage_trend_pct" in m:
        t = m["usage_trend_pct"]
        m["usage_change"] = np.select([t.isna(), t <= -5, t >= 5],
                                      [None, "down " + t.abs().astype("Int64").astype(str) + "%",
                                       "up " + t.astype("Int64").astype(str) + "%"], "about the same")
        m["usage_change"] = m["usage_change"].where(t.notna())
        m["declining_feature_drop"] = (m["declining_feature_pct"].astype("Int64").astype(str) + "%").where(
            m["declining_feature_pct"].notna())
    for col in ("top_feature", "declining_feature", "growing_feature", "usage_change", "declining_feature_drop"):
        if col not in m:
            m[col] = None
    return m


# Tags that read badly when the value is 0 ("you have 0 open tickets").
ZERO_SENSITIVE = {"open_tickets"}


def available_tags(prepared: pd.DataFrame) -> dict[str, str]:
    """Merge tags with a usable value for every member (an empty tag would send 'nan')."""
    ok = {}
    for tag, col in MERGE_FIELDS.items():
        values = prepared[col]
        if values.isna().any() or (values.astype(str) == "").any():
            continue
        if tag in ZERO_SENSITIVE and (values == 0).any():
            continue
        ok[tag] = col
    return ok


def peer_benchmark(cohort: Cohort, crm) -> str | None:
    """A real peer fact from the CRM, so 'peer proof' never needs invented numbers."""
    m = cohort.members
    plan = m["plan_tier"].mode().iat[0]
    band = m["employee_band"].astype(str).mode().iat[0]
    a = crm.accounts
    peers = a[(a["plan_tier"] == plan) & (a["employee_band"] == band)
              & ~a["hs_object_id"].isin(m["associatedcompanyid"])]
    if len(peers) < 10:
        return None
    d = crm.deals
    won = d[(d["dealtype"] == "expansion") & (d["dealstage"] == "closedwon")]
    won = won[(TODAY_TS - pd.to_datetime(won["closedate"])).dt.days <= 365]
    k = int(peers["hs_object_id"].isin(won["associatedcompanyid"]).sum())
    return (f"Peer benchmark: of {len(peers)} other Acme customers on the {plan} plan with {band} employees, "
            f"{k} ({round(100 * k / len(peers))}%) expanded their contract in the last 12 months; their median "
            f"seat utilization is {round(peers['seat_utilization'].median() * 100)}% and median key features "
            f"adopted is {int(peers['key_features_adopted'].median())}.")


def cohort_traits(cohort: Cohort) -> dict:
    return {t: cohort.members[t].astype(str).mode().iat[0] for t in TRAITS}


def pick_guidance(cohort: Cohort, book: Playbook, picks) -> tuple[str, list[dict]]:
    """Which versions people chose for similar cohorts. Internal only, like the send history."""
    if picks is None or not picks.total:
        return "", []
    prefs = [p for p in picks.for_cohort(cohort_traits(cohort), book.angles) if p["shown"]]
    if not prefs:
        return "", []
    lines = ["PEOPLE'S PICKS (internal, never mention it in the email): when lifecycle people chose between "
             "versions for similar cohorts, they picked"]
    lines += [f"  {p['angle']}: {p['picked']} of {p['shown']} times shown; " + "; ".join(p["drivers"]) for p in prefs]
    lines.append("  Picks say what a lifecycle person would send; the send history says what customers answer. "
                 "Weigh both, and say in the rationale when the picks changed your order.")
    return "\n".join(lines), prefs


def angle_guidance(cohort: Cohort, book: Playbook, learner: AngleLearner | None) -> tuple[str, list[dict]]:
    """What past sends say about each angle for people like these. Internal only:
    kept out of the fact sheet so its numbers can never be quoted to customers."""
    if learner is None:
        return "", []
    traits = cohort_traits(cohort)
    recs = learner.recommend(traits, book.angles)
    lines = ["SEND HISTORY (internal, never mention it in the email): replies from past sends to similar people"]
    for r in recs:
        lines.append(f"  {r['angle']}: expected reply rate {r['expected_reply_rate']:.1%}"
                     + (f"; {'; '.join(r['drivers'])}" if r["drivers"] else ""))
    lines.append("  Prefer the angle with the strongest history, unless the facts can't support it honestly.")
    return "\n".join(lines), recs


def fact_sheet(cohort: Cohort, book: Playbook, crm=None) -> tuple[str, dict[str, str]]:
    """Facts the writer may use, each with an id, plus the rendered sheet."""
    m = _prepare(cohort.members)
    facts: dict[str, str] = {}

    def add(text: str):
        facts[f"F{len(facts) + 1}"] = text

    add("Sender's company: Acme Analytics, a B2B analytics platform. These people are existing customers.")
    add(f"Playbook: {book.name}. Business goal: {book.goal}. {book.qualify}")
    add(f"Everyone in this cohort shares: " + ", ".join(f"{k} = {v}" for k, v in cohort.shared.items()))
    add(f"Cohort size: {len(m)} people at {m['associatedcompanyid'].nunique()} companies.")
    add(f"Seat utilization in the cohort ranges {m['seat_utilization_pct'].min()}-{m['seat_utilization_pct'].max()}%.")
    add(f"Customer tenure ranges {m['tenure_days'].min() // 30}-{m['tenure_days'].max() // 30} months.")
    if m["tickets_90d"].sum() > 0:
        top = m["top_ticket_category"].dropna()
        add(f"{(m['tickets_90d'] > 0).sum()} of {len(m)} have support tickets in the last 90 days"
            + (f"; most common topic: {top.mode().iat[0]}." if len(top) else "."))
    if m["usage_pct_of_limit"].notna().any():
        add(f"Usage of their plan limit ranges {m['usage_pct_of_limit'].min()}-{m['usage_pct_of_limit'].max()}%.")
    if book.id == "lost_expansion_winback":
        add(f"They discussed expanding {int(m['lost_expansion_days_ago'].min())}-{int(m['lost_expansion_days_ago'].max())} "
            f"days ago and paused for {cohort.shared.get('lost_expansion_reason', 'budget/timing')} reasons.")
    if book.id == "champion_left":
        add("Their previous main point of contact at the company is no longer reachable.")
    if book.id == "webinar_invite":
        topic = cohort.shared.get("webinar_topic", "getting started")
        add(f"Webinar topic for this cohort: {topic}. It is the product feature their companies use least, "
            "so the session should show what it does for people in their role. Date and link are not set yet.")
    if book.id == "advocacy":
        add("All gave Acme a 9 or 10 in their last NPS response.")
    if "usage_trend_pct" in m and m["usage_trend_pct"].notna().any():
        t = m.drop_duplicates("associatedcompanyid")
        tr = t["usage_trend_pct"].dropna().astype(int)
        add(f"Product usage (all events, last 3 months vs the 3 before) changed between {tr.min():+d}% and "
            f"{tr.max():+d}% across these companies; {(t['usage_trend'] == 'declining').sum()} of {len(t)} declining, "
            f"{(t['usage_trend'] == 'growing').sum()} growing.")
        add(f"Most used feature: {t['top_feature'].mode().iat[0]} "
            f"({(t['top_feature'] == t['top_feature'].mode().iat[0]).sum()} of {len(t)} companies).")
        if t["declining_feature"].notna().any():
            f = t["declining_feature"].mode().iat[0]
            d = t.loc[t["declining_feature"] == f, "declining_feature_pct"].astype(int)
            add(f"Feature that fell the most: {f} at {(t['declining_feature'] == f).sum()} companies "
                f"(drops of {d.min()}-{d.max()}%).")
        if t["growing_feature"].notna().any():
            f = t["growing_feature"].mode().iat[0]
            add(f"Feature that grew the most: {f} at {(t['growing_feature'] == f).sum()} companies.")
    if "recent_ticket_subjects" in m and m["recent_ticket_subjects"].notna().any():
        subjects = m.drop_duplicates("associatedcompanyid")["recent_ticket_subjects"].dropna().str.split("; ").explode()
        add("Recent support ticket subjects: " + "; ".join(f'"{k}" ({v})' for k, v in subjects.value_counts().head(3).items()) + ".")
    if "nps_comment" in m and m["nps_comment"].notna().any():
        c = m["nps_comment"].dropna().value_counts().head(3)
        add("Feedback people in this cohort gave in surveys (each from one person, paraphrase in general terms): "
            + " | ".join(f'"{k}"' + (f" ({v} people)" if v > 1 else "") for k, v in c.items()))
    if "last_csm_note" in m and m["last_csm_note"].notna().any():
        n = m.drop_duplicates("associatedcompanyid")
        n = n[n["last_csm_note_days_ago"] <= 120]["last_csm_note"].dropna().value_counts().head(3)
        if len(n):
            add("What these customers told their CSM on recent calls (internal notes; reference in general terms, "
                "never mention notes): " + " | ".join(f'"{k}" ({v} companies)' for k, v in n.items()))
    if crm is not None and (peer := peer_benchmark(cohort, crm)):
        add(peer)

    sender_tag = "{{csm_owner}}" if book.send_as == "csm" else "{{account_manager}}"
    example = m.head(3)
    merge_lines = [f"  {{{{{tag}}}}} e.g. " + ", ".join(str(v) for v in example[col].tolist())
                   for tag, col in available_tags(m).items()]

    sheet = "\n".join([
        f"PLAYBOOK: {book.name}",
        f"Allowed angles: {', '.join(book.angles)}",
        "Guardrails:", *[f"  - {g}" for g in book.guardrails],
        f"Sender: {book.send_as} -> sign with {sender_tag}",
        "", "FACTS (cite the ids you use):", *[f"  {k}: {v}" for k, v in facts.items()],
        "", "MERGE TAGS (filled per person at send time):", *merge_lines,
    ])
    return sheet, facts


def check(draft: dict, sheet: str, members: pd.DataFrame) -> dict:
    """Code checks on the copy. Anything flagged needs a human look before sending."""
    text = draft["subject"] + "\n" + draft["body"]
    tags = set(TAG_RE.findall(text))
    unknown = sorted(tags - set(available_tags(_prepare(members))))
    stripped = TAG_RE.sub("", text)
    sheet_numbers = set(NUM_RE.findall(sheet))
    unverified = sorted({n for n in NUM_RE.findall(stripped) if n not in sheet_numbers})
    words = len(draft["body"].split())
    return {
        "unknown_merge_tags": unknown,
        "unverified_numbers": unverified,
        "word_count": words,
        "passed": not unknown and not unverified and words <= MAX_WORDS,
    }


def render_parts(draft: dict, member: pd.Series) -> tuple[str, str]:
    """Subject and body with every merge tag filled for one person."""
    row = _prepare(member.to_frame().T).iloc[0]
    fill = lambda m: str(row[MERGE_FIELDS[m.group(1)]]) if m.group(1) in MERGE_FIELDS else m.group(0)
    return TAG_RE.sub(fill, draft["subject"]), TAG_RE.sub(fill, draft["body"])


def render(draft: dict, member: pd.Series) -> str:
    subject, body = render_parts(draft, member)
    return f"Subject: {subject}\n\n{body}"


def draft_one(cohort: Cohort, book: Playbook, notes: str = "", crm=None,
              learner: AngleLearner | None = None, options: int = 1, picks=None) -> dict:
    """One email for the cohort, or `options` versions (best first) for a human to pick from.
    The top-level fields always hold the recommended (first) version."""
    sheet, facts = fact_sheet(cohort, book, crm)
    guidance, recs = angle_guidance(cohort, book, learner)
    pick_text, prefs = pick_guidance(cohort, book, picks)
    prompt = sheet + (f"\n\n{guidance}" if guidance else "") + (f"\n\n{pick_text}" if pick_text else "") + \
        (f"\n\nNOTES FROM THE CAMPAIGN OWNER:\n{notes}" if notes else "")
    if options > 1:
        prompt += (f"\n\nWrite {options} versions of the email for exactly these people, each with a "
                   "different allowed angle (if fewer angles are allowed, vary the approach instead). "
                   "Order them best first: the first one is your recommendation.")
        out = llm.structured(system=SYSTEM, prompt=prompt, schema=OPTIONS_SCHEMA, effort="medium",
                             model=WRITER_MODEL, max_tokens=24000)
        versions = out["options"][:options]
    else:
        prompt += "\n\nPick the best allowed angle for exactly these people, then write the email."
        versions = [llm.structured(system=SYSTEM, prompt=prompt, schema=SCHEMA, effort="medium",
                                   model=WRITER_MODEL)]
    first = cohort.members.iloc[0]
    for v in versions:
        v["facts_used"] = [f for f in v["facts_used"] if f in facts]
        v["checks"] = check(v, sheet, cohort.members)
        v["preview_first_recipient"] = render(v, first)
    draft = {k: versions[0][k] for k in SCHEMA["required"]}
    return {
        "cohort_id": cohort.id,
        "playbook": book.id,
        **draft,
        "options": versions if options > 1 else [],
        "chosen": None,
        "checks": versions[0]["checks"],
        "history_ranking": [{"angle": r["angle"], "expected_reply_rate": r["expected_reply_rate"],
                             "drivers": r["drivers"]} for r in recs],
        "people_picks": prefs,
        "preview_first_recipient": versions[0]["preview_first_recipient"],
        "recipients": cohort.members["email"].tolist(),
        "status": "pending_review",
    }


def draft_many(items: list[tuple[Cohort, Playbook]], notes: str = "", crm=None,
               learner: AngleLearner | None = None, workers: int = 4, options: int = 1, picks=None) -> list[dict]:
    with ThreadPoolExecutor(max_workers=workers) as pool:
        # Each thread runs in a copy of the caller's context, so usage tracking follows it.
        futures = [pool.submit(contextvars.copy_context().run, draft_one, c, b, notes, crm, learner, options, picks)
                   for c, b in items]
        return [f.result() for f in futures]
