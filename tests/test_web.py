"""Web demo: the free views work offline, and the spending limits refuse live chat."""

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def client(tmp_path_factory, monkeypatch_module):
    from microcohort.web import app as web
    monkeypatch_module.setattr(web, "SPEND_FILE", tmp_path_factory.mktemp("web") / "spend.json")
    return TestClient(web.app), web


@pytest.fixture(scope="module")
def monkeypatch_module():
    mp = pytest.MonkeyPatch()
    yield mp
    mp.undo()


def test_page_and_free_views(client):
    c, _ = client
    assert c.get("/").status_code == 200
    ov = c.get("/api/overview").json()
    assert len(ov["playbooks"]) == 9
    r = c.get("/api/cohorts", params={"playbook": "renewal_at_risk", "min_size": 3, "max_size": 6}).json()
    assert r["cohorts"] and all(3 <= x["size"] <= 6 for x in r["cohorts"])
    assert r["in_cohorts"] + r["one_to_one"] == r["contacts"]
    assert c.get("/api/sample").json()["drafts"]


def test_bad_settings_rejected(client):
    c, _ = client
    assert c.get("/api/cohorts", params={"playbook": "nope"}).status_code == 404
    assert c.get("/api/cohorts", params={"playbook": "advocacy", "min_size": 9, "max_size": 3}).status_code == 422


def test_daily_budget_blocks_live_chat(client):
    c, web = client
    web.ledger.spent = web.DAILY_BUDGET  # pretend today's budget is used up
    r = c.post("/api/chat", json={"message": "Protect renewals"})
    assert r.status_code == 429 and "budget" in r.json()["detail"]
    web.ledger.spent = 0.0


def test_per_ip_session_cap(client, monkeypatch):
    c, web = client
    monkeypatch.setattr(web, "MAX_SESSIONS_PER_IP", 0)
    r = c.post("/api/chat", json={"message": "Protect renewals"})
    assert r.status_code == 429 and "sessions" in r.json()["detail"]
