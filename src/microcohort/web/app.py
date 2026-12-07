"""Coral web demo: email sign-in, a live agent paid by credits, and free (no-LLM) views.

Sign-in: a visitor enters an email, gets a 6-digit code, and confirms it. Each
email gets DEMO_CREDITS credits; one message to the agent costs one credit.
The page can be served by this app or as static files (GitHub Pages) that call
this app's API; sign-in uses a bearer token, so both work.

Free:  /api/overview  /api/cohorts  /api/sample      (pure Python, no API calls)
Paid:  /api/chat                                     (Claude, on the server's key)

Settings (environment variables, defaults in brackets):
  DEMO_CREDITS [15]               messages per email address, for good
  DEMO_DAILY_BUDGET_USD [10]      live chat pauses for everyone once today's spend passes this
  DEMO_ALLOWED_ORIGINS            comma-separated sites allowed to call the API (e.g. the Pages site)
  DEMO_FILE_TTL_HOURS [24]        downloads and session files are deleted after this
  DEMO_DATA_DIR [runs/web]        where the database, sessions and downloads live
  Email for sign-in codes, first one configured wins:
    BREVO_API_KEY + DEMO_EMAIL_FROM          Brevo's HTTPS API (works on hosts that block SMTP)
    SMTP_USER + SMTP_PASSWORD [+ SMTP_HOST, SMTP_PORT]   e.g. Gmail with an app password
    neither: the code is printed in the server log (local development)
Run: uv run microcohort web
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import queue
import re
import secrets
import shutil
import smtplib
import sqlite3
import threading
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from markdown_it import MarkdownIt
from pydantic import BaseModel, Field

from .. import cohorts as cohort_lib
from .. import drafting
from ..agent import Session
from ..config import AGENT_MODEL, COHORT_MAX, COHORT_MIN, DEFAULT_MIN_SIMILARITY, RUNS_DIR, WRITER_MODEL
from ..learning import TRAITS, PickStats
from ..measurement import DEFAULT_HOLDOUT_PCT, holdout_mask, holdout_plan, plan_markdown
from ..playbooks import qualify

STATIC = Path(__file__).parent / "static"
SAMPLE_RUN = RUNS_DIR / "20261204-141626"
DATA = Path(os.environ.get("DEMO_DATA_DIR", RUNS_DIR / "web"))
EXPORTS = DATA / "exports"
SESSIONS = DATA / "sessions"

CREDITS = int(os.environ.get("DEMO_CREDITS", 15))
DAILY_BUDGET = float(os.environ.get("DEMO_DAILY_BUDGET_USD", 10))
FILE_TTL_S = float(os.environ.get("DEMO_FILE_TTL_HOURS", 24)) * 3600
SECRET = os.environ.get("DEMO_SECRET") or secrets.token_hex(16)
ORIGINS = [o.strip() for o in os.environ.get("DEMO_ALLOWED_ORIGINS", "").split(",") if o.strip()]
EMAIL_OPTIONS = 3  # versions per cohort for the visitor to pick from
CODE_TTL_S, CODE_ATTEMPTS, CODES_PER_HOUR, LOGIN_TTL_S = 10 * 60, 5, 3, 30 * 86400
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")

md = MarkdownIt("commonmark", {"html": False}).enable("table")  # raw HTML from the model is escaped
app = FastAPI(title="Coral demo", docs_url=None, redoc_url=None,
              telemetry={"tracing": False, "metrics": False, "logs": False})
app.add_middleware(CORSMiddleware, allow_origins=ORIGINS, allow_methods=["GET", "POST"],
                   allow_headers=["Authorization", "Content-Type"])

_base = Session()  # read-only session for the free views (never used for chat)


# ------------------------------------------------------------------ storage

class Store:
    """SQLite: users and their credits, sign-in codes, logins, daily spend."""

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
            CREATE TABLE IF NOT EXISTS picks (email TEXT NOT NULL, cohort_id TEXT NOT NULL, traits TEXT NOT NULL,
                                              chosen TEXT NOT NULL, shown TEXT NOT NULL, created_at REAL NOT NULL,
                                              PRIMARY KEY (email, cohort_id));
        """)

    def q(self, sql: str, args=(), one=False):
        with self.lock:
            cur = self.db.execute(sql, args)
            self.db.commit()
            return cur.fetchone() if one else cur.fetchall()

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

    def login(self, email: str) -> str:
        self.q("INSERT OR IGNORE INTO users VALUES (?,0,?)", (email, time.time()))
        token = secrets.token_urlsafe(32)
        self.q("INSERT INTO logins VALUES (?,?,?)", (token, email, time.time()))
        return token

    def email_for(self, token: str | None) -> str | None:
        row = self.q("SELECT email FROM logins WHERE token=? AND created_at>?", (token or "", time.time() - LOGIN_TTL_S), one=True)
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

    def spent_today(self) -> float:
        row = self.q("SELECT usd FROM spend WHERE day=?", (date.today().isoformat(),), one=True)
        return row[0] if row else 0.0

    def charge(self, usd: float):
        self.q("INSERT INTO spend VALUES (?,?) ON CONFLICT(day) DO UPDATE SET usd=usd+excluded.usd",
               (date.today().isoformat(), usd))

    def record_pick(self, email: str, cohort_id: str, traits: dict, chosen: str, shown: list[str]):
        """One pick per person per cohort: changing your mind replaces the earlier pick."""
        self.q("INSERT INTO picks VALUES (?,?,?,?,?,?) ON CONFLICT(email, cohort_id) DO UPDATE SET "
               "traits=excluded.traits, chosen=excluded.chosen, shown=excluded.shown, created_at=excluded.created_at",
               (email, cohort_id, json.dumps(traits), chosen, json.dumps(shown), time.time()))

    def pick_stats(self) -> PickStats:
        rows = self.q("SELECT traits, chosen, shown FROM picks")
        return PickStats([(json.loads(t), c, json.loads(sh)) for t, c, sh in rows])

    def prune(self):
        now = time.time()
        self.q("DELETE FROM codes WHERE expires_at<?", (now - 86400,))
        self.q("DELETE FROM logins WHERE created_at<?", (now - LOGIN_TTL_S,))


