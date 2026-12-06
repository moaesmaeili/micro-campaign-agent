"""Score the agent's pipeline against the hidden answer key.

This is the ONLY code allowed to read data/ground_truth/. It runs the same
code path the agent uses (title map -> playbook rules -> cohorts), with no LLM
calls, and compares it with the truth.

Usage: uv run python scripts/evaluate.py [--min-similarity 0.85]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from microcohort import cohorts, roles
from microcohort.data import CRM
from microcohort.playbooks import load_playbooks, qualify

TRUTH = Path(__file__).resolve().parents[1] / "data" / "ground_truth"


def prf(found: set, truth: set) -> tuple[float, float]:
    hit = len(found & truth)
    return hit / max(1, len(truth)), hit / max(1, len(found))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-similarity", type=float, default=0.85)
    args = ap.parse_args()

    crm = CRM.load()
    people = roles.apply(crm.people)
    truth = json.loads((TRUTH / "playbook_truth.json").read_text())
    true_roles = pd.read_csv(TRUTH / "contact_roles.csv")

    # 1. Messy titles -> role and seniority
    m = people.merge(true_roles[["hs_object_id", "role_family", "seniority"]],
                     on="hs_object_id", suffixes=("", "_true"))
    titled = m[m["jobtitle"] != ""]
    print("TITLE NORMALIZATION (contacts with a title)")
    print(f"  department accuracy  {100 * (titled.role_family == titled.role_family_true).mean():5.1f}%")
    print(f"  seniority accuracy   {100 * (titled.seniority == titled.seniority_true).mean():5.1f}%")
    print(f"  blank titles         {(m.jobtitle == '').sum()} contacts (can't be classified)\n")

    # 2. Playbook targeting and cohort coverage
    print(f"PLAYBOOKS (min_similarity {args.min_similarity})")
    head = (f"{'playbook':<24}{'acct recall':>12}{'acct prec':>10}{'who recall':>11}{'who prec':>9}"
            f"{'cohorts':>9}{'in cohorts':>11}{'avg sim':>8}")
    print(head)
    print("-" * len(head))
    for pid, book in load_playbooks().items():
        acc, rec = qualify(pid, crm.accounts, people)
        if pid not in truth:  # added after the CRM was generated: no hidden answer key
            print(f"{pid:<24}{'(no answer key)':>42}")
            continue
        t = truth[pid]
        a_rec, a_prec = prf(set(acc["hs_object_id"]), set(t["account_ids"]))
        c_rec, c_prec = prf(set(rec["hs_object_id"]), set(t["contact_ids"]))
        built, _ = cohorts.build(pid, rec, book.similarity, args.min_similarity)
        covered = sum(len(c.members) for c in built)
        sim = sum(c.similarity for c in built) / max(1, len(built))
        print(f"{pid:<24}{a_rec:>11.0%} {a_prec:>9.0%} {c_rec:>10.0%} {c_prec:>8.0%}"
              f"{len(built):>9}{covered / max(1, len(rec)):>10.0%} {sim:>7.0%}")
    print("\nacct = qualifying accounts found; who = the right people to email at those accounts.")


if __name__ == "__main__":
    main()
