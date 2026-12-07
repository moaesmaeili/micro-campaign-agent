"""Simulate twelve months of micro-campaigns and compare learning strategies.

The "world" (who replies to what) comes from the hidden reply model in
data/ground_truth/response_model.json, so this script may read ground truth.
The learners never see it: they only see sends and replies.

Strategies compared, each choosing one angle per cohort per month:
  random        no learning: pick any allowed angle (most teams today)
  per_campaign  learn per cohort only (each cohort's own ~10-person history)
  per_trait     learn per trait across all cohorts (this project's approach)
  oracle        knows the true reply model: the ceiling

Usage: uv run python scripts/simulate_learning.py
Writes eval/results/learning_*.csv and data/cache/angle_insights.json
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

from microcohort.agent import Session
from microcohort.config import CACHE_DIR
from microcohort.learning import TRAITS, AngleLearner

ROOT = Path(__file__).resolve().parents[1]
TRUTH = ROOT / "data" / "ground_truth"
OUT = ROOT / "eval" / "results"
ROUNDS, SEEDS = 12, 30
BUILD_ORDER = ["champion_left", "renewal_at_risk", "expansion_ready", "plan_limit", "lost_expansion_winback",
               "onboarding_stall", "silent_champion", "advocacy", "cross_department"]


class World:
    """True reply probabilities, from the hidden model."""

    def __init__(self):
        self.model = json.loads((TRUTH / "response_model.json").read_text())
        self.roles = pd.read_csv(TRUTH / "contact_roles.csv").set_index("hs_object_id")

    def probs(self, cohort, angle: str, send_as: str) -> np.ndarray:
        m = cohort.members
        true_role = self.roles.loc[m["hs_object_id"], "role_family"].to_numpy()
        true_sen = self.roles.loc[m["hs_object_id"], "seniority"].to_numpy()
        band = m["employee_band"].astype(str).to_numpy()
        p = np.full(len(m), self.model["base_reply_rate"])
        for aff in self.model["affinities"]:
            if aff["angle"] != angle:
                continue
            hit = np.ones(len(m), bool)
            for k, v in aff["when"].items():
                hit &= {"role_family": true_role, "seniority": true_sen, "employee_band": band}[k] == v
            p = np.where(hit, p * aff["multiplier"], p)
        mods = self.model["modifiers"]
        if send_as == "csm":
            p = np.where(m["open_tickets"].to_numpy() > 0, p * mods["sent_by_csm_and_account_has_open_tickets"], p)
        # An email written for the cohort's role lands worse on someone in a different role.
        p = np.where(true_role != cohort.shared["role_family"], p * mods["contact_does_not_fit_cohort"], p)
        return np.clip(p, 0, 1)


def build_cohorts(min_similarity: float):
    s = Session()
    for pid in BUILD_ORDER:
        s.build_cohorts(pid, min_similarity, holdout_pct=0)  # the simulation emails everyone
    cohorts = list(s.cohorts.values())
    for c in cohorts:  # traits the learner can see (agent-inferred, not true)
        c.traits = {t: c.members[t].astype(str).mode().iat[0] for t in TRAITS}
    return s, cohorts


def precompute(session, cohorts, world) -> list[tuple[dict, set]]:
    """True reply probabilities per cohort and angle, and the set of best angles (ties included)."""
    out = []
    for c in cohorts:
        book = session.books[c.playbook]
        p = {a: world.probs(c, a, book.send_as) for a in book.angles}
        top = max(v.sum() for v in p.values())
        out.append((p, {a for a, v in p.items() if v.sum() >= top - 1e-9}))
    return out


def run(session, cohorts, world, policy: str, seed: int, learner: AngleLearner | None = None,
        truth=None, prior_strength: float = 200):
    rng = np.random.default_rng(seed)
    learner = learner or AngleLearner(prior_strength)
    truth = truth or precompute(session, cohorts, world)
    per_campaign = defaultdict(lambda: [0.03 * 20, 0.97 * 20])  # (cohort, angle) -> Beta(a, b)
    rows = []
    for month in range(1, ROUNDS + 1):
        sends = replies = oracle_hits = 0
        for c, (true_p, best_set) in zip(cohorts, truth):
            angles = session.books[c.playbook].angles
            best = next(iter(best_set))
            if policy == "random":
                angle = angles[rng.integers(len(angles))]
            elif policy == "oracle":
                angle = best
            elif policy == "per_campaign":
                angle = max(angles, key=lambda a: rng.beta(*per_campaign[(c.id, a)]))
            else:
                angle = learner.choose(c.traits, angles, rng)
            replied = rng.random(len(c.members)) < true_p[angle]
            learner.update(c.members, angle, replied)
            ab = per_campaign[(c.id, angle)]
            ab[0] += replied.sum()
            ab[1] += len(replied) - replied.sum()
            sends += len(replied)
            replies += int(replied.sum())
            oracle_hits += angle in best_set
        rows.append({"policy": policy, "seed": seed, "month": month, "sends": sends, "replies": replies,
                     "reply_rate": replies / sends, "best_angle_pct": oracle_hits / len(cohorts)})
    return rows, learner


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    world = World()
    session, cohorts = build_cohorts(0.75)
    print(f"{len(cohorts)} cohorts, {sum(len(c.members) for c in cohorts)} people, {ROUNDS} months x {SEEDS} runs\n")

    truth = precompute(session, cohorts, world)
    rows = []
    for policy in ["random", "per_campaign", "per_trait", "oracle"]:
        for seed in range(SEEDS):
            r, _ = run(session, cohorts, world, policy, seed, truth=truth)
            rows += r
    df = pd.DataFrame(rows)
    df.to_csv(OUT / "learning_runs.csv", index=False)
    curve = df.groupby(["policy", "month"])[["reply_rate", "best_angle_pct"]].mean().reset_index()
    curve.to_csv(OUT / "learning_curve.csv", index=False)

    print("REPLY RATE BY MONTH (mean of runs)")
    print(curve.pivot(index="month", columns="policy", values="reply_rate")
          [["random", "per_campaign", "per_trait", "oracle"]].map(lambda x: f"{x:.2%}").to_string())
    print("\nSHARE OF COHORTS GETTING THEIR BEST ANGLE")
    print(curve.pivot(index="month", columns="policy", values="best_angle_pct")
          [["random", "per_campaign", "per_trait", "oracle"]].map(lambda x: f"{x:.0%}").to_string())
    total = df.groupby("policy")["replies"].sum() / SEEDS
    print(f"\nREPLIES OVER {ROUNDS} MONTHS (mean per run): " +
          ", ".join(f"{p} {total[p]:.0f}" for p in ["random", "per_campaign", "per_trait", "oracle"]))
    gap = total["oracle"] - total["random"]
    for p in ["per_campaign", "per_trait"]:
        print(f"  {p}: captures {100 * (total[p] - total['random']) / gap:.0f}% of the achievable uplift")

    print("\nSENSITIVITY: per_trait prior strength (pseudo-sends before a pattern is trusted)")
    for k in (30, 100, 200, 400):
        rr = [x for seed in range(SEEDS) for x in run(session, cohorts, world, "per_trait", seed,
                                                      truth=truth, prior_strength=k)[0]]
        t = sum(x["replies"] for x in rr) / SEEDS
        print(f"  {k:>4}: {t:.0f} replies, {100 * (t - total['random']) / gap:.0f}% of uplift")

    # Does tightness pay? Same learner, cohorts built at different thresholds.
    print("\nCOHORT TIGHTNESS (per_trait policy, mean of 10 runs)")
    tight = []
    for thr in (0.65, 0.75, 0.85, 0.95):
        s2, cs = build_cohorts(thr)
        tr = precompute(s2, cs, world)
        r = pd.DataFrame([x for seed in range(10) for x in run(s2, cs, world, "per_trait", seed, truth=tr)[0]])
        tight.append({"min_similarity": thr, "cohorts": len(cs), "people_reached": sum(len(c.members) for c in cs),
                      "reply_rate": r["replies"].sum() / r["sends"].sum(),
                      "replies_per_month": r["replies"].sum() / 10 / ROUNDS})
    tdf = pd.DataFrame(tight)
    tdf.to_csv(OUT / "learning_tightness.csv", index=False)
    print(tdf.to_string(index=False, formatters={"reply_rate": "{:.2%}".format, "replies_per_month": "{:.1f}".format}))

    # Train one "send history" for the agent to use, and check what it learned.
    _, learner = run(session, cohorts, world, "per_trait", seed=0, truth=truth)
    learner.save(CACHE_DIR / "angle_insights.json")
    key = {"role_family": "role_family", "seniority": "seniority"}
    print("\nPLANTED PREFERENCES vs WHAT THE LEARNER FOUND (one 12-month history)")
    allowed = {a for b in session.books.values() for a in b.angles}
    for aff in world.model["affinities"]:
        t, v = next((k, val) for k, val in aff["when"].items() if k in key)
        n, r = learner.trait[(t, v, aff["angle"])]
        lift = learner.lift(t, v, aff["angle"])
        target = aff["multiplier"]
        found = (lift >= 1.3) if target > 1 else (lift <= 0.85)
        status = "found" if found else ("not enough data" if n < 50 else "missed")
        print(f"  {t}={v:<10} x {aff['angle']:<17} true {target:>3}x  learned {lift:4.2f}x  "
              f"({r:>3}/{n:>4} sends)  {status}")


if __name__ == "__main__":
    main()