store = Store(DATA / "demo.db")


# ------------------------------------------------------------------ cleanup

def sweep(now: float | None = None) -> int:
    """Delete downloads and session files older than the TTL. Returns how many folders went."""
    now = now or time.time()
    gone = 0
    for root in (EXPORTS, SESSIONS):
        if not root.exists():
            continue
        for d in root.iterdir():
            if d.is_dir() and now - d.stat().st_mtime > FILE_TTL_S:
                shutil.rmtree(d, ignore_errors=True)
                gone += 1
    store.prune()
    return gone


def _sweeper():
    while True:
        try:
            sweep()
        except Exception as e:  # never let cleanup kill the server
            print(f"[coral] cleanup failed: {e}", flush=True)
        time.sleep(1800)


threading.Thread(target=_sweeper, daemon=True).start()


# ------------------------------------------------------------------ email

def send_code(email: str, code: str) -> None:
    subject = f"Your Coral sign-in code: {code}"
    text = (f"Your Coral sign-in code is {code}. It expires in 10 minutes.\n\n"
            "If you didn't ask for it, you can ignore this email.")
    sender = os.environ.get("DEMO_EMAIL_FROM") or os.environ.get("SMTP_USER", "")
    if os.environ.get("BREVO_API_KEY") and sender:
        body = json.dumps({"sender": {"name": "Coral", "email": sender}, "to": [{"email": email}],
                           "subject": subject, "textContent": text}).encode()
        req = urllib.request.Request("https://api.brevo.com/v3/smtp/email", data=body, method="POST",
                                     headers={"api-key": os.environ["BREVO_API_KEY"],
                                              "Content-Type": "application/json", "Accept": "application/json"})
        urllib.request.urlopen(req, timeout=15).read()
    elif os.environ.get("SMTP_USER") and os.environ.get("SMTP_PASSWORD"):
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = f"Coral <{sender}>", email, subject
        msg.set_content(text)
        host, port = os.environ.get("SMTP_HOST", "smtp.gmail.com"), int(os.environ.get("SMTP_PORT", 465))
        with smtplib.SMTP_SSL(host, port, timeout=15) as smtp:
            smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
            smtp.send_message(msg)
    else:
        print(f"[coral] sign-in code for {email}: {code}  (no email sender configured)", flush=True)


