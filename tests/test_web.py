"""Web demo: sign-in with an emailed code, credits, spending cap, and the free views. Offline."""

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def web(tmp_path, monkeypatch):
    from microcohort.web import app as web
    monkeypatch.setattr(web, "store", web.Store(tmp_path / "demo.db"))
    web.real_send_code = web.send_code
    sent = {}
    monkeypatch.setattr(web, "send_code", lambda email, code: sent.__setitem__(email, code))
    web.sent = sent
    return web


def signed_in(web, email="lead@example.com"):
    c = TestClient(web.app)
    assert c.post("/api/auth/start", json={"email": email}).status_code == 200
    r = c.post("/api/auth/verify", json={"email": email, "code": web.sent[email]})
    assert r.status_code == 200 and r.json()["credits_left"] == web.CREDITS
    c.headers["Authorization"] = "Bearer " + r.json()["token"]
    return c


def test_free_views(web):
    c = TestClient(web.app)
    assert c.get("/").status_code == 200
    assert len(c.get("/api/overview").json()["playbooks"]) == 10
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
    r = c.post("/api/auth/verify", json={"email": "lead@example.com", "code": web.sent["lead@example.com"]})
    assert r.status_code == 200
    assert c.get("/api/me").status_code == 401  # no token, no session: sign-in is a bearer token
    c.headers["Authorization"] = "Bearer " + r.json()["token"]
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


def fake_chat(web, c):
    """A conversation that already has drafts with three versions, without calling Claude."""
    token = c.headers["Authorization"][7:]
    chat = web.Chat()
    s = chat.session
    s.build_cohorts("renewal_at_risk", 0.85)
    cid = next(iter(s.cohorts))
    opt = lambda a: {"angle": a, "angle_rationale": "why", "subject": f"{a}: {{{{company}}}}",
                     "body": "Hi {{first_name}},\n\nShort note.", "facts_used": [], "preview_first_recipient": "p",
                     "checks": {"passed": True, "unverified_numbers": [], "unknown_merge_tags": [], "word_count": 4}}
    options = [opt("a"), opt("b"), opt("c")]
    s.drafts[cid] = {"cohort_id": cid, **options[0], "options": options, "chosen": None,
                     "recipients": s.cohorts[cid].members["email"].tolist()}
    chat.goal = "Protect renewals"
    web.chats[token] = chat
    return cid, s


def test_pick_a_version_then_download(web, tmp_path, monkeypatch):
    monkeypatch.setattr(web, "EXPORTS", tmp_path / "exports")
    c = signed_in(web)
    cid, s = fake_chat(web, c)
    assert c.post("/api/export").status_code == 422  # nothing picked yet
    assert c.post("/api/drafts/choose", json={"cohort_id": cid, "option": 5}).status_code == 422
    r = c.post("/api/drafts/choose", json={"cohort_id": cid, "option": 2}).json()
    assert r["chosen"] == 2 and len(r["options"]) == 3 and s.drafts[cid]["angle"] == "c"
    files = c.post("/api/export").json()["files"]
    plan = TestClient(web.app).get(files["plan"])  # download links need no sign-in
    assert plan.status_code == 200 and cid in plan.text and "Protect renewals" in plan.text
    import csv, io
    rows = list(csv.DictReader(io.StringIO(TestClient(web.app).get(files["recipients"]).text)))
    member = s.cohorts[cid].members.iloc[0]
    assert len(rows) == len(s.cohorts[cid].members)
    assert rows[0]["email"] == member["email"] and rows[0]["subject"] == f"c: {member['company']}"
    assert rows[0]["body"].startswith(f"Hi {member['firstname']},") and "{{" not in rows[0]["body"]
    assert TestClient(web.app).get("/api/exports/../demo.db").status_code == 404
    assert "How we'll know it worked" in plan.text
    held = list(csv.DictReader(io.StringIO(TestClient(web.app).get(files["holdout"]).text)))
    assert held and not {h["email"] for h in held} & {r["email"] for r in rows}  # held back = not emailed

    # The pick is remembered and shown on the next cohort like this one.
    stats = web.store.pick_stats()
    assert stats.total == 1
    c.post("/api/drafts/choose", json={"cohort_id": cid, "option": 1})  # changing your mind replaces it
    stats = web.store.pick_stats()
    assert stats.total == 1
    traits = __import__("microcohort.drafting", fromlist=["x"]).cohort_traits(s.cohorts[cid])
    prefs = {p["angle"]: p for p in stats.for_cohort(traits, ["a", "b", "c"])}
    assert prefs["b"]["picked"] == 0 and prefs["b"]["shown"] == 0  # one pick is below the evidence bar


def test_old_files_are_swept(web, tmp_path, monkeypatch):
    import os, time
    monkeypatch.setattr(web, "EXPORTS", tmp_path / "exports")
    monkeypatch.setattr(web, "SESSIONS", tmp_path / "sessions")
    old, new = web.EXPORTS / "old", web.SESSIONS / "new"
    for d in (old, new):
        d.mkdir(parents=True)
        (d / "f.txt").write_text("x")
    past = time.time() - web.FILE_TTL_S - 60
    os.utime(old, (past, past))
    assert web.sweep() == 1
    assert not old.exists() and new.exists()


def test_brevo_sends_the_code(web, monkeypatch):
    sent = {}

    class Resp:
        def read(self): return b"{}"

    def fake_urlopen(req, timeout):
        sent["url"], sent["body"], sent["key"] = req.full_url, req.data.decode(), req.get_header("Api-key")
        return Resp()

    monkeypatch.setenv("BREVO_API_KEY", "test-key")
    monkeypatch.setenv("DEMO_EMAIL_FROM", "coral@example.com")
    monkeypatch.setattr(web.urllib.request, "urlopen", fake_urlopen)
    web.real_send_code("lead@example.com", "123456")
    assert sent["url"].endswith("/v3/smtp/email") and sent["key"] == "test-key"
    assert "123456" in sent["body"] and "lead@example.com" in sent["body"]


def test_next_steps_become_buttons(web):
    body, items = web.split_suggestions("**62 cohorts built.**\n\nDetails.\n\n→ Draft the next 3 cohorts\n"
                                        "→ **Build Expansion ready next**\n-> Make the emails shorter.")
    assert body == "**62 cohorts built.**\n\nDetails."
    assert items == ["Draft the next 3 cohorts", "Build Expansion ready next", "Make the emails shorter"]
