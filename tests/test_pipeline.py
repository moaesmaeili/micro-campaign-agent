"""Offline tests for the code half of the agent: data, roles, playbooks,
cohorts, drafting checks and the learner. The LLM half is covered by the
eval scripts in scripts/, which need an API key."""

import numpy as np
import pandas as pd
import pytest

from microcohort import cohorts, drafting
from microcohort.learning import AngleLearner
from microcohort.playbooks import qualify


def test_crm_loads(session):
    assert len(session.crm.accounts) == 5000
    assert len(session.people) > 18000
    assert {"arr", "days_to_renewal", "seat_utilization", "usage_trend_pct", "top_feature",
            "last_csm_note", "recent_ticket_subjects"} <= set(session.crm.accounts.columns)
    assert session.people["nps_comment"].notna().sum() > 3000


def test_planted_situations_show_in_usage(session):
    """Inactive renewals should mostly be declining; expansion-ready accounts mostly growing."""
    a = session.crm.accounts
    inactive_renewal = a[(a["renewal_window"] == "60-90d") & (a["days_since_login"] >= 21)]
    assert (inactive_renewal["usage_trend"] == "declining").mean() > 0.7
    expansion = a[(a["seat_utilization"] >= 0.9) & (a["health_score"] >= 75)]
    assert (expansion["usage_trend"] == "growing").mean() > 0.5


def test_titles_are_classified_from_cache(session):
    known = session.people["jobtitle"].fillna("").str.len() > 0
    assert (session.people.loc[known, "role_family"] != "Unknown").mean() > 0.95


@pytest.mark.parametrize("pid", ["renewal_at_risk", "expansion_ready", "plan_limit", "onboarding_stall", "webinar_invite"])
def test_every_playbook_qualifies_someone(session, pid):
    accounts, recipients = qualify(pid, session.crm.accounts, session.people)
    assert len(accounts) > 0 and len(recipients) > 0
    assert set(recipients["associatedcompanyid"]) <= set(accounts["hs_object_id"])


@pytest.mark.parametrize("min_size,max_size", [(5, 10), (3, 6), (8, 25)])
def test_cohort_size_and_similarity_respect_settings(session, min_size, max_size):
    book = session.books["renewal_at_risk"]
    _, rec = qualify(book.id, session.crm.accounts, session.people)
    built, left = cohorts.build(book.id, rec, book.similarity, 0.85, min_size, max_size)
    assert built
    for c in built:
        assert min_size <= len(c.members) <= max_size
        assert c.similarity >= 0.85
    in_cohorts = sum(len(c.members) for c in built)
    assert in_cohorts + len(left) == len(rec)  # nobody lost, nobody counted twice


def test_bad_size_settings_are_rejected(session):
    book = session.books["renewal_at_risk"]
    _, rec = qualify(book.id, session.crm.accounts, session.people)
    with pytest.raises(ValueError):
        cohorts.build(book.id, rec, book.similarity, 0.85, 10, 5)


def test_playbooks_do_not_share_contacts(session):
    s = session
    a = s.build_cohorts("renewal_at_risk", 0.85)
    b = s.build_cohorts("champion_left", 0.85)
    ids = lambda pid: {i for c in s.cohorts.values() if c.playbook == pid for i in c.members["hs_object_id"]}
    assert a["cohorts"] and not ids("renewal_at_risk") & ids("champion_left")


def test_webinar_cohorts_share_a_topic_and_read_email(session):
    session.build_cohorts("webinar_invite", 0.85)
    built = [c for c in session.cohorts.values() if c.playbook == "webinar_invite"]
    assert built
    for c in built[:20]:
        assert (c.members["emails_opened_90d"] >= 1).all()
        assert c.shared["webinar_topic"] in set(c.members["webinar_topic"])
    sheet, _ = drafting.fact_sheet(built[0], session.books["webinar_invite"], session.crm)
    assert "Webinar topic for this cohort" in sheet and "[registration link]" in sheet


