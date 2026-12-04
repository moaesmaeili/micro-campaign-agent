"""Web demo: email sign-in, a live agent chat paid by credits, and free (no-LLM) views.

Sign-in: a visitor enters an email, gets a 6-digit code, and confirms it. Each
email gets DEMO_CREDITS credits; one message to the agent costs one credit.

Free:  /api/overview  /api/cohorts  /api/sample      (pure Python, no API calls)
Paid:  /api/chat                                     (Claude, on the server's key)

Settings (environment variables, defaults in brackets):
  DEMO_CREDITS [5]                    messages per email address, for good
  DEMO_DAILY_BUDGET_USD [10]          live chat pauses for everyone once today's spend passes this
  RESEND_API_KEY, DEMO_EMAIL_FROM     send codes with Resend; without them the code is
                                      printed in the server log (local development)
  DEMO_SECURE_COOKIE [0]              set to 1 when served over HTTPS
Run: uv run microcohort web
"""

from __future__ import annotations

import hashlib
import json
import os
import queue
import re
import secrets
import sqlite3
import threading
import time
import urllib.request
from datetime import date
from pathlib import Path

import pandas as pd
from fastapi import Cookie, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from markdown_it import MarkdownIt
from pydantic import BaseModel, Field

from .. import cohorts as cohort_lib
from ..agent import Session
from ..config import AGENT_MODEL, COHORT_MAX, COHORT_MIN, DEFAULT_MIN_SIMILARITY, RUNS_DIR, WRITER_MODEL
from ..playbooks import qualify

STATIC = Path(__file__).parent / "static"
SAMPLE_RUN = RUNS_DIR / "20261204-141626"
WEB_RUNS = RUNS_DIR / "web"
DB_FILE = WEB_RUNS / "demo.db"

CREDITS = int(os.environ.get("DEMO_CREDITS", 5))
DAILY_BUDGET = float(os.environ.get("DEMO_DAILY_BUDGET_USD", 10))
SECURE_COOKIE = os.environ.get("DEMO_SECURE_COOKIE", "0") == "1"
SECRET = os.environ.get("DEMO_SECRET") or secrets.token_hex(16)
CODE_TTL_S, CODE_ATTEMPTS, CODES_PER_HOUR = 10 * 60, 5, 3
COOKIE = "mc_session"
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")

md = MarkdownIt("commonmark", {"html": False}).enable("table")  # raw HTML from the model is escaped
app = FastAPI(title="Micro-Campaign Agent demo", docs_url=None, redoc_url=None,
              telemetry={"tracing": False, "metrics": False, "logs": False})
app.mount("/static", StaticFiles(directory=STATIC), name="static")

_base = Session()  # read-only session for the free views (never used for chat)


# ------------------------------------------------------------------ storage

class Store:
    """SQLite: users and their credits, sign-in codes, login sessions, daily spend."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.lock = threading.Lock()
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS users (email TEXT PRIMARY KEY, credits_used INTEGER NOT NULL DEFAULT 0,
                                              created_at REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS codes (email TEXT NOT NULL, code_hash TEXT NOT NULL, expires_at REAL NOT NULL,
                                              attempts INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS logins (token TEXT PRIMARY KEY, email TEXT NOT NULL, created_at REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS spend (day TEXT PRIMARY KEY, usd REAL NOT NULL);
        """)

    def q(self, sql: str, args=(), one=False):
        with self.lock:
            cur = self.db.execute(sql, args)
            self.db.commit()
            return cur.fetchone() if one else cur.fetchall()

    # codes
    @staticmethod
    def _hash(email: str, code: str) -> str:
        return hashlib.sha256(f"{SECRET}:{email}:{code}".encode()).hexdigest()

    def new_code(self, email: str) -> str | None:
        recent = self.q("SELECT COUNT(*) FROM codes WHERE email=? AND created_at>?", (email, time.time() - 3600), one=True)[0]
        if recent >= CODES_PER_HOUR:
            return None
        code = f"{secrets.randbelow(10**6):06d}"
        self.q("INSERT INTO codes VALUES (?,?,?,0,?)", (email, self._hash(email, code), time.time() + CODE_TTL_S, time.time()))
        return code

    def check_code(self, email: str, code: str) -> bool:
        row = self.q("SELECT rowid, code_hash, expires_at, attempts FROM codes WHERE email=? ORDER BY created_at DESC LIMIT 1",
                     (email,), one=True)
        if not row or row[2] < time.time() or row[3] >= CODE_ATTEMPTS:
            return False
        self.q("UPDATE codes SET attempts=attempts+1 WHERE rowid=?", (row[0],))
        if not secrets.compare_digest(row[1], self._hash(email, code)):
            return False
        self.q("UPDATE codes SET expires_at=0 WHERE rowid=?", (row[0],))  # one use
        return True

    # users and logins
    def login(self, email: str) -> str:
        self.q("INSERT OR IGNORE INTO users VALUES (?,0,?)", (email, time.time()))
        token = secrets.token_urlsafe(32)
        self.q("INSERT INTO logins VALUES (?,?,?)", (token, email, time.time()))
        return token

    def email_for(self, token: str | None) -> str | None:
        row = self.q("SELECT email FROM logins WHERE token=?", (token or "",), one=True)
        return row[0] if row else None

    def logout(self, token: str | None):
        self.q("DELETE FROM logins WHERE token=?", (token or "",))

    def credits_left(self, email: str) -> int:
        row = self.q("SELECT credits_used FROM users WHERE email=?", (email,), one=True)
        return CREDITS - (row[0] if row else 0)

    def use_credit(self, email: str) -> bool:
        with self.lock:
            cur = self.db.execute("UPDATE users SET credits_used=credits_used+1 WHERE email=? AND credits_used<?",
                                  (email, CREDITS))
            self.db.commit()
            return cur.rowcount == 1

    def refund_credit(self, email: str):
        self.q("UPDATE users SET credits_used=MAX(0, credits_used-1) WHERE email=?", (email,))

    # spend
    def spent_today(self) -> float:
        row = self.q("SELECT usd FROM spend WHERE day=?", (date.today().isoformat(),), one=True)
        return row[0] if row else 0.0

    def charge(self, usd: float):
        self.q("INSERT INTO spend VALUES (?,?) ON CONFLICT(day) DO UPDATE SET usd=usd+excluded.usd",
               (date.today().isoformat(), usd))


