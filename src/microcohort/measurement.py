"""Holdout groups: how a lifecycle team proves a campaign caused the result.

Each playbook keeps back a random share of its qualifying ACCOUNTS. Whole accounts, so
two colleagues at one company are never split between "got the email" and "didn't".
Holdout people get no email from the playbook (and, through the contact lock, none from
later playbooks in the session either). After the measurement window, compare the
playbook's OUTCOME (renewed, opened an expansion deal, registered...) between the two
groups. Replies can't be compared: people who got no email can't reply to it.

The split is a hash of (playbook, account id), so it is random but repeatable: the same
account lands in the same group every time the plan is rebuilt.
"""

from __future__ import annotations

import hashlib
import math

import pandas as pd

DEFAULT_HOLDOUT_PCT = 10
Z_ALPHA, Z_POWER = 1.959964, 0.841621  # two-sided 5% significance, 80% power


def holdout_mask(account_ids: pd.Series, playbook_id: str, pct: float) -> pd.Series:
    """True for people whose account falls in the playbook's holdout."""
    if pct <= 0:
        return pd.Series(False, index=account_ids.index)
    draw = account_ids.map(lambda a: int(hashlib.sha256(f"{playbook_id}:{int(a)}".encode()).hexdigest()[:8], 16) / 0xFFFFFFFF)
    return draw < pct / 100


def min_detectable_lift(n_treated: int, n_holdout: int, base_rate: float) -> float | None:
    """Smallest absolute change in the outcome rate a two-proportion test can detect
    (5% significance, 80% power). Ignores clustering within accounts, which most
    accounts here don't have (1-2 recipients each), so read it as a floor."""
    if n_treated <= 0 or n_holdout <= 0:
        return None
    return (Z_ALPHA + Z_POWER) * math.sqrt(base_rate * (1 - base_rate) * (1 / n_treated + 1 / n_holdout))


def holdout_plan(book, treated: pd.DataFrame, holdout: pd.DataFrame, pct: float) -> dict:
    """What gets measured, on whom, for how long, and how big an effect it can see."""
    unit = "accounts" if book.outcome_unit == "account" else "people"
    count = (lambda d: int(d["associatedcompanyid"].nunique())) if unit == "accounts" else len
    n_t, n_h = count(treated), count(holdout)
    base = book.outcome_base_rate
    mde = min_detectable_lift(n_t, n_h, base)
    out = {
        "holdout_pct": pct,
        "outcome": book.outcome,
        "measured_per": unit,
        "window_days": book.outcome_window_days,
        "assumed_base_rate_pct": round(base * 100, 1),
        "treated": {"people": len(treated), "accounts": int(treated["associatedcompanyid"].nunique())},
        "holdout": {"people": len(holdout), "accounts": int(holdout["associatedcompanyid"].nunique())},
        "min_detectable_lift_pts": None if mde is None else round(mde * 100, 1),
    }
    if mde is not None:
        n_all = n_t + n_h
        best = min_detectable_lift(n_all // 2, n_all - n_all // 2, base)  # a 50/50 split: the most this audience allows
        out["min_detectable_lift_at_50pct_pts"] = round(best * 100, 1)
        pts = mde * 100
        if pts <= 3:
            verdict = "Sensitive enough to see a typical lifecycle effect of a few points."
        elif best * 100 <= 3:
            verdict = (f"Too coarse to see a typical effect of a few points. A bigger holdout helps: at 50% it "
                       f"would detect {best * 100:.1f} points.")
        else:
            verdict = (f"Too small to measure on its own: even a 50/50 split only detects {best * 100:.1f} points. "
                       "Keep the same holdout across several monthly sends and read the result once enough accounts "
                       "have been through it.")
        out["reading"] = (f"Detects a change of {pts:.1f} points or more in '{book.outcome}' "
                          f"(from an assumed {base * 100:.0f}%). {verdict}")
    else:
        out["reading"] = "No holdout, so this campaign's effect can't be measured."
    return out


def plan_markdown(book, plan: dict) -> list[str]:
    """The measurement section of a campaign plan, for one playbook."""
    t, h = plan["treated"], plan["holdout"]
    lines = [f"### {book.name}", "",
             f"- **Outcome:** {plan['outcome']} (per {plan['measured_per'][:-1]}), measured {plan['window_days']} days after the send",
             f"- **Gets the email:** {t['people']} people at {t['accounts']} accounts",
             f"- **Holdout ({plan['holdout_pct']:g}% of accounts, no email):** {h['people']} people at {h['accounts']} accounts"]
    if plan["min_detectable_lift_pts"] is not None:
        lines.append(f"- **Smallest effect it can detect:** {plan['min_detectable_lift_pts']} points, "
                     f"from an assumed base rate of {plan['assumed_base_rate_pct']}% (edit it to your own history)")
    lines += [f"- **Read it:** {plan['reading']}",
              "- **Decision rule:** scale the playbook when the emailed group's rate beats the holdout's by more than "
              "the smallest detectable effect. A smaller gap is not evidence either way; a gap in the wrong "
              "direction means change the angle or the audience.", ""]
    return lines
