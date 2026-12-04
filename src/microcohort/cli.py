"""Command line entry point.

  microcohort chat                    talk to the agent
  microcohort chat --say "..." ...    scripted turns (for demos and tests)
  microcohort titles                  (re)build the job-title map
  microcohort cohorts <playbook>      build cohorts without the LLM
"""

from __future__ import annotations

import argparse
import json
import sys
import textwrap

DIM, CYAN, RED, BOLD, RESET = "\033[2m", "\033[36m", "\033[31m", "\033[1m", "\033[0m"


def _emit(kind: str, text: str) -> None:
    if kind == "thinking":
        print(f"{DIM}  thinking: {textwrap.shorten(text, 400)}{RESET}")
    elif kind == "tool":
        print(f"{CYAN}  -> {textwrap.shorten(text, 160)}{RESET}")
    elif kind == "error":
        print(f"{RED}  ! {text}{RESET}")
    else:
        print(f"\n{BOLD}agent>{RESET} {text}\n")


def _send(session, text: str) -> bool:
    """Send one turn; on an API error, report it and keep the session alive."""
    import anthropic

    from .llm import LLMRefusal
    before = len(session.messages)
    try:
        session.send(text)
        return True
    except anthropic.APIStatusError as e:
        print(f"{RED}  ! Claude API error {e.status_code}: {e.message}{RESET}")
    except anthropic.APIConnectionError:
        print(f"{RED}  ! Could not reach the Claude API. Check your connection.{RESET}")
    except LLMRefusal as e:
        print(f"{RED}  ! {e}{RESET}")
    # Drop the failed turn so the conversation stays valid for a retry.
    del session.messages[before:]
    return False


def chat(say: list[str]) -> None:
    from .agent import Session

    session = Session(emit=_emit)
    print(f"{DIM}Run folder: {session.run_dir}{RESET}")
    for text in say:
        print(f"{BOLD}you>{RESET} {text}")
        if not _send(session, text):
            return
    if say and not sys.stdin.isatty():
        return
    while True:
        try:
            text = input(f"{BOLD}you>{RESET} ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if text.lower() in {"quit", "exit"}:
            break
        if text:
            _send(session, text)


def main() -> None:
    parser = argparse.ArgumentParser(prog="microcohort")
    sub = parser.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("chat")
    c.add_argument("--say", action="append", default=[], help="scripted user message (repeatable)")
    sub.add_parser("titles")
    k = sub.add_parser("cohorts")
    k.add_argument("playbook")
    k.add_argument("--min-similarity", type=float, default=0.85)
    k.add_argument("--min-size", type=int, default=5, help="smallest cohort (default 5)")
    k.add_argument("--max-size", type=int, default=10, help="largest cohort (default 10)")
    w = sub.add_parser("web", help="run the web demo")
    w.add_argument("--host", default="127.0.0.1")
    w.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    if args.cmd == "chat":
        chat(args.say)
    elif args.cmd == "titles":
        from . import roles
        from .data import CRM
        m = roles.build_map(CRM.load().people["jobtitle"].unique().tolist())
        print(f"{len(m)} titles mapped")
    elif args.cmd == "cohorts":
        from .agent import Session
        result = Session().build_cohorts(args.playbook, args.min_similarity, args.min_size, args.max_size)
        print(json.dumps(result, indent=2, default=str))
    elif args.cmd == "web":
        import uvicorn
        uvicorn.run("microcohort.web.app:app", host=args.host, port=args.port)