# ------------------------------------------------------------------ auth

def _token(authorization: str | None) -> str | None:
    return authorization[7:] if authorization and authorization.startswith("Bearer ") else None


def current_email(authorization: str | None) -> str:
    email = store.email_for(_token(authorization))
    if not email:
        raise HTTPException(401, "Please sign in.")
    return email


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
    except Exception as e:
        detail = e.read().decode(errors="replace")[:300] if hasattr(e, "read") else ""  # Brevo explains why
        print(f"[coral] sending the code failed: {type(e).__name__}: {e} {detail}", flush=True)
        raise HTTPException(502, "We couldn't send the code. Try again in a minute.")
    return {"ok": True}


@app.post("/api/auth/verify")
def auth_verify(body: VerifyIn):
    email = _norm(body.email)
    if not store.check_code(email, body.code.strip()):
        raise HTTPException(401, "That code is wrong or has expired.")
    return {"token": store.login(email), "email": email, "credits_left": store.credits_left(email)}


@app.get("/api/me")
def me(authorization: str | None = Header(default=None)):
    email = current_email(authorization)
    return {"email": email, "credits_left": store.credits_left(email), "credits_total": CREDITS}


@app.post("/api/auth/logout")
def logout(authorization: str | None = Header(default=None)):
    token = _token(authorization)
    store.logout(token)
    chats.pop(token or "", None)
    return {"ok": True}


# ------------------------------------------------------------------ free views

@app.get("/api/health")
def health():
    return {"ok": True}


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
    _, everyone = qualify(playbook, _base.crm.accounts, _base.people)
    held = holdout_mask(everyone["associatedcompanyid"], playbook, DEFAULT_HOLDOUT_PCT)
    rec = everyone[~held]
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
            "coverage_pct": round(100 * covered / max(1, len(rec)), 1), "one_to_one": len(left),
            "holdout": int(held.sum()), "measurement": holdout_plan(book, rec, everyone[held], DEFAULT_HOLDOUT_PCT),
            "cohorts": out}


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


VIEW_KEYS = ("angle", "angle_rationale", "subject", "body", "checks", "preview_first_recipient")


def _draft_view(d: dict, cohort=None, picks: PickStats | None = None) -> dict:
    options = d.get("options") or [{k: d.get(k) for k in VIEW_KEYS}]
    view = {"cohort_id": d["cohort_id"], "recipients": len(d.get("recipients", [])), "chosen": d.get("chosen"),
            "options": [{k: o.get(k) for k in VIEW_KEYS} for o in options]}
    if cohort is not None:  # who the email is for, shown above the choice
        view.update(companies=int(cohort.members["associatedcompanyid"].nunique()), arr=cohort.arr,
                    traits={k: str(v) for k, v in cohort.shared.items()})
        if picks is not None and picks.total:  # what people chose before for cohorts like this one
            prefs = picks.for_cohort(drafting.cohort_traits(cohort), [o["angle"] for o in view["options"]])
            view["picks"] = {p["angle"]: [p["picked"], p["shown"]] for p in prefs if p["shown"]}
    return view


@app.get("/api/sample")
def sample():
    transcript = json.loads((SAMPLE_RUN / "transcript.json").read_text())
    drafts = json.loads((SAMPLE_RUN / "drafts.json").read_text())
    return {"items": _render_transcript(transcript), "drafts": [_draft_view(d) for d in drafts]}


# ------------------------------------------------------------------ live chat

class Chat:
    def __init__(self):
        self.session = Session(results_first=True, shared_data=True)
        self.session.email_options = EMAIL_OPTIONS
        self.session.run_dir = SESSIONS / f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(3)}"
        self.goal = ""
        self.busy = threading.Lock()
        self.last_used = time.time()


chats: dict[str, Chat] = {}  # login token -> current conversation
CHAT_IDLE_S, MAX_CHATS = 2 * 3600, 40


def prune_chats(now: float | None = None):
    """Forget idle conversations so memory stays flat on a small server."""
    now = now or time.time()
    for token, c in list(chats.items()):
        if now - c.last_used > CHAT_IDLE_S and not c.busy.locked():
            chats.pop(token, None)
    for token, _ in sorted(chats.items(), key=lambda kv: kv[1].last_used)[:max(0, len(chats) - MAX_CHATS)]:
        chats.pop(token, None)


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=1500)


