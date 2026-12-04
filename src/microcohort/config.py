from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CRM_DIR = ROOT / "data" / "crm"            # the only data the agent may read
CACHE_DIR = ROOT / "data" / "cache"        # agent-made artifacts (e.g. title map)
PLAYBOOKS_FILE = ROOT / "playbooks" / "playbooks.yaml"
RUNS_DIR = ROOT / "runs"

TODAY = date(2026, 12, 1)  # the synthetic CRM's "today"

MODEL = "claude-opus-5-5"
# Server-side refusal fallback: if a request is declined, the API reruns it on a
# fallback model inside the same call.
BETAS = ["server-side-fallback-2026-07-01"]
FALLBACKS = "default"

COHORT_MIN, COHORT_MAX = 5, 10
DEFAULT_MIN_SIMILARITY = 0.85