store = Store(DB_FILE)


def send_code(email: str, code: str) -> None:
    key, sender = os.environ.get("RESEND_API_KEY"), os.environ.get("DEMO_EMAIL_FROM")
    if not (key and sender):
        print(f"[demo] sign-in code for {email}: {code}  (set RESEND_API_KEY and DEMO_EMAIL_FROM to email it)",
              flush=True)
        return
    body = json.dumps({"from": sender, "to": [email], "subject": f"Your Micro-Campaign Agent code: {code}",
                       "text": f"Your sign-in code is {code}. It expires in 10 minutes.\n\n"
                               "If you didn't ask for it, ignore this email."}).encode()
    req = urllib.request.Request("https://api.resend.com/emails", data=body, method="POST",
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=10).read()


def current_email(token: str | None) -> str:
    email = store.email_for(token)
    if not email:
        raise HTTPException(401, "Please sign in.")
    return email


# ------------------------------------------------------------------ auth API

class StartIn(BaseModel):
    email: str = Field(max_length=254)


class VerifyIn(BaseModel):
    email: str = Field(max_length=254)
    code: str = Field(max_length=10)


def _norm(email: str) -> str:
    email = email.strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(422, "That doesn't look like an email address.")
    return email


@app.post("/api/auth/start")
def auth_start(body: StartIn):
    email = _norm(body.email)
    code = store.new_code(email)
    if code is None:
        raise HTTPException(429, "Too many codes for this email. Try again in an hour.")
    try:
        send_code(email, code)
    except Exception:
        raise HTTPException(502, "We couldn't send the code. Try again in a minute.")
    return {"ok": True}


@app.post("/api/auth/verify")
def auth_verify(body: VerifyIn, response: Response):
    email = _norm(body.email)
    if not store.check_code(email, body.code.strip()):
        raise HTTPException(401, "That code is wrong or has expired.")
    token = store.login(email)
    response.set_cookie(COOKIE, token, httponly=True, samesite="lax", secure=SECURE_COOKIE, max_age=30 * 86400)
    return {"email": email, "credits_left": store.credits_left(email)}


@app.get("/api/me")
def me(mc_session: str | None = Cookie(default=None)):
    email = current_email(mc_session)
    return {"email": email, "credits_left": store.credits_left(email), "credits_total": CREDITS}


@app.post("/api/auth/logout")
def logout(response: Response, mc_session: str | None = Cookie(default=None)):
    store.logout(mc_session)
    chats.pop(mc_session or "", None)
    response.delete_cookie(COOKIE)
    return {"ok": True}


# ------------------------------------------------------------------ free views

@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/overview")
def overview():
    return {"crm": _base.get_crm_overview(), "playbooks": _base.list_playbooks(),
            "defaults": {"min_similarity": DEFAULT_MIN_SIMILARITY, "min_size": COHORT_MIN, "max_size": COHORT_MAX},
            "credits_total": CREDITS, "models": {"agent": AGENT_MODEL, "writer": WRITER_MODEL},
            "live_available": store.spent_today() < DAILY_BUDGET}


MEMBER_COLS = ["firstname", "lastname", "jobtitle", "company", "role_family", "seniority", "plan_tier",
               "employee_band", "industry", "arr"]