@app.post("/api/chat/new")
def new_chat(authorization: str | None = Header(default=None)):
    current_email(authorization)
    chats.pop(_token(authorization), None)
    return {"ok": True}


SUGGESTION = re.compile(r"^\s*(?:→|->)\s*(.+?)\s*$")


def split_suggestions(text: str) -> tuple[str, list[str]]:
    """Lines starting with an arrow are next steps the visitor can click."""
    keep, items = [], []
    for line in text.splitlines():
        m = SUGGESTION.match(line)
        if m:
            items.append(m.group(1).strip("*_ ").rstrip("."))
        else:
            keep.append(line)
    return "\n".join(keep).rstrip(), items[:3]


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event, default=str)}\n\n"


@app.post("/api/chat")
def chat(body: ChatIn, authorization: str | None = Header(default=None)):
    email = current_email(authorization)
    if store.spent_today() >= DAILY_BUDGET:
        raise HTTPException(429, "The live agent has used today's budget. The example session and the "
                                 "cohort explorer still work, and the agent is back tomorrow.")
    prune_chats()
    c = chats.get(_token(authorization)) or chats.setdefault(_token(authorization), Chat())
    c.last_used = time.time()
    if not c.busy.acquire(blocking=False):
        raise HTTPException(409, "The agent is still answering your last message.")
    if not store.use_credit(email):
        c.busy.release()
        raise HTTPException(402, "You've used all your credits.")
    c.goal = c.goal or body.message

    events: queue.Queue = queue.Queue()
    s = c.session
    def emit(kind: str, text: str):
        if kind == "ask":
            return events.put({"type": "ask", **json.loads(text)})
        if kind != "text":
            return events.put({"type": kind, "text": text})
        body, items = split_suggestions(text)
        if body.strip():
            events.put({"type": "text", "html": md.render(body)})
        if items:
            events.put({"type": "suggest", "items": items})

    s.emit = emit
    s.picks = store.pick_stats()  # every earlier visitor's picks inform this visitor's drafts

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
                        "drafts": [_draft_view(d, s.cohorts.get(d["cohort_id"]), s.picks) for d in s.drafts.values()]})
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


class ChooseIn(BaseModel):
    cohort_id: str
    option: int = Field(ge=0, le=9)


@app.post("/api/drafts/choose")
def choose(body: ChooseIn, authorization: str | None = Header(default=None)):
    email = current_email(authorization)
    c = chats.get(_token(authorization))
    if not c or body.cohort_id not in c.session.drafts:
        raise HTTPException(404, "No such draft in this conversation.")
    d = c.session.drafts[body.cohort_id]
    if body.option >= len(d.get("options") or []):
        raise HTTPException(422, "No such version.")
    cohort = c.session.cohorts.get(body.cohort_id)
    if cohort is not None and len(d["options"]) > 1:  # a real choice between versions: learn from it
        store.record_pick(email, body.cohort_id, drafting.cohort_traits(cohort), d["options"][body.option]["angle"],
                          [o["angle"] for o in d["options"]])
    return _draft_view(c.session.choose_version(body.cohort_id, body.option), cohort, store.pick_stats())


# ------------------------------------------------------------------ downloads

