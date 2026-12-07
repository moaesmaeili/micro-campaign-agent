"""Playbook definitions (from YAML) and their qualification rules (in code).

The YAML holds the lifecycle reasoning in words; this module turns each rule
into a filter over the CRM so the numbers are exact and repeatable.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd
import yaml

from .config import PLAYBOOKS_FILE

DIRECTOR = 2  # seniority_rank of Director (IC=0, Manager=1, Director=2, VP=3, C-level=4)


@dataclass
class Playbook:
    id: str
    name: str
    goal: str
    metric: str
    qualify: str
    qualify_fields: list[str]
    similarity: list[str]
    send_as: str
    angles: list[str]
    guardrails: list[str]
    cooldown_days: int
    outcome: str = "Replies"
    outcome_unit: str = "person"
    outcome_base_rate: float = 0.03
    outcome_window_days: int = 30
    extra: dict = field(default_factory=dict)


def load_playbooks() -> dict[str, Playbook]:
    raw = yaml.safe_load(PLAYBOOKS_FILE.read_text())["playbooks"]
    return {p["id"]: Playbook(**{k: (v.strip() if isinstance(v, str) else v) for k, v in p.items()}) for p in raw}


# --------------------------------------------------------------------------- account rules

ACCOUNT_RULES = {
    "renewal_at_risk": lambda a: a["days_to_renewal"].between(60, 90)
        & ((a["days_since_login"] >= 21) | (a["tickets_90d"] >= 3)),
    "expansion_ready": lambda a: (a["seat_utilization"] >= 0.9) & (a["health_score"] >= 75)
        & ~a["has_open_expansion"],
    "champion_left": lambda a: a["champion_status"].isin(["bounced", "left"])
        & (a["champion_status_days"] <= 90),
    "silent_champion": lambda a: (a["champion_status"] == "active") & (a["health_score"] >= 60)
        & (a["champion_days_since_open"].isna() | (a["champion_days_since_open"] > 60)),
    "plan_limit": lambda a: a["plan_tier"].isin(["Starter", "Growth"]) & (a["usage_pct_of_limit"] >= 80),
    "onboarding_stall": lambda a: a["tenure_days"].between(30, 90)
        & ((a["key_features_adopted"] < 2) | (a["seat_utilization"] < 0.4)),
    "advocacy": lambda a: (a["tenure_days"] >= 730) & (a["health_score"] >= 85) & (a["nps_score"] >= 9),
    "lost_expansion_winback": lambda a: a["lost_expansion_days_ago"].between(90, 180)
        & a["lost_expansion_reason"].isin(["budget", "timing"]),
    "webinar_invite": lambda a: (a["key_features_adopted"] <= 3) & (a["health_score"] >= 50),
    # cross_department depends on contact departments, handled in qualify().
}


def _recipients(pid: str, p: pd.DataFrame) -> pd.DataFrame:
    """Who at a qualifying account gets the email. `p` holds active contacts only."""
    senior = p["seniority_rank"] >= DIRECTOR
    manager_up = p["seniority_rank"] >= 1
    champ, billing = p["is_champion"], p["is_billing_contact"]
    if pid == "renewal_at_risk":
        return p[champ | billing | senior]
    if pid == "expansion_ready":
        return p[senior | billing]
    if pid in ("silent_champion", "advocacy", "cross_department"):
        return p[champ]
    if pid == "plan_limit":
        return p[champ | senior]
    if pid == "onboarding_stall":
        return p[champ | manager_up]
    if pid == "webinar_invite":  # people who still read Acme's email
        return p[p["emails_opened_90d"] >= 1]
    if pid == "lost_expansion_winback":
        return p[senior]
    if pid == "champion_left":
        # The most senior reachable person replaces the champion.
        return (p.sort_values(["seniority_rank", "hs_object_id"], ascending=[False, True])
                 .groupby("associatedcompanyid").head(1))
    raise KeyError(pid)


def qualify(pid: str, accounts: pd.DataFrame, people: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (qualifying accounts, recipient contacts) for one playbook.
    `people` must already have role_family / seniority (see roles.apply)."""
    active = people[people["contact_status"] == "active"]
    if pid == "cross_department":
        known = active[active["role_family"] != "Unknown"]
        dept = known.groupby("associatedcompanyid")["role_family"].agg(["nunique", "size"])
        single = dept[(dept["nunique"] == 1) & (dept["size"] >= 2)].index
        mask = (accounts["numberofemployees"] >= 200) & accounts["hs_object_id"].isin(single)
    else:
        mask = ACCOUNT_RULES[pid](accounts)
    qualified = accounts[mask.fillna(False)]
    recipients = _recipients(pid, active[active["associatedcompanyid"].isin(qualified["hs_object_id"])])
    return qualified, recipients