def test_agent_has_a_no_fit_rule():
    from microcohort.agent import system_prompt
    for flow in (True, False):
        assert "When no playbook fits the goal" in system_prompt(flow)


def test_holdout_is_whole_accounts_and_gets_no_email(session):
    from microcohort.measurement import holdout_mask
    r = session.build_cohorts("expansion_ready", 0.85, holdout_pct=20)
    held = session.holdouts["expansion_ready"]
    mine = [c for c in session.cohorts.values() if c.playbook == "expansion_ready"]
    emailed = {i for c in session.cohorts.values() for i in c.members["hs_object_id"]}
    assert len(held) and not set(held["hs_object_id"]) & emailed  # no playbook emails a held-back person
    assert not set(held["associatedcompanyid"]) & {a for c in mine for a in c.members["associatedcompanyid"]}
    m = r["measurement"]
    assert m["holdout"]["people"] == len(held) and m["min_detectable_lift_pts"] > 0
    # Repeatable: the same accounts land in the holdout every time.
    ids = pd.Series([101, 202, 303, 404])
    assert holdout_mask(ids, "x", 50).tolist() == holdout_mask(ids, "x", 50).tolist()
    assert not holdout_mask(ids, "x", 0).any()


def test_pick_stats_learn_per_trait():
    from microcohort.learning import PickStats
    traits = {"role_family": "Finance", "seniority": "VP", "employee_band": "200-499"}
    stats = PickStats([(traits, "roi_framing", ["roi_framing", "peer_proof", "value_recap"])] * 4)
    top = stats.for_cohort({**traits, "seniority": "IC"}, ["peer_proof", "roi_framing"])[0]
    assert top["angle"] == "roi_framing" and top["picked"] == 8 and top["shown"] == 8  # Finance + band, not IC


def _top_cohort(session, pid="expansion_ready"):
    session.build_cohorts(pid, 0.85)
    return next(c for c in session.cohorts.values() if c.playbook == pid)


def test_check_passes_grounded_copy(session):
    c = _top_cohort(session)
    sheet, _ = drafting.fact_sheet(c, session.books[c.playbook], session.crm)
    draft = {"subject": "Seats at {{company}}", "body": "Hi {{first_name}}, seats in use: {{seats_active}}."}
    assert drafting.check(draft, sheet, c.members)["passed"]


def test_check_flags_invented_numbers_and_unknown_tags(session):
    c = _top_cohort(session)
    sheet, _ = drafting.fact_sheet(c, session.books[c.playbook], session.crm)
    draft = {"subject": "Quick one", "body": "Hi {{nickname}}, teams like yours see 9137% faster reports."}
    result = drafting.check(draft, sheet, c.members)
    assert not result["passed"]
    assert result["unknown_merge_tags"] == ["nickname"]
    assert "9137" in result["unverified_numbers"]


def test_render_fills_merge_tags(session):
    c = _top_cohort(session)
    first = c.members.iloc[0]
    text = drafting.render({"subject": "{{company}}", "body": "Hi {{first_name}}"}, first)
    assert first["firstname"] in text and "{{" not in text


def test_learner_finds_a_planted_preference():
    rng = np.random.default_rng(0)
    learner = AngleLearner()
    roles = np.array(["Finance", "Operations"] * 5)
    members = pd.DataFrame({"role_family": roles, "seniority": "Manager", "employee_band": "200-499"})
    for _ in range(300):  # Finance replies 4x more to roi_framing
        for angle in ("roi_framing", "peer_proof"):
            p = np.where((roles == "Finance") & (angle == "roi_framing"), 0.12, 0.03)
            learner.update(members, angle, rng.random(len(members)) < p)
    assert learner.lift("role_family", "Finance", "roi_framing") > 1.5
    assert learner.recommend({"role_family": "Finance", "seniority": "Manager", "employee_band": "200-499"},
                             ["peer_proof", "roi_framing"])[0]["angle"] == "roi_framing"