def _plan_md(c: Chat, chosen: list[dict], expires: datetime) -> str:
    s = c.session
    lines = ["# Coral campaign plan", "",
             f"Created {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC · link expires {expires:%Y-%m-%d %H:%M} UTC",
             "", "All customers here are synthetic. Nothing has been sent.", "",
             "## Goal", "", c.goal, ""]
    if s.recommendations:
        lines += ["## Playbooks", "", ", ".join(s.books[p].name for p in s.recommendations[-1]["playbook_ids"]), ""]
    lines += ["## Emails", ""]
    for d in chosen:
        co = s.cohorts[d["cohort_id"]]
        traits = ", ".join(f"{k.replace('_', ' ')}: {v}" for k, v in co.shared.items())
        ck = d["checks"]
        lines += [f"### {d['cohort_id']}", "",
                  f"- **People:** {len(co.members)} at {co.members['associatedcompanyid'].nunique()} companies",
                  f"- **Shared:** {traits}", f"- **Similarity:** {co.similarity:.0%} · **ARR at stake:** ${co.arr:,}",
                  f"- **Angle:** {d['angle']}",
                  f"- **Checks:** {'passed' if ck['passed'] else 'needs review'}"
                  + (f" (numbers not in the data: {', '.join(ck['unverified_numbers'])})" if ck["unverified_numbers"] else ""),
                  "", f"**Subject:** {d['subject']}", "", "```", d["body"], "```", ""]
    measured = [p for p in dict.fromkeys(s.cohorts[d["cohort_id"]].playbook for d in chosen) if p in s.measurement]
    if measured:
        lines += ["## How we'll know it worked", "",
                  "Each playbook holds back a random share of accounts that get no email. After the window, compare "
                  "the outcome between the two groups: the difference is what the campaign caused.", ""]
        for pid in measured:
            lines += plan_markdown(s.books[pid], s.measurement[pid])
    lines += ["## Files", "", "`recipients.csv` has one row per person with the email already personalized.",
              "`holdout.csv` lists the people held back: don't email them until the window ends.", ""]
    return "\n".join(lines)


def _holdout_csv(c: Chat, chosen: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["playbook", "email", "first_name", "last_name", "company", "job_title", "outcome", "measure_after_days"])
    s = c.session
    for pid in dict.fromkeys(s.cohorts[d["cohort_id"]].playbook for d in chosen):
        book = s.books[pid]
        for _, m in s.holdouts.get(pid, pd.DataFrame()).iterrows():
            w.writerow([pid, m["email"], m["firstname"], m["lastname"], m["company"],
                        m.get("jobtitle", "") if pd.notna(m.get("jobtitle")) else "", book.outcome,
                        book.outcome_window_days])
    return buf.getvalue()


def _recipients_csv(c: Chat, chosen: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["cohort_id", "email", "first_name", "last_name", "company", "job_title", "angle", "subject", "body"])
    for d in chosen:
        for _, m in c.session.cohorts[d["cohort_id"]].members.iterrows():
            subject, text = drafting.render_parts(d, m)
            w.writerow([d["cohort_id"], m["email"], m["firstname"], m["lastname"], m["company"],
                        m.get("jobtitle", "") if pd.notna(m.get("jobtitle")) else "", d["angle"], subject, text])
    return buf.getvalue()


@app.post("/api/export")
def export(authorization: str | None = Header(default=None)):
    current_email(authorization)
    c = chats.get(_token(authorization))
    chosen = [d for d in (c.session.drafts.values() if c else []) if d.get("chosen") is not None]
    if not chosen:
        raise HTTPException(422, "Pick at least one email first.")
    export_id = secrets.token_urlsafe(18)
    folder = EXPORTS / export_id
    folder.mkdir(parents=True)
    expires = datetime.now(timezone.utc) + timedelta(seconds=FILE_TTL_S)
    (folder / "coral-plan.md").write_text(_plan_md(c, chosen, expires))
    (folder / "recipients.csv").write_text(_recipients_csv(c, chosen))
    (folder / "holdout.csv").write_text(_holdout_csv(c, chosen))
    return {"files": {"plan": f"/api/exports/{export_id}/coral-plan.md",
                      "recipients": f"/api/exports/{export_id}/recipients.csv",
                      "holdout": f"/api/exports/{export_id}/holdout.csv"},
            "expires_at": expires.isoformat(timespec="minutes"), "emails": len(chosen)}


@app.get("/api/exports/{export_id}/{name}")
def download(export_id: str, name: str):
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,40}", export_id) or name not in ("coral-plan.md", "recipients.csv", "holdout.csv"):
        raise HTTPException(404)
    path = EXPORTS / export_id / name
    if not path.exists() or time.time() - path.stat().st_mtime > FILE_TTL_S:
        raise HTTPException(410, "This download has expired.")
    return FileResponse(path, filename=name, media_type="text/markdown" if name.endswith(".md") else "text/csv")


# The page itself (also deployable on its own as static files). Mounted last so /api wins.
app.mount("/", StaticFiles(directory=STATIC, html=True), name="site")
