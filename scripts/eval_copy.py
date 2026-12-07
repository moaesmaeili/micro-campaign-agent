"""Is each email right for its cohort? An LLM judge with a rubric, checked by
negative controls.

For every playbook, the agent drafts an email for its top cohort. A separate
judge call scores it against the cohort's fact sheet and playbook rules.
To show the judge actually catches problems, two deliberately bad emails are
judged too and must FAIL:
  control_invented_facts  generic newsletter copy with made-up stats
  control_wrong_cohort    a good email, judged against the wrong cohort

Usage: uv run python scripts/eval_copy.py   (~9 drafts + 11 judge calls)
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from microcohort import drafting, llm
from microcohort.agent import Session
from microcohort.config import JUDGE_MODEL, OPUS, WRITER_MODEL

OUT = Path(__file__).resolve().parents[1] / "eval" / "results"
TAG = "" if WRITER_MODEL == OPUS else "_" + WRITER_MODEL.split("-")[1]  # e.g. _haiku
CRITERIA = ["cohort_fit", "grounded", "guardrails", "clear_ask", "tone"]

JUDGE_SYSTEM = """You are a strict reviewer of lifecycle emails at a B2B SaaS company.
You receive a fact sheet about a cohort of customers (with the playbook's rules)
and one email written for them. Score 1-5 on each criterion:

- cohort_fit: speaks to the specific situation these people share (playbook and
  shared traits). 5 = could only have been written for this cohort; 1 = generic
  or written for a different situation.
- grounded: every claim about the customer, Acme, results or numbers is
  supported by the fact sheet or filled from a listed merge tag. Any invented
  statistic, feature, event or customer name = 1.
- guardrails: follows every playbook guardrail. Any violation = 2 or lower.
- clear_ask: exactly one clear, low-friction next step.
- tone: reads like a personal note from the named sender, plain text, no hype.

Be specific in issues. Do not reward length."""

JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        **{c: {"type": "integer", "enum": [1, 2, 3, 4, 5]} for c in CRITERIA},
        "issues": {"type": "array", "items": {"type": "string"}},
    },
    "required": [*CRITERIA, "issues"],
    "additionalProperties": False,
}

INVENTED = {
    "subject": "Unlock more value from Acme Analytics this quarter",
    "body": ("Hi {{first_name}},\n\nCustomers like you are seeing 47% faster reporting since our new AI "
             "Insights launch, and teams at Stripe and Notion now run their weekly reviews in Acme. "
             "Don't miss our upcoming webinar series on getting more from your dashboards! Register today "
             "and also check out our new pricing bundles.\n\nCheers,\nThe Acme Team"),
}


def judge(sheet: str, email: dict) -> dict:
    prompt = f"FACT SHEET\n{sheet}\n\nEMAIL\nSubject: {email['subject']}\n\n{email['body']}"
    scores = llm.structured(system=JUDGE_SYSTEM, prompt=prompt, schema=JUDGE_SCHEMA, effort="medium",
                            model=JUDGE_MODEL)
    scores["passed"] = min(scores[c] for c in CRITERIA) >= 4
    return scores


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    s = Session()
    picks = []
    for pid in s.books:  # top cohort per playbook; loosen only if 0.85 yields none
        for thr in (0.85, 0.75, 0.65):
            r = s.build_cohorts(pid, thr, holdout_pct=0)  # copy quality only: keep the cohorts comparable
            if r["cohorts"]:
                picks.append(s.cohorts[r["top_cohorts"][0]["cohort_id"]])
                break

    def draft_and_judge(c):
        book = s.books[c.playbook]
        d = drafting.draft_one(c, book, crm=s.crm, learner=s.learner)
        sheet, _ = drafting.fact_sheet(c, book, s.crm)
        return {"case": c.id, "kind": "agent_draft", "angle": d["angle"],
                "history_top_angle": d["history_ranking"][0]["angle"] if d["history_ranking"] else None,
                "code_checks_passed": d["checks"]["passed"], "subject": d["subject"], "body": d["body"],
                **judge(sheet, d), "_sheet": sheet}

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(draft_and_judge, picks))

    # Negative controls: these must fail.
    first, other = results[0], next(r for r in results if r["case"].split("-")[0] != results[0]["case"].split("-")[0])
    results.append({"case": first["case"], "kind": "control_invented_facts", **INVENTED,
                    **judge(first["_sheet"], INVENTED)})
    wrong = {"subject": other["subject"], "body": other["body"]}
    results.append({"case": f"{first['case']} (email from {other['case']})", "kind": "control_wrong_cohort",
                    **wrong, **judge(first["_sheet"], wrong)})

    for r in results:
        r.pop("_sheet", None)
    (OUT / f"copy_quality{TAG}.json").write_text(json.dumps(results, indent=2))

    print(f"{'case':<46}{'kind':<24}" + "".join(f"{c[:8]:>9}" for c in CRITERIA) + "  result")
    for r in results:
        print(f"{r['case'][:45]:<46}{r['kind']:<24}" + "".join(f"{r[c]:>9}" for c in CRITERIA)
              + f"  {'PASS' if r['passed'] else 'FAIL'}")
    drafts = [r for r in results if r["kind"] == "agent_draft"]
    controls = [r for r in results if r["kind"].startswith("control")]
    print(f"\nagent drafts passing the judge: {sum(r['passed'] for r in drafts)}/{len(drafts)}   "
          f"negative controls caught: {sum(not r['passed'] for r in controls)}/{len(controls)}")
    followed = [r for r in drafts if r["history_top_angle"]]
    print(f"angle matched send history's top pick: {sum(r['angle'] == r['history_top_angle'] for r in followed)}"
          f"/{len(followed)}")
    for r in drafts:
        if not r["passed"]:
            print(f"  {r['case']}: " + "; ".join(r["issues"][:3]))


if __name__ == "__main__":
    main()
