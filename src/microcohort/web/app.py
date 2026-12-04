"""Web demo: a live agent chat behind spending limits, plus free (no-LLM) views.

Free:  /api/overview  /api/cohorts  /api/sample      (pure Python, no API calls)
Paid:  /api/chat                                     (Claude, on the server's key)

Spending limits (environment variables, defaults in brackets):
  DEMO_DAILY_BUDGET_USD [10]          stop live chat for everyone once today's spend passes this
  DEMO_SESSION_BUDGET_USD [1.00]      stop one visitor's session once it passes this
  DEMO_MAX_TURNS [6]                  messages per visitor session
  DEMO_MAX_SESSIONS_PER_IP [3]        live sessions per visitor IP per day
Run: uv run microcohort web
"""

from __future__ import annotations

import json
import os
import queue
import threading
import time
import uuid
from datetime import date
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from markdown_it import MarkdownIt
from pydantic import BaseModel, Field

from .. import cohorts as cohort_lib
from ..agent import Session
from ..config import COHORT_MAX, COHORT_MIN, DEFAULT_MIN_SIMILARITY, RUNS_DIR
from ..playbooks import qualify

STATIC = Path(__file__).parent / "static"
SAMPLE_RUN = RUNS_DIR / "20261204-141626"
WEB_RUNS = RUNS_DIR / "web"
SPEND_FILE = WEB_RUNS / "spend.json"

DAILY_BUDGET = float(os.environ.get("DEMO_DAILY_BUDGET_USD", 10))
SESSION_BUDGET = float(os.environ.get("DEMO_SESSION_BUDGET_USD", 1.0))
MAX_TURNS = int(os.environ.get("DEMO_MAX_TURNS", 6))
MAX_SESSIONS_PER_IP = int(os.environ.get("DEMO_MAX_SESSIONS_PER_IP", 3))
SESSION_TTL_S = 60 * 60

md = MarkdownIt("commonmark", {"html": False}).enable("table")  # raw HTML from the model is escaped
app = FastAPI(title="Micro-Campaign Agent demo", docs_url=None, redoc_url=None,
              telemetry={"tracing": False, "metrics": False, "logs": False})
app.mount("/static", StaticFiles(directory=STATIC), name="static")

# One read-only session for the free views (never used for chat or cohort claims).
_base = Session()


# ------------------------------------------------------------------ spending

class Ledger:
    """Today's spend and live sessions per IP. Persisted so a restart doesn't reset the cap."""

    def __init__(self):
        self.lock = threading.Lock()
        data = json.loads(SPEND_FILE.read_text()) if SPEND_FILE.exists() else {}
        self.day = data.get("day", "")
        self.spent = data.get("spent_usd", 0.0)
        self.sessions_by_ip: dict[str, int] = data.get("sessions_by_ip", {})
        self._roll()

    def _roll(self):
        today = date.today().isoformat()
        if self.day != today:
            self.day, self.spent, self.sessions_by_ip = today, 0.0, {}

    def _save(self):
        WEB_RUNS.mkdir(parents=True, exist_ok=True)
        SPEND_FILE.write_text(json.dumps({"day": self.day, "spent_usd": round(self.spent, 4),
                                          "sessions_by_ip": self.sessions_by_ip}))

    def budget_left(self) -> float:
        with self.lock:
            self._roll()
            return DAILY_BUDGET - self.spent

    def open_session(self, ip: str) -> bool:
        with self.lock:
            self._roll()
            if self.sessions_by_ip.get(ip, 0) >= MAX_SESSIONS_PER_IP:
                return False
            self.sessions_by_ip[ip] = self.sessions_by_ip.get(ip, 0) + 1
            self._save()
            return True

    def charge(self, usd: float):
        with self.lock:
            self._roll()
            self.spent += usd
            self._save()


ledger = Ledger()


class Visitor:
    def __init__(self):
        self.session = Session()
        self.session.run_dir = WEB_RUNS / f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}"
        self.turns = 0
        self.busy = threading.Lock()
        self.last_seen = time.time()


visitors: dict[str, Visitor] = {}
visitors_lock = threading.Lock()


def _expire():
    now = time.time()
    with visitors_lock:
        for sid in [k for k, v in visitors.items() if now - v.last_seen > SESSION_TTL_S]:
            visitors.pop(sid, None)


