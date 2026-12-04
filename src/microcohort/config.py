import os
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CRM_DIR = ROOT / "data" / "crm"            # the only data the agent may read
CACHE_DIR = ROOT / "data" / "cache"        # agent-made artifacts (e.g. title map)
PLAYBOOKS_FILE = ROOT / "playbooks" / "playbooks.yaml"
RUNS_DIR = ROOT / "runs"

TODAY = date(2026, 12, 1)  # the synthetic CRM's "today"

OPUS, HAIKU = "claude-opus-5-5", "claude-haiku-5-5"
# Model per role. Override with environment variables, e.g. MICROCOHORT_AGENT_MODEL=claude-haiku-5-5.
# Defaults come from eval/results: Haiku matched Opus at choosing playbooks (9/9 both) at
# ~1/40 of the price, but wrote worse emails (6/9 vs 8/9 passing the judge), so the
# writer stays on Opus. MICROCOHORT_MODEL sets every role at once.
MODEL = os.environ.get("MICROCOHORT_MODEL", OPUS)                    # title classification
AGENT_MODEL = os.environ.get("MICROCOHORT_AGENT_MODEL", os.environ.get("MICROCOHORT_MODEL", HAIKU))
WRITER_MODEL = os.environ.get("MICROCOHORT_WRITER_MODEL", MODEL)     # email drafts
JUDGE_MODEL = OPUS                                                   # evals: fixed, so scores stay comparable
# Server-side refusal fallback (Opus only): if a request is declined, the API reruns
# it on a fallback model inside the same call.
BETAS = ["server-side-fallback-2026-07-01"]
FALLBACKS = "default"

COHORT_MIN, COHORT_MAX = 5, 10
DEFAULT_MIN_SIMILARITY = 0.85
