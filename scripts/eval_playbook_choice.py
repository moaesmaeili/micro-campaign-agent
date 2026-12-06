"""Does the agent pick the right playbooks for a business goal?

Each case is a brief a lifecycle lead might give, plus the playbooks an
experienced lifecycle lead would accept as the answer. The agent runs its
normal first turn and records its recommendation with record_recommendation.

Scored:
  top-1     the agent's first choice is an acceptable playbook
  precision share of everything it recommended that is acceptable

Usage: uv run python scripts/eval_playbook_choice.py   (~9 agent turns)
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from microcohort.agent import Session
from microcohort.config import AGENT_MODEL, OPUS

OUT = Path(__file__).resolve().parents[1] / "eval" / "results"
TAG = "" if AGENT_MODEL == OPUS else "_" + AGENT_MODEL.split("-")[1]  # e.g. _haiku
SUFFIX = (" Assume CSMs and account managers can send, and capacity is about 15 cohorts this month. "
          "Don't ask me questions: recommend the playbooks now.")

CASES = [
    ("Protect the renewals coming up next quarter. Metric: gross renewal rate.",
     {"renewal_at_risk", "champion_left"}),
    ("Grow expansion revenue from healthy, happy customers this quarter. Metric: expansion ARR.",
     {"expansion_ready", "plan_limit", "lost_expansion_winback"}),
    ("Marketing needs more G2 reviews and two customer case studies for the website.",
     {"advocacy"}),
    ("New customers aren't getting value fast enough. Metric: share of new customers active by day 90.",
     {"onboarding_stall"}),
    ("Too many accounts depend on one person. We want more relationships per account to lower churn risk.",
     {"cross_department", "champion_left"}),
    ("Move Starter and Growth customers up to higher tiers. Metric: upgrade ARR.",
     {"plan_limit"}),
    ("Reopen the upsell conversations we lost earlier this year when budgets were frozen.",
     {"lost_expansion_winback"}),
    ("Our main contacts at healthy accounts have gone quiet on email. Re-engage them before planning season.",
     {"silent_champion"}),
    ("Increase the number of customers registering for our product webinars.",
     {"webinar_invite"}),
    ("The board wants net revenue retention above 110%: protect what we have and grow it.",
     {"renewal_at_risk", "champion_left", "expansion_ready", "plan_limit", "lost_expansion_winback"}),
]


def run_case(case):
    brief, good = case
    s = Session()
    try:
        s.send(brief + SUFFIX)
    except Exception as e:  # keep going; record the failure
        return {"brief": brief, "error": str(e)}
    rec = s.recommendations[-1]["playbook_ids"] if s.recommendations else []
    return {
        "brief": brief,
        "acceptable": sorted(good),
        "recommended": rec,
        "top1": bool(rec) and rec[0] in good,
        "precision": round(sum(p in good for p in rec) / len(rec), 2) if rec else 0.0,
        "called_tool": bool(s.recommendations),
    }


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(run_case, CASES))
    (OUT / f"playbook_choice{TAG}.json").write_text(json.dumps(results, indent=2))

    ok = [r for r in results if "error" not in r]
    for r in results:
        if "error" in r:
            print(f"ERROR  {r['brief'][:60]}  {r['error']}")
            continue
        mark = "PASS" if r["top1"] else "MISS"
        print(f"{mark}  {r['brief'][:70]:<70}  -> {', '.join(r['recommended']) or '(no recommendation)'}")
    print(f"\ntop-1 accuracy {sum(r['top1'] for r in ok)}/{len(ok)}   "
          f"mean precision {sum(r['precision'] for r in ok) / max(1, len(ok)):.0%}   "
          f"recorded via tool {sum(r['called_tool'] for r in ok)}/{len(ok)}")


if __name__ == "__main__":
    main()
