"""Split a playbook's recipients into small cohorts of near-identical people.

Cohort size is a setting (default 5-10, see config.py); the idea is many
small lists, not a fixed number.

Algorithm (deterministic, explainable):
1. Group by ALL of the playbook's similarity features (exact match).
2. Groups of at least min_size are split into balanced chunks of at most max_size.
3. People left over are regrouped on one feature fewer, dropping the
   lowest-priority feature first, and so on.
4. A chunk is accepted only if its similarity score >= min_similarity.
   Anyone who never fits a tight cohort goes to a 1:1 list for the CSM,
   rather than being forced into an email that doesn't fit them.

Similarity = weighted share of members who match the cohort's most common
value on each similarity feature (top-priority feature weighs most).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import pandas as pd

from .config import COHORT_MAX, COHORT_MIN


@dataclass
class Cohort:
    id: str
    playbook: str
    members: pd.DataFrame
    shared: dict          # feature -> value shared by the cohort (mode)
    similarity: float
    exact_features: list[str]

    @property
    def arr(self) -> int:
        return int(self.members.drop_duplicates("associatedcompanyid")["arr"].sum())

    def summary(self) -> dict:
        m = self.members
        return {
            "cohort_id": self.id,
            "size": len(m),
            "accounts": int(m["associatedcompanyid"].nunique()),
            "similarity_pct": round(self.similarity * 100, 1),
            "shared_traits": self.shared,
            "matched_exactly_on": self.exact_features,
            "arr_at_stake": self.arr,
        }


def weights(features: list[str]) -> list[float]:
    n = len(features)
    return [n - i for i in range(n)]  # e.g. 4,3,2,1


def similarity(members: pd.DataFrame, features: list[str]) -> tuple[float, dict]:
    w = weights(features)
    score, shared = 0.0, {}
    for f, wi in zip(features, w):
        counts = members[f].astype(str).value_counts()
        shared[f] = counts.index[0]
        score += wi * counts.iloc[0] / len(members)
    return score / sum(w), shared


def _chunks(group: pd.DataFrame, sort_by: list[str], max_size: int) -> list[pd.DataFrame]:
    """Balanced chunks of size <= max_size, ordering so neighbours are alike."""
    g = group.sort_values(sort_by + ["arr"], ascending=[True] * len(sort_by) + [False]) if sort_by else group
    n = math.ceil(len(g) / max_size)
    size = math.ceil(len(g) / n)
    return [g.iloc[i:i + size] for i in range(0, len(g), size)]


def build(playbook_id: str, recipients: pd.DataFrame, features: list[str],
          min_similarity: float, min_size: int = COHORT_MIN,
          max_size: int = COHORT_MAX) -> tuple[list[Cohort], pd.DataFrame]:
    if not 2 <= min_size <= max_size:
        raise ValueError(f"Need 2 <= min_size <= max_size, got {min_size}-{max_size}.")
    people = recipients.copy()
    for f in features:
        people[f] = people[f].astype(str)
    remaining = people
    cohorts: list[Cohort] = []

    for k in range(len(features), 0, -1):
        keys, rest = features[:k], features[k:]
        taken = []
        for _, group in remaining.groupby(keys, sort=True):
            if len(group) < min_size:
                continue
            for chunk in _chunks(group, rest, max_size):
                if len(chunk) < min_size:
                    continue
                score, shared = similarity(chunk, features)
                if score >= min_similarity:
                    cohorts.append(Cohort("", playbook_id, chunk, shared, score, keys))
                    taken.append(chunk.index)
        if taken:
            remaining = remaining.drop(pd.Index([]).append(taken))

    # Biggest revenue first, then number them.
    cohorts.sort(key=lambda c: (-c.arr, -c.similarity))
    for i, c in enumerate(cohorts, 1):
        c.id = f"{playbook_id}-{i:02d}"
    return cohorts, remaining
