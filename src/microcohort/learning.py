"""Learn which message angle works for which kind of person.

The core idea of micro-campaigns: a cohort of 10 people is far too small to
learn from on its own (one reply moves the rate by 10 points). So we learn at
the level of TRAITS shared across hundreds of cohorts instead: every send to a
VP of Finance updates "Finance x roi_framing", whatever cohort it was in.

Model (deliberately simple and explainable):
    expected reply rate(person, angle) = base_rate(angle) * product of lift(trait, angle)
where each lift is shrunk toward 1.0 until there is enough evidence. Angles are
chosen by Thompson sampling, so the system keeps testing angles it is unsure about.
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

TRAITS = ["role_family", "seniority", "employee_band"]
PRIOR_RATE = 0.03      # what a lifecycle team expects before any data
PRIOR_STRENGTH = 200   # pseudo-sends behind each estimate: shrinks noisy lifts toward 1.0


class AngleLearner:
    def __init__(self, prior_strength: float = PRIOR_STRENGTH):
        self.prior_strength = prior_strength
        self.angle = defaultdict(lambda: [0, 0])  # angle -> [sends, replies]
        self.trait = defaultdict(lambda: [0, 0])  # (trait, value, angle) -> [sends, replies]

    # ------------------------------------------------------------------ data in
    def update(self, members: pd.DataFrame, angle: str, replied: np.ndarray) -> None:
        self.angle[angle][0] += len(members)
        self.angle[angle][1] += int(replied.sum())
        for t in TRAITS:
            for value, r in zip(members[t].astype(str), replied):
                s = self.trait[(t, value, angle)]
                s[0] += 1
                s[1] += int(r)

    # ------------------------------------------------------------------ estimates
    def _beta(self, n: int, r: int, prior: float, k: float) -> tuple[float, float]:
        return prior * k + r, (1 - prior) * k + n - r

    def base_rate(self, angle: str, rng: np.random.Generator | None = None) -> float:
        n, r = self.angle[angle]
        a, b = self._beta(n, r, PRIOR_RATE, 20)
        return rng.beta(a, b) if rng is not None else a / (a + b)

    def lift(self, trait: str, value: str, angle: str, rng: np.random.Generator | None = None) -> float:
        n, r = self.trait[(trait, str(value), angle)]
        g = self.base_rate(angle)
        a, b = self._beta(n, r, g, self.prior_strength)
        theta = rng.beta(a, b) if rng is not None else a / (a + b)
        return theta / g

    def expected_rate(self, traits: dict, angle: str, rng: np.random.Generator | None = None) -> float:
        rate = self.base_rate(angle, rng)
        for t in TRAITS:
            rate *= self.lift(t, traits[t], angle, rng)
        return rate

    def choose(self, traits: dict, angles: list[str], rng: np.random.Generator) -> str:
        """Thompson sampling: pick the angle with the best *sampled* expected rate."""
        return max(angles, key=lambda a: self.expected_rate(traits, a, rng))

    def recommend(self, traits: dict, angles: list[str]) -> list[dict]:
        """Ranked angles for a cohort, with the evidence behind each."""
        out = []
        for a in angles:
            drivers = []
            for t in TRAITS:
                n, r = self.trait[(t, str(traits[t]), a)]
                lift = self.lift(t, traits[t], a)
                if n >= 30 and abs(np.log(lift)) > np.log(1.25):
                    drivers.append(f"{t}={traits[t]}: {lift:.1f}x ({r} replies / {n} sends)")
            out.append({"angle": a, "expected_reply_rate": round(self.expected_rate(traits, a), 4),
                        "sends_with_angle": self.angle[a][0], "drivers": drivers})
        return sorted(out, key=lambda r: -r["expected_reply_rate"])

    def insights(self, min_sends: int = 50, min_lift: float = 1.4) -> list[dict]:
        rows = []
        for (t, v, a), (n, r) in self.trait.items():
            if n < min_sends:
                continue
            lift = self.lift(t, v, a)
            if lift >= min_lift or lift <= 1 / min_lift:
                rows.append({"trait": t, "value": v, "angle": a, "lift": round(lift, 2),
                             "sends": n, "replies": r})
        return sorted(rows, key=lambda r: -abs(np.log(r["lift"])))

    # ------------------------------------------------------------------ persistence
    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "angle": {a: v for a, v in self.angle.items()},
            "trait": [[t, v, a, *s] for (t, v, a), s in self.trait.items()],
        }))

    @classmethod
    def load(cls, path: Path) -> "AngleLearner | None":
        if not path.exists():
            return None
        raw = json.loads(path.read_text())
        learner = cls()
        for a, v in raw["angle"].items():
            learner.angle[a] = v
        for t, v, a, n, r in raw["trait"]:
            learner.trait[(t, v, a)] = [n, r]
        return learner


class PickStats:
    """What people chose when shown several versions of an email for one cohort.

    A different signal from the send history: replies say what customers answer, picks say
    what a lifecycle person would send to people like these. Counted per trait, like the
    learner above, so a pick for "Finance Directors" also informs the next Finance cohort.
    Each pick counts the chosen angle once and every angle shown once.
    """

    MIN_SHOWN = 3  # below this, a trait's picks are too few to mention

    def __init__(self, rows: list[tuple[dict, str, list[str]]] = ()):
        self.shown = defaultdict(int)   # (trait, value, angle) -> times shown
        self.picked = defaultdict(int)  # (trait, value, angle) -> times picked
        self.total = 0
        for traits, chosen, shown in rows:
            self.add(traits, chosen, shown)

    def add(self, traits: dict, chosen: str, shown: list[str]) -> None:
        self.total += 1
        for t in TRAITS:
            v = str(traits.get(t))
            for a in set(shown):
                self.shown[(t, v, a)] += 1
            self.picked[(t, v, chosen)] += 1

    def for_cohort(self, traits: dict, angles: list[str]) -> list[dict]:
        """Per angle: how often people picked it for people sharing these traits."""
        out = []
        for a in angles:
            evidence = []
            for t in TRAITS:
                v = str(traits.get(t))
                n, k = self.shown[(t, v, a)], self.picked[(t, v, a)]
                if n >= self.MIN_SHOWN:
                    evidence.append({"trait": t, "value": v, "picked": k, "shown": n})
            picked, shown = sum(e["picked"] for e in evidence), sum(e["shown"] for e in evidence)
            out.append({"angle": a, "picked": picked, "shown": shown,
                        "pick_share": round(picked / shown, 2) if shown else None,
                        "drivers": [f"{e['trait']}={e['value']}: picked {e['picked']} of {e['shown']} times shown"
                                    for e in evidence]})
        return sorted(out, key=lambda r: -(r["pick_share"] or 0))
