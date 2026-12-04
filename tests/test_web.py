"""Web demo: sign-in with an emailed code, credits, spending cap, and the free views. Offline."""

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def web(tmp_path, monkeypatch):
    from microcohort.web import app as web
    monkeypatch.setattr(web, "store", web.Store(tmp_path / "demo.db"))
    sent = {}
    monkeypatch.setattr(web, "send_code", lambda email, code: sent.__setitem__(email, code))
    web.sent = sent
    return web


def signed_in(web, email="lead@example.com"):
    c = TestClient(web.app)
    assert c.post("/api/auth/start", json={"email": email}).status_code == 200
    r = c.post("/api/auth/verify", json={"email": email, "code": web.sent[email]})
    assert r.status_code == 200 and r.json()["credits_left"] == web.CREDITS
    return c


def test_free_views(web):
    c = TestClient(web.app)
    assert c.get("/").status_code == 200
    assert len(c.get("/api/overview").json()["playbooks"]) == 9
    r = c.get("/api/cohorts", params={"playbook": "renewal_at_risk", "min_size": 3, "max_size": 6}).json()
    assert r["cohorts"] and all(3 <= x["size"] <= 6 for x in r["cohorts"])
    assert r["in_cohorts"] + r["one_to_one"] == r["contacts"]
    assert c.get("/api/sample").json()["drafts"]
    assert c.get("/api/cohorts", params={"playbook": "advocacy", "min_size": 9, "max_size": 3}).status_code == 422


def test_sign_in_flow(web):
    c = TestClient(web.app)
    assert c.get("/api/me").status_code == 401
    assert c.post("/api/auth/start", json={"email": "not-an-email"}).status_code == 422
    c.post("/api/auth/start", json={"email": "Lead@Example.com"})
    wrong = "000000" if web.sent["lead@example.com"] != "000000" else "111111"
    assert c.post("/api/auth/verify", json={"email": "lead@example.com", "code": wrong}).status_code == 401
    assert c.post("/api/auth/verify", json={"email": "lead@example.com", "code": web.sent["lead@example.com"]}).status_code == 200
    assert c.get("/api/me").json()["email"] == "lead@example.com"
    c.post("/api/auth/logout")
    assert c.get("/api/me").status_code == 401


def test_code_is_single_use_and_rate_limited(web):
    c = signed_in(web)
    code = web.sent["lead@example.com"]
    assert TestClient(web.app).post("/api/auth/verify", json={"email": "lead@example.com", "code": code}).status_code == 401
    for _ in range(web.CODES_PER_HOUR - 1):
        assert c.post("/api/auth/start", json={"email": "lead@example.com"}).status_code == 200
    assert c.post("/api/auth/start", json={"email": "lead@example.com"}).status_code == 429


def test_chat_needs_sign_in_and_credits(web):
    assert TestClient(web.app).post("/api/chat", json={"message": "hi"}).status_code == 401
    c = signed_in(web)
    for _ in range(web.CREDITS):
        assert web.store.use_credit("lead@example.com")
    assert c.get("/api/me").json()["credits_left"] == 0
    r = c.post("/api/chat", json={"message": "Protect renewals"})
    assert r.status_code == 402 and "credits" in r.json()["detail"]


def test_daily_budget_pauses_chat(web):
    c = signed_in(web)
    web.store.charge(web.DAILY_BUDGET)
    r = c.post("/api/chat", json={"message": "Protect renewals"})
    assert r.status_code == 429 and "budget" in r.json()["detail"]
    assert c.get("/api/me").json()["credits_left"] == web.CREDITS  # no credit taken
