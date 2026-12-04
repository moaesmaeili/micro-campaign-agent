"""What does one demo visitor cost? Plays a typical three-turn session and
records tokens and USD per turn (Claude Opus 5.5 list prices, see llm.py).

Usage: uv run python scripts/measure_cost.py   (spends roughly $1-3 of API credit)
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from microcohort import llm
from microcohort.agent import Session

OUT = Path(__file__).resolve().parents[1] / "eval" / "results"
TURNS = [
    "NRR slipped last quarter. Protect the renewals coming up in the next 90 days. "
    "Metric: gross renewal rate. CSMs can handle about 15 cohorts this month.",
    "Agreed, go with your recommendation and build the cohorts at your suggested threshold.",
    "Draft emails for the top 3 cohorts.",
]


def main() -> None:
    s = Session()
    rows, before = [], llm.Usage()
    for i, text in enumerate(TURNS, 1):
        t0 = time.time()
        s.send(text)
        u = s.usage
        turn = {k: getattr(u, k) - getattr(before, k) for k in ("calls", "input", "output", "cache_read", "cache_write")}
        delta = llm.Usage(**turn)
        rows.append({"turn": i, "user": text, **delta.summary(), "seconds": round(time.time() - t0)})
        before = llm.Usage(**{k: getattr(u, k) for k in turn})
        print(f"turn {i}: {delta.calls} calls, ${delta.cost_usd:.3f}, {rows[-1]['seconds']}s")
    result = {"model": "claude-opus-5-5", "prices_per_mtok": llm.PRICE_PER_MTOK,
              "turns": rows, "total": s.usage.summary()}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "session_cost.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result["total"], indent=2))


if __name__ == "__main__":
    main()