@app.get("/api/cohorts")
def cohorts(playbook: str, min_similarity: float = DEFAULT_MIN_SIMILARITY,
            min_size: int = COHORT_MIN, max_size: int = COHORT_MAX):
    book = _base.books.get(playbook)
    if book is None:
        raise HTTPException(404, "Unknown playbook")
    if not (0.5 <= min_similarity <= 1 and 2 <= min_size <= max_size <= 50):
        raise HTTPException(422, "Settings out of range")
    _, rec = qualify(playbook, _base.crm.accounts, _base.people)
    built, left = cohort_lib.build(playbook, rec, book.similarity, min_similarity, min_size, max_size)
    covered = sum(len(c.members) for c in built)
    out = []
    for c in built[:60]:
        m = c.members[[col for col in MEMBER_COLS if col in c.members.columns]].copy()
        m = m.astype(object).where(pd.notna(m), "")
        out.append({**c.summary(), "members": m.to_dict(orient="records")})
    return {"playbook": book.name, "goal": book.goal, "qualifies_when": book.qualify.strip(),
            "send_as": book.send_as, "angles": book.angles, "traits": book.similarity,
            "contacts": len(rec), "cohorts_total": len(built), "in_cohorts": covered,
            "coverage_pct": round(100 * covered / max(1, len(rec)), 1), "one_to_one": len(left), "cohorts": out}


def _render_transcript(messages: list[dict]) -> list[dict]:
    """Turn a saved transcript into chat items: user text, agent text, tool steps."""
    items = []
    for m in messages:
        content = m["content"]
        if isinstance(content, str):
            items.append({"type": "user", "text": content})
            continue
        for b in content:
            if b.get("type") == "text" and b.get("text", "").strip():
                items.append({"type": "text", "html": md.render(b["text"])})
            elif b.get("type") == "tool_use":
                items.append({"type": "tool", "name": b["name"], "input": b.get("input", {})})
    return items


def _draft_view(d: dict) -> dict:
    return {k: d.get(k) for k in ("cohort_id", "angle", "angle_rationale", "subject", "body", "checks",
                                  "preview_first_recipient")} | {"recipients": len(d.get("recipients", []))}


@app.get("/api/sample")
def sample():
    transcript = json.loads((SAMPLE_RUN / "transcript.json").read_text())
    drafts = json.loads((SAMPLE_RUN / "drafts.json").read_text())
    return {"items": _render_transcript(transcript), "drafts": [_draft_view(d) for d in drafts]}


# ------------------------------------------------------------------ live chat

class Chat:
    def __init__(self):
        self.session = Session()
        self.session.run_dir = WEB_RUNS / "sessions" / f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}"
        self.busy = threading.Lock()


chats: dict[str, Chat] = {}  # login token -> current conversation


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=1500)


@app.post("/api/chat/new")
def new_chat(mc_session: str | None = Cookie(default=None)):
    current_email(mc_session)
    chats.pop(mc_session, None)
    return {"ok": True}


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event, default=str)}\n\n"


@app.post("/api/chat")
def chat(body: ChatIn, mc_session: str | None = Cookie(default=None)):
    email = current_email(mc_session)
    if store.spent_today() >= DAILY_BUDGET:
        raise HTTPException(429, "The live agent has used today's budget. The example session and the "
                                 "cohort explorer still work, and the agent is back tomorrow.")
    c = chats.setdefault(mc_session, Chat())
    if not c.busy.acquire(blocking=False):
        raise HTTPException(409, "The agent is still answering your last message.")
    if not store.use_credit(email):
        c.busy.release()
        raise HTTPException(402, "You've used all your credits. Thanks for trying the agent. "
                                 "The example session and the cohort explorer are still open.")

    events: queue.Queue = queue.Queue()
    s = c.session
    s.emit = lambda kind, text: events.put(
        {"type": kind, "html": md.render(text)} if kind == "text" else {"type": kind, "text": text})

    def run():
        before, n_messages = s.usage.cost_usd, len(s.messages)
        try:
            s.send(body.message)
        except Exception as e:  # roll back the failed turn and give the credit back
            del s.messages[n_messages:]
            store.refund_credit(email)
            events.put({"type": "error", "text": f"The agent hit an error ({type(e).__name__}). "
                                                 "Your credit was returned. Try again."})
        finally:
            cost = s.usage.cost_usd - before
            store.charge(cost)
            events.put({"type": "done", "credits_left": store.credits_left(email),
                        "turn_cost_usd": round(cost, 4), "chat_cost_usd": round(s.usage.cost_usd, 4),
                        "drafts": [_draft_view(d) for d in s.drafts.values()]})
            c.busy.release()

    threading.Thread(target=run, daemon=True).start()

    def stream():
        while True:
            e = events.get()
            yield _sse(e)
            if e["type"] == "done":
                break

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