def _ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    return fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "unknown")


# ------------------------------------------------------------------ free views

@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/overview")
def overview():
    return {"crm": _base.get_crm_overview(), "playbooks": _base.list_playbooks(),
            "defaults": {"min_similarity": DEFAULT_MIN_SIMILARITY, "min_size": COHORT_MIN, "max_size": COHORT_MAX},
            "limits": {"max_turns": MAX_TURNS, "session_budget_usd": SESSION_BUDGET,
                       "live_available": ledger.budget_left() > 0}}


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
    for c in built[:40]:
        m = c.members[[col for col in MEMBER_COLS if col in c.members.columns]].copy()
        m = m.astype(object).where(pd.notna(m), "")
        out.append({**c.summary(), "members": m.to_dict(orient="records")})
    return {"playbook": book.name, "traits": book.similarity, "contacts": len(rec), "cohorts_total": len(built),
            "in_cohorts": covered, "coverage_pct": round(100 * covered / max(1, len(rec)), 1),
            "one_to_one": len(left), "cohorts": out}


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


@app.get("/api/sample")
def sample():
    transcript = json.loads((SAMPLE_RUN / "transcript.json").read_text())
    drafts = json.loads((SAMPLE_RUN / "drafts.json").read_text())
    return {"items": _render_transcript(transcript), "drafts": [_draft_view(d) for d in drafts]}


def _draft_view(d: dict) -> dict:
    return {k: d.get(k) for k in ("cohort_id", "angle", "angle_rationale", "subject", "body", "checks",
                                  "preview_first_recipient", "history_ranking")} | {
        "recipients": len(d.get("recipients", []))}


# ------------------------------------------------------------------ live chat

class ChatIn(BaseModel):
    session_id: str | None = None
    message: str = Field(min_length=1, max_length=1500)


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event, default=str)}\n\n"


@app.post("/api/chat")
def chat(body: ChatIn, request: Request):
    _expire()
    if ledger.budget_left() <= 0:
        raise HTTPException(429, "The live demo has used today's budget. The recorded session and the "
                                 "cohort explorer still work, and the live chat resets tomorrow.")
    with visitors_lock:
        v = visitors.get(body.session_id or "")
    if v is None:
        if not ledger.open_session(_ip(request)):
            raise HTTPException(429, f"You've started {MAX_SESSIONS_PER_IP} live sessions today. "
                                     "The recorded session and the cohort explorer are still open.")
        sid, v = uuid.uuid4().hex, Visitor()
        with visitors_lock:
            visitors[sid] = v
    else:
        sid = body.session_id
    if v.turns >= MAX_TURNS:
        raise HTTPException(429, f"This demo session is limited to {MAX_TURNS} messages. Start a new one to keep going.")
    if v.session.usage.cost_usd >= SESSION_BUDGET:
        raise HTTPException(429, "This session reached its spending limit. Start a new one to keep going.")
    if not v.busy.acquire(blocking=False):
        raise HTTPException(409, "The agent is still answering your last message.")

    events: queue.Queue = queue.Queue()
    s = v.session
    s.emit = lambda kind, text: events.put(
        {"type": kind, "html": md.render(text)} if kind == "text" else {"type": kind, "text": text})

    def run():
        before, n_messages = s.usage.cost_usd, len(s.messages)
        try:
            s.send(body.message)
        except Exception as e:  # report and keep the session usable
            del s.messages[n_messages:]  # roll back the failed turn so the next one starts clean
            events.put({"type": "error", "text": f"The agent hit an error: {type(e).__name__}. Try again."})
        finally:
            ledger.charge(s.usage.cost_usd - before)
            v.turns += 1
            v.last_seen = time.time()
            events.put({"type": "done", "session_id": sid, "turns_left": MAX_TURNS - v.turns,
                        "turn_cost_usd": round(s.usage.cost_usd - before, 4),
                        "session_cost_usd": round(s.usage.cost_usd, 4),
                        "drafts": [_draft_view(d) for d in s.drafts.values()]})
            v.busy.release()

    threading.Thread(target=run, daemon=True).start()

    def stream():
        yield _sse({"type": "session", "session_id": sid})
        while True:
            e = events.get()
            yield _sse(e)
            if e["type"] == "done":
                break

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
