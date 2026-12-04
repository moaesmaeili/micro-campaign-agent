"""Turn free-text job titles into (role_family, seniority).

Real CRMs say "VP, Operations", "Head of Ops" and "vp ops (EMEA)" for the same
kind of person. Cohorts need clean values, so Claude classifies each *unique*
title once and the result is cached in data/cache/title_map.json.
"""

from __future__ import annotations

import json

import pandas as pd

from . import llm
from .config import CACHE_DIR

FAMILIES = ["Operations", "Marketing", "Sales", "Finance", "IT", "Product",
            "Customer Success", "Executive", "Other"]
SENIORITIES = ["IC", "Manager", "Director", "VP", "C-level"]
SENIORITY_RANK = {s: i for i, s in enumerate(SENIORITIES)}
CACHE_FILE = CACHE_DIR / "title_map.json"
BATCH = 120

SYSTEM = """You classify B2B job titles from a CRM for a lifecycle marketing team.

For each title return:
- role_family: the department the person works in. "Executive" is for general
  company leadership (CEO, founder, owner, president, general manager) rather
  than a functional department. Data, analytics and engineering roles are "IT".
  Support and customer success are "Customer Success". Use "Other" only if
  none fit.
- seniority: decision-making level, which decides who can approve purchases.
  IC = individual contributor; Manager = manages a team or a function;
  Director = heads a function ("Head of ..." usually means Director);
  VP = vice president or equivalent business-unit leader; C-level = chief
  officers, founders and owners.
  Many titles contain "Manager" without managing people (e.g. a manager of
  accounts or of a product); judge by what the role usually is in a SaaS buyer org.

Ignore region suffixes, separators and casing. Echo each title exactly as given."""

SCHEMA = {
    "type": "object",
    "properties": {
        "titles": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "role_family": {"type": "string", "enum": FAMILIES},
                    "seniority": {"type": "string", "enum": SENIORITIES},
                },
                "required": ["title", "role_family", "seniority"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["titles"],
    "additionalProperties": False,
}


def load_map() -> dict[str, dict]:
    return json.loads(CACHE_FILE.read_text()) if CACHE_FILE.exists() else {}


def build_map(titles: list[str], verbose: bool = True) -> dict[str, dict]:
    """Classify any titles not yet in the cache. Returns the full map."""
    mapping = load_map()
    todo = sorted({t for t in titles if t and t not in mapping})
    for i in range(0, len(todo), BATCH):
        batch = todo[i:i + BATCH]
        if verbose:
            print(f"  classifying titles {i + 1}-{i + len(batch)} of {len(todo)}...")
        result = llm.structured(system=SYSTEM, prompt="\n".join(batch), schema=SCHEMA, effort="low")
        for row in result["titles"]:
            if row["title"] in batch:
                mapping[row["title"]] = {"role_family": row["role_family"], "seniority": row["seniority"]}
        missing = [t for t in batch if t not in mapping]
        if missing and verbose:
            print(f"  {len(missing)} titles were not returned; they stay unclassified.")
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    CACHE_FILE.write_text(json.dumps(dict(sorted(mapping.items())), indent=1))
    return mapping


def apply(people: pd.DataFrame, mapping: dict[str, dict] | None = None) -> pd.DataFrame:
    """Add role_family / seniority columns. Blank or unknown titles get 'Unknown'."""
    mapping = load_map() if mapping is None else mapping
    out = people.copy()
    out["role_family"] = out["jobtitle"].map(lambda t: mapping.get(t, {}).get("role_family", "Unknown"))
    out["seniority"] = out["jobtitle"].map(lambda t: mapping.get(t, {}).get("seniority", "Unknown"))
    out["seniority_rank"] = out["seniority"].map(SENIORITY_RANK).fillna(-1).astype(int)
    return out
