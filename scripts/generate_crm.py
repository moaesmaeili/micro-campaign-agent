"""Generate a synthetic HubSpot-style CRM for a fictional B2B SaaS, "Acme Analytics".

The data looks like a real CRM export (messy job titles, missing values, noise),
but known patterns are planted in it on purpose. Those patterns are written to
data/ground_truth/, which the agent is never allowed to read. Later we score the
agent on how many of the planted cohorts it finds on its own.

Usage:  uv run python scripts/generate_crm.py
Output: data/crm/*.csv            what the agent sees: companies, contacts, deals,
                                  tickets (with text), monthly product usage per
                                  feature, NPS responses with comments, CSM notes
        data/ground_truth/*       the answer key (hidden from the agent)
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

SEED = 42
TODAY = date(2026, 12, 1)  # fixed "today" so every run produces the same data
N_COMPANIES = 5000

ROOT = Path(__file__).resolve().parents[1]
CRM_DIR = ROOT / "data" / "crm"
TRUTH_DIR = ROOT / "data" / "ground_truth"

rng = np.random.default_rng(SEED)
rng2 = np.random.default_rng(SEED + 1)  # for the richer signals, so they never shift the core tables

# How many accounts get each planted pattern (account sets are disjoint).
PLANTS = {
    "plan_limit": 200,
    "cross_department": 150,
    "renewal_at_risk": 200,
    "expansion_ready": 300,
    "champion_left": 100,
    "silent_champion": 150,
    "onboarding_stall": 175,
    "advocacy": 225,
    "lost_expansion_winback": 125,
}

# --------------------------------------------------------------------------- vocab

INDUSTRY_SUFFIX = {
    "Software": ["Systems", "Cloud", "Labs", "Software", "Networks"],
    "Fintech": ["Capital", "Payments", "Bank", "Ledger"],
    "Healthcare": ["Health", "Clinic", "Care", "Bio"],
    "E-commerce": ["Commerce", "Retail", "Goods", "Shop"],
    "Logistics": ["Logistics", "Freight", "Supply", "Mobility"],
    "Manufacturing": ["Works", "Robotics", "Manufacturing", "Industries"],
    "Professional Services": ["Partners", "Group", "Advisory", "Consulting"],
    "Education": ["Learning", "Academy", "Education"],
    "Media": ["Media", "Studio", "Publishing"],
}
INDUSTRY_WEIGHTS = [0.24, 0.12, 0.1, 0.13, 0.1, 0.08, 0.1, 0.06, 0.07]
PREFIX = [
    "Blue", "North", "Bright", "Clear", "Iron", "Silver", "Cedar", "Summit", "Harbor",
    "Peak", "Nova", "Atlas", "Pine", "River", "Stone", "Swift", "True", "Open", "Prime",
    "Vertex", "Lumen", "Orbit", "Pixel", "Quanta", "Rally", "Signal", "Tandem", "Vista",
    "Wave", "Zenith", "Amber", "Beacon", "Cobalt", "Delta", "Ember", "Falcon", "Granite",
    "Maple", "Onyx", "Polar",
]
MID = ["", "point", "field", "line", "gate", "bridge", "path", "stack", "forge", "leaf"]
COUNTRIES = ["United States", "United Kingdom", "Germany", "Netherlands", "Canada",
             "France", "Australia", "Sweden"]
COUNTRY_WEIGHTS = [0.42, 0.14, 0.1, 0.07, 0.08, 0.07, 0.07, 0.05]

FIRST = [
    "Olivia", "Liam", "Emma", "Noah", "Ava", "Lucas", "Sofia", "Mateo", "Mia", "Ethan",
    "Amara", "Kenji", "Priya", "Arjun", "Leila", "Omar", "Hana", "Daniel", "Chloe", "Samuel",
    "Fatima", "Jonas", "Elena", "Marco", "Aisha", "Tomas", "Nina", "Ravi", "Grace", "Felix",
    "Zara", "Diego", "Ingrid", "Yusuf", "Mei", "Lars", "Camila", "Andre", "Sara", "Victor",
    "Nora", "Kofi", "Julia", "Hugo", "Layla", "Ben", "Isla", "Dev", "Maya", "Oscar",
]
LAST = [
    "Smith", "Johnson", "Garcia", "Muller", "Rossi", "Kim", "Patel", "Nguyen", "Silva",
    "Jansen", "Andersson", "Dubois", "Kowalski", "Tanaka", "Okafor", "Haddad", "Cohen",
    "Brown", "Lopez", "Schmidt", "Novak", "Larsen", "Chen", "Singh", "Ali", "Moreau",
    "Fischer", "Bakker", "Walsh", "Romano", "Reyes", "Ivanova", "Mensah", "Sato", "Kaur",
    "Berg", "Lindqvist", "Taylor", "Wright", "Hughes",
]
CSMS = ["Rachel Ortiz", "Tom Becker", "Ama Owusu", "Lena Vogel", "Sam Carter",
        "Yuki Mori", "Priya Shah", "Diego Ramos"]
ACCOUNT_MANAGERS = ["Chris Doyle", "Nadia Petrov", "Alex Kim", "Joe Martins", "Ines Costa"]

PLAN_PRICE = {"Starter": 25, "Growth": 45, "Pro": 70, "Enterprise": 95}
PLAN_SEAT_CAP = {"Starter": 10, "Growth": 50, "Pro": 10_000, "Enterprise": 10_000}
LIMIT_FEATURES = ["api_calls", "dashboards", "data_sources"]

SENIORITY_RANK = {"IC": 0, "Manager": 1, "Director": 2, "VP": 3, "C-level": 4}

# Real CRMs hold free-text titles. The true (role_family, seniority) is hidden in
# ground truth; the agent has to infer it from titles like these.
TITLES = {
    "Operations": {
        "IC": ["Operations Specialist", "Operations Analyst", "Ops Associate", "Business Operations Analyst"],
        "Manager": ["Operations Manager", "Ops Manager", "Manager, Business Operations", "Senior Operations Manager"],
        "Director": ["Director of Operations", "Director, Operations", "Head of Operations", "Ops Director"],
        "VP": ["VP Operations", "VP, Operations", "Vice President of Operations", "VP Ops"],
        "C-level": ["COO", "Chief Operating Officer"],
    },
    "Marketing": {
        "IC": ["Marketing Specialist", "Growth Marketer", "Marketing Coordinator", "Content Marketing Specialist"],
        "Manager": ["Marketing Manager", "Demand Gen Manager", "Lifecycle Marketing Manager"],
        "Director": ["Director of Marketing", "Head of Marketing", "Head of Growth", "Marketing Director"],
        "VP": ["VP Marketing", "VP of Marketing", "Vice President, Marketing", "VP Growth"],
        "C-level": ["CMO", "Chief Marketing Officer"],
    },
    "Sales": {
        "IC": ["Account Executive", "Sales Development Rep", "SDR", "Sales Representative"],
        "Manager": ["Sales Manager", "AE Team Lead", "Regional Sales Manager"],
        "Director": ["Director of Sales", "Head of Sales", "Sales Director"],
        "VP": ["VP Sales", "VP of Sales", "Vice President Sales"],
        "C-level": ["CRO", "Chief Revenue Officer"],
    },
    "Finance": {
        "IC": ["Financial Analyst", "Accountant", "FP&A Analyst"],
        "Manager": ["Finance Manager", "Controller", "Accounting Manager"],
        "Director": ["Director of Finance", "Head of Finance", "Finance Director"],
        "VP": ["VP Finance", "VP, Finance"],
        "C-level": ["CFO", "Chief Financial Officer"],
    },
    "IT": {
        "IC": ["Systems Administrator", "IT Specialist", "Data Engineer", "Analytics Engineer"],
        "Manager": ["IT Manager", "Data Team Lead", "Engineering Manager"],
        "Director": ["Director of IT", "Head of Data", "Director, Data & Analytics"],
        "VP": ["VP Engineering", "VP of IT", "VP Data"],
        "C-level": ["CTO", "CIO", "Chief Data Officer"],
    },
    "Product": {
        "IC": ["Product Manager", "Product Analyst", "Associate Product Manager"],
        "Manager": ["Senior Product Manager", "Group Product Manager", "Product Lead"],
        "Director": ["Director of Product", "Head of Product"],
        "VP": ["VP Product", "VP of Product"],
        "C-level": ["CPO", "Chief Product Officer"],
    },
    "Customer Success": {
        "IC": ["Customer Success Manager", "Support Specialist", "Customer Success Associate"],
        "Manager": ["CS Team Lead", "Support Manager", "Customer Success Team Manager"],
        "Director": ["Director of Customer Success", "Head of Customer Success", "Head of Support"],
        "VP": ["VP Customer Success", "VP, Customer Experience"],
        "C-level": ["Chief Customer Officer"],
    },
    "Executive": {
        "VP": ["President", "Managing Director", "General Manager"],
        "C-level": ["CEO", "Founder & CEO", "Co-Founder", "Owner"],
    },
}
CHAMPION_FAMILIES = ["Operations", "Marketing", "Sales", "Product", "Customer Success", "IT"]
OTHER_FAMILIES = ["Operations", "Marketing", "Sales", "Finance", "IT", "Product",
                  "Customer Success", "Executive"]
OTHER_FAMILY_WEIGHTS = [0.18, 0.17, 0.17, 0.08, 0.14, 0.12, 0.1, 0.04]

TICKET_SUBJECTS = {
    "bug": ["Dashboard not loading", "Export fails for large reports", "Sync error with data source"],
    "how_to": ["How do I set up alerts?", "Question about user permissions", "Help connecting our warehouse"],
    "billing": ["Invoice question", "Update billing contact"],
    "integration": ["Salesforce sync stopped", "API rate limit errors"],
    "performance": ["Reports are slow", "Queries timing out"],
}

# Richer signals: what a CSM would actually see in the product and in conversations.
FEATURES = ["dashboards", "reports", "alerts", "data sources", "API", "sharing"]
FEATURE_WEIGHT = {"dashboards": 1.0, "reports": 0.7, "alerts": 0.35, "data sources": 0.15, "API": 0.5, "sharing": 0.3}
LIMIT_TO_FEATURE = {"api_calls": "API", "dashboards": "dashboards", "data_sources": "data sources"}
MONTHS = [f"2026-{m:02d}" for m in range(6, 12)]  # six complete months before TODAY

TICKET_BODIES = {
    "Dashboard not loading": ["The main KPI dashboard spins forever since this morning.",
                              "Our exec dashboard shows a blank page for half the team."],
    "Export fails for large reports": ["CSV export times out for anything over 50k rows.",
                                       "Monthly board report export fails every time."],
    "Sync error with data source": ["Our Postgres source stopped syncing two days ago.",
                                    "Sync shows 'credentials expired' but nothing changed on our side."],
    "How do I set up alerts?": ["We want an alert when weekly signups drop. Where do we start?",
                                "Can alerts go to a Slack channel instead of email?"],
    "Question about user permissions": ["How do we give finance view-only access to one dashboard?",
                                        "Can we limit who edits shared dashboards?"],
    "Help connecting our warehouse": ["Trying to connect Snowflake, which role does Acme need?",
                                      "BigQuery connection fails with a permissions error."],
    "Invoice question": ["The last invoice shows more seats than we have.", "Can we get invoices in EUR?"],
    "Update billing contact": ["Please send invoices to our new finance lead.", "Billing contact has changed."],
    "Salesforce sync stopped": ["Opportunity data hasn't updated since Monday.",
                                "Salesforce sync errors on custom fields."],
    "API rate limit errors": ["Getting 429s from the API during our nightly job.",
                              "Our integration hits rate limits at month-end."],
    "Reports are slow": ["Reports take over a minute to load for the whole team.",
                         "The weekly report got much slower this month."],
    "Queries timing out": ["Queries over 90 days of data time out.", "Ad-hoc queries fail with a timeout error."],
}

NPS_PRAISE = ["The {f} save my team hours every week.", "We run our weekly business review straight from Acme.",
              "Onboarding was smooth and our CSM is quick to help.", "Easy for non-analysts to find answers.",
              "Replaced a pile of spreadsheets for us."]
NPS_PASSIVE = ["Good product, but exports are slow for big reports.", "Solid, though we'd like more alert options.",
               "Works well. Pricing gets steep as we add seats.", "Useful, but the learning curve for new hires is real.",
               "Fine for dashboards, less so for ad-hoc questions."]
NPS_DETRACT = {
    "support_heavy": ["Too many sync issues lately and support takes days to respond.",
                      "Reports keep breaking and we spend more time on tickets than insights."],
    "inactive": ["Hard to get the wider team to use it.", "We don't really know who owns it internally anymore."],
    "plan_limit": ["We keep hitting the {limit} limit at the worst moments."],
    "onboarding_stall": ["Setup was harder than expected and we're not live yet."],
    "default": ["Setup was harder than expected.", "Not sure we're getting the value we pay for."],
}

GENERIC_NOTES = [
    "Quarterly check-in. Team happy with dashboards, asked for training for new hires.",
    "Asked whether SSO is on the roadmap for next year.",
    "Walked through alert setup with their ops lead.",
    "They're consolidating BI tools next year; Acme is one of two left.",
    "Shared tips on scheduling reports to Slack. Positive call.",
    "New VP joined on their side; intro meeting requested.",
    "Discussed connecting their warehouse; IT owns the next step.",
]

# --------------------------------------------------------------------------- helpers


def pick(options, p=None):
    return options[rng.choice(len(options), p=p)]


def days_ago(n: int) -> date:
    return TODAY - timedelta(days=int(n))


def shift_years(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # Feb 29
        return d.replace(year=d.year + years, day=28)


def next_anniversary(start: date) -> date:
    years = 1
    while (r := shift_years(start, years)) <= TODAY:
        years += 1
    return r


def employee_band(n: int) -> str:
    for upper, label in [(50, "1-49"), (200, "50-199"), (500, "200-499"), (1000, "500-999")]:
        if n < upper:
            return label
    return "1000+"


def pick_plan(employees: int) -> str:
    plans = ["Starter", "Growth", "Pro", "Enterprise"]
    if employees < 50:
        p = [0.55, 0.35, 0.10, 0.0]
    elif employees < 200:
        p = [0.20, 0.45, 0.30, 0.05]
    elif employees < 1000:
        p = [0.05, 0.30, 0.45, 0.20]
    else:
        p = [0.0, 0.10, 0.40, 0.50]
    return pick(plans, p)


def make_title(family: str, seniority: str) -> str:
    r = rng.random()
    if r < 0.04:
        return ""  # missing title, as in every real CRM
    title = pick(TITLES[family][seniority])
    if r < 0.12:
        title = title.lower()
    elif r < 0.17:
        title += pick([" (EMEA)", " - North America", " | Remote", ", APAC"])
    return title


# --------------------------------------------------------------------------- companies


def make_companies() -> pd.DataFrame:
    names: set[str] = set()
    rows = []
    industries = list(INDUSTRY_SUFFIX)
    while len(rows) < N_COMPANIES:
        industry = pick(industries, INDUSTRY_WEIGHTS)
        name = f"{pick(PREFIX)}{pick(MID)} {pick(INDUSTRY_SUFFIX[industry])}"
        if name in names:
            continue
        names.add(name)

        employees = int(np.clip(np.exp(rng.normal(5.0, 1.1)), 12, 8000))
        plan = pick_plan(employees)
        seats = int(np.clip(employees * rng.uniform(0.04, 0.2), 3, PLAN_SEAT_CAP[plan]))
        tenure = int(rng.integers(45, 5 * 365))
        metered = plan in ("Starter", "Growth")
        nps = np.nan if rng.random() < 0.35 else int(
            rng.choice(11, p=[.01, .01, .02, .03, .04, .07, .14, .22, .22, .14, .10]))
        rows.append({
            "hs_object_id": 10_000 + len(rows),
            "name": name,
            "domain": name.lower().replace(" ", "") + ".example",
            "industry": industry,
            "numberofemployees": employees,
            "country": pick(COUNTRIES, COUNTRY_WEIGHTS),
            "plan_tier": plan,
            "seats_purchased": seats,
            "seat_ratio": rng.uniform(0.45, 0.88),
            "mrr": round(seats * PLAN_PRICE[plan] * rng.uniform(0.9, 1.1)),
            "tenure_days": tenure,
            "login_days": int(rng.integers(0, 15)),
            "key_features_adopted": int(rng.integers(2, 7)),
            "usage_pct_of_limit": round(rng.uniform(15, 78), 1) if metered else np.nan,
            "limit_feature": pick(LIMIT_FEATURES) if metered else "",
            "health_score": int(rng.integers(50, 83)),
            "nps_score": nps,
            "csm_owner": pick(CSMS),
            "account_manager": pick(ACCOUNT_MANAGERS),
        })
    df = pd.DataFrame(rows)
    df["contract_start_date"] = [days_ago(t) for t in df["tenure_days"]]
    df["renewal_date"] = [next_anniversary(s) for s in df["contract_start_date"]]
    df["n_contacts"] = [
        int(np.clip(1.5 + np.log(e) / 2.2 + rng.integers(0, 2), 2, 8)) for e in df["numberofemployees"]
    ]
    return df


def choose_plants(co: pd.DataFrame) -> dict[str, list[int]]:
    """Pick disjoint sets of account row-indexes for each planted pattern."""
    remaining = list(rng.permutation(len(co)))
    plants: dict[str, list[int]] = {}

    def take(key: str, ok=lambda i: True):
        chosen = [i for i in remaining if ok(i)][: PLANTS[key]]
        for i in chosen:
            remaining.remove(i)
        plants[key] = chosen

    # Constrained patterns first, so they get first pick of eligible accounts.
    take("plan_limit", lambda i: co.at[i, "plan_tier"] in ("Starter", "Growth"))
    take("cross_department", lambda i: co.at[i, "numberofemployees"] >= 200 and co.at[i, "n_contacts"] >= 3)
    for key in ["renewal_at_risk", "expansion_ready", "champion_left", "silent_champion",
                "onboarding_stall", "advocacy", "lost_expansion_winback"]:
        take(key)
    return plants


def apply_company_plants(co: pd.DataFrame, plants: dict[str, list[int]]) -> dict[int, str]:
    """Overwrite account fields so planted accounts really have their pattern.
    Returns the hidden sub-type for patterns that have one (used later for scoring)."""
    subtype: dict[int, str] = {}

    for i in plants["renewal_at_risk"]:
        renewal = TODAY + timedelta(days=int(rng.integers(60, 91)))
        start = shift_years(renewal, -int(rng.integers(1, 4)))
        co.at[i, "tenure_days"] = (TODAY - start).days
        signal = pick(["inactive", "support_heavy", "both"], [0.4, 0.4, 0.2])
        subtype[i] = signal
        if signal in ("inactive", "both"):
            co.at[i, "login_days"] = int(rng.integers(21, 61))
        co.at[i, "health_score"] = int(rng.integers(35, 61))

    for i in plants["expansion_ready"]:
        co.at[i, "seat_ratio"] = rng.uniform(0.9, 1.0)
        co.at[i, "health_score"] = int(rng.integers(75, 93))

    for i in plants["silent_champion"]:
        co.at[i, "health_score"] = int(rng.integers(62, 86))

    for i in plants["plan_limit"]:
        co.at[i, "usage_pct_of_limit"] = round(rng.uniform(80, 100), 1)

    for i in plants["onboarding_stall"]:
        co.at[i, "tenure_days"] = int(rng.integers(30, 91))
        stall = pick(["low_adoption", "low_seats", "both"], [0.4, 0.4, 0.2])
        subtype[i] = stall
        if stall in ("low_adoption", "both"):
            co.at[i, "key_features_adopted"] = int(rng.integers(0, 2))
        if stall in ("low_seats", "both"):
            co.at[i, "seat_ratio"] = rng.uniform(0.1, 0.35)
        co.at[i, "health_score"] = int(rng.integers(40, 66))

    for i in plants["advocacy"]:
        co.at[i, "tenure_days"] = int(rng.integers(730, 5 * 365))
        co.at[i, "health_score"] = int(rng.integers(85, 99))
        co.at[i, "nps_score"] = int(pick([9, 10]))

    # Recompute derived fields after edits.
    co["contract_start_date"] = [days_ago(t) for t in co["tenure_days"]]
    co["renewal_date"] = [next_anniversary(s) for s in co["contract_start_date"]]
    co["seats_active"] = np.maximum(1, (co["seats_purchased"] * co["seat_ratio"]).round()).astype(int)
    # Rounding can drop small accounts below 90%; planted ones must really be at 90%+.
    for i in plants["expansion_ready"]:
        co.at[i, "seats_active"] = max(co.at[i, "seats_active"], int(np.ceil(0.9 * co.at[i, "seats_purchased"])))
    co["last_login_date"] = [days_ago(d) for d in co["login_days"]]
    return subtype


# --------------------------------------------------------------------------- contacts


def make_contacts(co: pd.DataFrame, plants: dict[str, list[int]]) -> pd.DataFrame:
    cross_dept = set(plants["cross_department"])
    used_emails: set[str] = set()
    rows = []

    for i, c in co.iterrows():
        n = int(c["n_contacts"])
        champ_family = pick(CHAMPION_FAMILIES)
        for k in range(n):
            if k == 0:  # champion
                family = champ_family
                levels = ["Manager", "Director", "VP"] + (["C-level"] if c["numberofemployees"] < 50 else [])
                p = [0.45, 0.4, 0.15] if len(levels) == 3 else [0.35, 0.35, 0.15, 0.15]
                seniority = pick(levels, p)
            elif k == 1 and i not in cross_dept:  # billing contact
                family = pick(["Finance", "Executive"], [0.65, 0.35])
                seniority = (pick(["Manager", "Director", "VP", "C-level"], [0.3, 0.35, 0.15, 0.2])
                             if family == "Finance" else pick(["VP", "C-level"], [0.3, 0.7]))
            else:
                family = champ_family if i in cross_dept else pick(OTHER_FAMILIES, OTHER_FAMILY_WEIGHTS)
                if family == "Executive":
                    seniority = pick(["VP", "C-level"], [0.4, 0.6])
                elif k == 1:  # billing contact in a single-department account
                    seniority = pick(["Director", "VP"], [0.6, 0.4])
                else:
                    seniority = pick(["IC", "Manager", "Director", "VP", "C-level"],
                                     [0.4, 0.3, 0.17, 0.09, 0.04])

            first, last = pick(FIRST), pick(LAST)
            email = f"{first}.{last}@{c['domain']}".lower()
            suffix = 2
            while email in used_emails:
                email = f"{first}.{last}{suffix}@{c['domain']}".lower()
                suffix += 1
            used_emails.add(email)

            # Engagement baseline: champions are engaged, others vary widely.
            if k == 0:
                open_days = int(rng.integers(0, 46))
            else:
                open_days = None if rng.random() < 0.2 else int(rng.integers(0, 200))

            status, status_days = "active", None
            if k > 0 and rng.random() < 0.06:
                status = pick(["bounced", "left"], [0.65, 0.35])
                status_days = int(rng.integers(10, 400))

            rows.append({
                "hs_object_id": 50_000 + len(rows),
                "associatedcompanyid": c["hs_object_id"],
                "_row": i, "_k": k,
                "firstname": first,
                "lastname": last,
                "email": email,
                "role_family": family,
                "seniority": seniority,
                "jobtitle": make_title(family, seniority),
                "is_champion": k == 0,
                "is_billing_contact": k == 1,
                "contact_status": status,
                "status_days": status_days,
                "open_days": open_days,
                "createdate": days_ago(int(rng.integers(5, max(6, c["tenure_days"] + 60)))),
                "lifecyclestage": "customer",
            })
    return pd.DataFrame(rows)


def apply_contact_plants(ct: pd.DataFrame, plants: dict[str, list[int]]) -> None:
    champ = ct["_k"] == 0

    left = ct["_row"].isin(plants["champion_left"])
    for idx in ct.index[left & champ]:
        ct.at[idx, "contact_status"] = pick(["bounced", "left"])
        ct.at[idx, "status_days"] = int(rng.integers(5, 86))
    # Everyone else at those accounts stays reachable.
    ct.loc[left & ~champ, ["contact_status", "status_days"]] = ["active", None]

    silent = ct["_row"].isin(plants["silent_champion"]) & champ
    for idx in ct.index[silent]:
        ct.at[idx, "open_days"] = int(rng.integers(61, 221))

    # Distractors: champions who left long ago (outside the 90-day window).
    planted_rows = {i for rows in plants.values() for i in rows}
    candidates = ct.index[champ & ~ct["_row"].isin(planted_rows)]
    for idx in rng.choice(candidates, size=15, replace=False):
        ct.at[idx, "contact_status"] = "bounced"
        ct.at[idx, "status_days"] = int(rng.integers(120, 400))

    # A bounced/left contact can't have opened email after they left.
    gone = ct["contact_status"] != "active"
    for idx in ct.index[gone]:
        sd = ct.at[idx, "status_days"]
        if ct.at[idx, "open_days"] is not None and not pd.isna(ct.at[idx, "open_days"]):
            ct.at[idx, "open_days"] = max(int(ct.at[idx, "open_days"]), int(sd) + int(rng.integers(3, 40)))

    # Derived engagement fields, HubSpot-style.
    opens, clicks, replies, o90, c90 = [], [], [], [], []
    for od in ct["open_days"]:
        if od is None or pd.isna(od):
            opens.append(None), clicks.append(None), replies.append(None), o90.append(0), c90.append(0)
            continue
        od = int(od)
        cd = od + int(rng.integers(0, 60)) if rng.random() < 0.5 else None
        rd = od + int(rng.integers(0, 90)) if rng.random() < 0.3 else None
        opens.append(days_ago(od))
        clicks.append(days_ago(cd) if cd is not None else None)
        replies.append(days_ago(rd) if rd is not None else None)
        o90.append(int(rng.poisson(3)) + 1 if od <= 90 else 0)
        c90.append(int(rng.poisson(1)) + 1 if cd is not None and cd <= 90 else 0)
    ct["hs_email_last_open_date"] = opens
    ct["hs_email_last_click_date"] = clicks
    ct["hs_email_last_reply_date"] = replies
    ct["emails_opened_90d"] = o90
    ct["emails_clicked_90d"] = c90
    ct["status_changed_date"] = [days_ago(int(d)) if d is not None and not pd.isna(d) else None
                                 for d in ct["status_days"]]


# --------------------------------------------------------------------------- deals & tickets


def make_deals(co: pd.DataFrame, plants: dict[str, list[int]]) -> pd.DataFrame:
    expansion_ready = set(plants["expansion_ready"])
    winback = set(plants["lost_expansion_winback"])
    rows = []

    def add(c, dealtype, stage, amount, closedate, reason=""):
        label = {"newbusiness": "New business", "renewal": "Renewal", "expansion": "Expansion"}[dealtype]
        rows.append({
            "hs_object_id": 90_000 + len(rows),
            "associatedcompanyid": c["hs_object_id"],
            "dealname": f"{c['name']} - {label}",
            "dealtype": dealtype,
            "dealstage": stage,
            "amount": int(round(amount, -2)),
            "closedate": closedate,
            "closed_lost_reason": reason,
            "pipeline": "default",
        })

    for i, c in co.iterrows():
        arr = c["mrr"] * 12
        add(c, "newbusiness", "closedwon", arr * rng.uniform(0.7, 1.0), c["contract_start_date"])
        years = 1
        while (ann := shift_years(c["contract_start_date"], years)) <= TODAY:
            add(c, "renewal", "closedwon", arr * rng.uniform(0.9, 1.0), ann)
            years += 1
        if (c["renewal_date"] - TODAY).days <= 120:
            add(c, "renewal", pick(["qualifiedtobuy", "presentationscheduled", "contractsent"]),
                arr, c["renewal_date"])

        tenure = int(c["tenure_days"])
        if i in winback:
            d = int(rng.integers(90, 181))
            add(c, "expansion", "closedlost", arr * rng.uniform(0.2, 0.6), days_ago(d),
                pick(["budget", "timing"]))
        elif rng.random() < 0.25 and tenure > 40:
            won = rng.random() < 0.6
            reason = "" if won else pick(["competitor", "no_need", "budget", "timing"])
            if reason in ("budget", "timing"):  # keep noise outside the playbook window
                windows = [(20, 86), (190, 700)]
                lo, hi = windows[int(rng.integers(0, 2))]
            else:
                lo, hi = 20, 700
            hi = min(hi, tenure - 1)
            if hi > lo:
                add(c, "expansion", "closedwon" if won else "closedlost",
                    arr * rng.uniform(0.2, 0.6), days_ago(int(rng.integers(lo, hi))), reason)

        if i not in expansion_ready and rng.random() < 0.06:
            add(c, "expansion", pick(["appointmentscheduled", "qualifiedtobuy", "decisionmakerboughtin"]),
                arr * rng.uniform(0.2, 0.5), TODAY + timedelta(days=int(rng.integers(15, 90))))
    return pd.DataFrame(rows)


def make_tickets(co: pd.DataFrame, plants: dict[str, list[int]], subtype: dict[int, str]) -> pd.DataFrame:
    rows = []

    def add(c, category, d, priority):
        rows.append({
            "hs_object_id": 200_000 + len(rows),
            "associatedcompanyid": c["hs_object_id"],
            "subject": (subject := pick(TICKET_SUBJECTS[category])),
            "content": TICKET_BODIES[subject][int(rng2.integers(0, len(TICKET_BODIES[subject])))],
            "category": category,
            "hs_ticket_priority": priority,
            "createdate": days_ago(d),
            "hs_pipeline_stage": "closed" if d > 14 and rng.random() < 0.85 else "open",
        })

    heavy = {i for i in plants["renewal_at_risk"] if subtype.get(i) in ("support_heavy", "both")}
    for i, c in co.iterrows():
        max_age = min(180, int(c["tenure_days"]))
        for _ in range(int(rng.poisson(0.8))):
            add(c, pick(list(TICKET_SUBJECTS)), int(rng.integers(0, max_age + 1)),
                pick(["LOW", "MEDIUM", "HIGH"], [0.5, 0.4, 0.1]))
        if i in heavy:
            for _ in range(int(rng.integers(3, 7))):
                add(c, pick(["bug", "performance", "integration"]), int(rng.integers(0, 90)),
                    pick(["MEDIUM", "HIGH"], [0.5, 0.5]))
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------- richer signals


def make_usage(co: pd.DataFrame, plants: dict[str, list[int]], subtype: dict[int, str]) -> pd.DataFrame:
    """Monthly events and active users per feature. Planted accounts get the trend their
    situation implies: inactive renewals fall off, expansion-ready accounts grow, etc."""
    role = {i: key for key, rows in plants.items() for i in rows}
    rows = []
    for i, c in co.iterrows():
        k = int(c["key_features_adopted"])
        order = ["dashboards"] + list(rng2.permutation([f for f in FEATURES if f != "dashboards"]))
        used = order[:max(k, 1)]  # an account with 0 features adopted still opens a dashboard now and then
        start_month = c["contract_start_date"].strftime("%Y-%m")
        plant, sub_ = role.get(i), subtype.get(i)
        drift = rng2.normal(0, 0.03)
        # Which feature moves, and how: (feature, total change over the last 3 months)
        focus, change = None, 0.0
        if plant == "renewal_at_risk":
            if sub_ in ("inactive", "both"):
                focus, change = "all", -rng2.uniform(0.4, 0.75)
            else:
                focus, change = pick_feature(used, ["reports", "data sources", "dashboards"]), -rng2.uniform(0.25, 0.5)
        elif plant == "expansion_ready":
            focus, change = "all", rng2.uniform(0.15, 0.45)
        elif plant == "plan_limit":
            f = LIMIT_TO_FEATURE.get(c["limit_feature"], "dashboards")
            if f not in used:
                used = used + [f]
            focus, change = f, rng2.uniform(0.3, 0.8)
        elif plant == "champion_left":
            focus, change = "all", -rng2.uniform(0.1, 0.35)
        elif plant == "advocacy":
            focus, change = "all", rng2.uniform(0.0, 0.2)
        for f in used:
            base = c["seats_active"] * rng2.uniform(2, 12) * FEATURE_WEIGHT[f] * (0.15 if k == 0 else 1)
            share = rng2.uniform(0.3, 0.9) * (0.2 if k == 0 else 1)
            for m, month in enumerate(MONTHS):
                if month < start_month:
                    continue
                factor = (1 + drift) ** m * rng2.uniform(0.92, 1.08)
                if focus in ("all", f) and m >= 3:
                    factor *= 1 + change * (m - 2) / 3
                rows.append({
                    "associatedcompanyid": c["hs_object_id"], "month": month, "feature": f,
                    "active_users": int(max(0, min(c["seats_active"], round(c["seats_active"] * share * min(factor, 1.3))))),
                    "events": int(max(0, round(base * factor))),
                })
    return pd.DataFrame(rows)


def pick_feature(used: list[str], prefer: list[str]) -> str:
    return next((f for f in prefer if f in used), used[0])


def make_nps(co: pd.DataFrame, ct: pd.DataFrame, plants: dict[str, list[int]], subtype: dict[int, str]) -> pd.DataFrame:
    """NPS responses with comments. The champion's answer is the account's score."""
    role = {i: key for key, rows in plants.items() for i in rows}
    rows = []
    for _, p in ct[ct["contact_status"] == "active"].iterrows():
        i = p["_row"]
        c = co.loc[i]
        if pd.isna(c["nps_score"]):
            continue
        if p["_k"] == 0:
            score = int(c["nps_score"])
        elif rng2.random() < 0.3:
            score = int(np.clip(c["nps_score"] + rng2.integers(-2, 2), 0, 10))
        else:
            continue
        comment = ""
        if rng2.random() < 0.65:
            if score >= 9:
                comment = NPS_PRAISE[int(rng2.integers(0, len(NPS_PRAISE)))].format(f="dashboards")
            elif score >= 7:
                comment = NPS_PASSIVE[int(rng2.integers(0, len(NPS_PASSIVE)))]
            else:
                key = subtype.get(i) if role.get(i) == "renewal_at_risk" else role.get(i)
                key = "support_heavy" if key == "both" else key
                pool = NPS_DETRACT.get(key or "default", NPS_DETRACT["default"])
                limit = str(c["limit_feature"]).replace("_", " ") or "usage"
                comment = pool[int(rng2.integers(0, len(pool)))].format(limit=limit)
        rows.append({
            "hs_object_id": 300_000 + len(rows), "contact_id": p["hs_object_id"],
            "associatedcompanyid": c["hs_object_id"], "score": score, "comment": comment,
            "submitted_date": days_ago(int(rng2.integers(5, 150))),
        })
    return pd.DataFrame(rows)


def make_notes(co: pd.DataFrame, ct: pd.DataFrame, plants: dict[str, list[int]], subtype: dict[int, str]) -> pd.DataFrame:
    """CSM notes: what customers said on calls. Planted accounts get notes that fit their situation."""
    role = {i: key for key, rows in plants.items() for i in rows}
    champs = ct[ct["_k"] == 0].set_index("_row")
    rows = []

    def add(c, d, kind, body):
        rows.append({"hs_object_id": 400_000 + len(rows), "associatedcompanyid": c["hs_object_id"],
                     "created_date": days_ago(d), "author": c["csm_owner"], "note_type": kind, "body": body})

    for i, c in co.iterrows():
        for _ in range(int(rng2.integers(0, 3)) if rng2.random() < 0.55 else 0):
            add(c, int(rng2.integers(15, 200)), pick_list(["call", "meeting", "email"]),
                GENERIC_NOTES[int(rng2.integers(0, len(GENERIC_NOTES)))])
        plant, sub_, champ = role.get(i), subtype.get(i), champs.loc[i]
        limit = str(c["limit_feature"]).replace("_", " ")
        planted = {
            "renewal_at_risk": {
                "inactive": "Usage dropped after their analytics lead went on leave. Nobody clearly owns the dashboards now.",
                "support_heavy": "Frustrated about repeated sync and report issues. Escalated to engineering; they want a fix before renewal.",
                "both": "Low usage and several open issues. Finance asked for a usage summary before the budget review.",
            }.get(sub_, ""),
            "expansion_ready": "A new team is joining in Q1. Asked how adding seats works mid-contract.",
            "champion_left": f"{champ['firstname']} mentioned they're moving on soon. No successor named yet.",
            "plan_limit": f"Mentioned they keep bumping into the {limit} limit around month-end reporting.",
            "onboarding_stall": "Kickoff done, but connecting their data source is still pending on their side.",
            "advocacy": "Said Acme replaced most of their reporting spreadsheets. Open to talking to peers.",
            "lost_expansion_winback": "Expansion paused. Asked us to revisit after their new budget is set.",
            "silent_champion": "Main contact hasn't replied in a while, but other users are active.",
        }.get(plant, "")
        if planted:
            d = int(rng2.integers(100, 140)) if plant == "champion_left" else int(rng2.integers(7, 75))
            add(c, d, "call", planted)
    return pd.DataFrame(rows)


def pick_list(options: list[str]) -> str:
    return options[int(rng2.integers(0, len(options)))]


# --------------------------------------------------------------------------- ground truth


def compute_truth(co: pd.DataFrame, ct: pd.DataFrame, deals: pd.DataFrame,
                  tickets: pd.DataFrame) -> dict[str, dict]:
    """Apply each playbook's rule to the final data, using the TRUE roles.
    This is the answer key the agent is scored against."""
    co = co.copy()
    co["renewal_days"] = [(r - TODAY).days for r in co["renewal_date"]]
    t90 = tickets[tickets["createdate"] >= days_ago(90)].groupby("associatedcompanyid").size()
    co["tickets_90d"] = co["hs_object_id"].map(t90).fillna(0).astype(int)
    co["ratio"] = co["seats_active"] / co["seats_purchased"]

    exp = deals[deals["dealtype"] == "expansion"]
    open_exp = set(exp[~exp["dealstage"].isin(["closedwon", "closedlost"])]["associatedcompanyid"])
    lost = exp[(exp["dealstage"] == "closedlost") & exp["closed_lost_reason"].isin(["budget", "timing"])]
    lost_days = lost["closedate"].map(lambda d: (TODAY - d).days)
    winback_ids = set(lost[(lost_days >= 90) & (lost_days <= 180)]["associatedcompanyid"])

    active = ct[ct["contact_status"] == "active"]
    senior = active["seniority"].map(SENIORITY_RANK) >= SENIORITY_RANK["Director"]
    manager_up = active["seniority"].map(SENIORITY_RANK) >= SENIORITY_RANK["Manager"]
    champ = ct[ct["is_champion"]].set_index("associatedcompanyid")
    families = active.groupby("associatedcompanyid")["role_family"].agg(["nunique", "size"])

    def open_days_of(cid):
        d = champ.at[cid, "hs_email_last_open_date"]
        return None if d is None or pd.isna(d) else (TODAY - d).days

    rules = {
        "renewal_at_risk": co[co["renewal_days"].between(60, 90)
                              & ((co["login_days"] >= 21) | (co["tickets_90d"] >= 3))],
        "expansion_ready": co[(co["ratio"] >= 0.9) & (co["health_score"] >= 75)
                              & ~co["hs_object_id"].isin(open_exp)],
        "champion_left": co[co["hs_object_id"].map(
            lambda cid: champ.at[cid, "contact_status"] != "active"
            and champ.at[cid, "status_days"] is not None and champ.at[cid, "status_days"] <= 90)],
        "silent_champion": co[(co["health_score"] >= 60) & co["hs_object_id"].map(
            lambda cid: champ.at[cid, "contact_status"] == "active"
            and ((od := open_days_of(cid)) is None or od > 60))],
        "plan_limit": co[co["plan_tier"].isin(["Starter", "Growth"]) & (co["usage_pct_of_limit"] >= 80)],
        "onboarding_stall": co[co["tenure_days"].between(30, 90)
                               & ((co["key_features_adopted"] < 2) | (co["ratio"] < 0.4))],
        "advocacy": co[(co["tenure_days"] >= 730) & (co["health_score"] >= 85) & (co["nps_score"] >= 9)],
        "lost_expansion_winback": co[co["hs_object_id"].isin(winback_ids)],
        "cross_department": co[(co["numberofemployees"] >= 200) & co["hs_object_id"].map(
            lambda cid: cid in families.index and families.at[cid, "nunique"] == 1
            and families.at[cid, "size"] >= 2)],
    }

    # Who at each qualifying account should get the email.
    recipients = {
        "renewal_at_risk": active[active["is_champion"] | active["is_billing_contact"] | senior],
        "expansion_ready": active[senior | active["is_billing_contact"]],
        "silent_champion": active[active["is_champion"]],
        "plan_limit": active[active["is_champion"] | senior],
        "onboarding_stall": active[active["is_champion"] | manager_up],
        "advocacy": active[active["is_champion"]],
        "lost_expansion_winback": active[senior],
        "cross_department": active[active["is_champion"]],
        # The next most senior reachable person replaces the champion.
        "champion_left": active.assign(rank=active["seniority"].map(SENIORITY_RANK))
                               .sort_values(["rank", "hs_object_id"], ascending=[False, True])
                               .groupby("associatedcompanyid").head(1),
    }

    truth = {}
    for key, accounts in rules.items():
        ids = set(accounts["hs_object_id"])
        people = recipients[key][recipients[key]["associatedcompanyid"].isin(ids)]
        truth[key] = {
            "account_ids": sorted(int(x) for x in ids),
            "contact_ids": sorted(int(x) for x in people["hs_object_id"]),
            "arr_at_stake": int(accounts["mrr"].sum() * 12),
        }
    return truth


RESPONSE_MODEL = {
    "_note": "Hidden from the agent. Used in phase 3 to simulate replies, so we can "
             "test whether the agent learns which angles work for which people.",
    "base_reply_rate": 0.03,
    "affinities": [
        {"when": {"role_family": "Operations", "employee_band": "200-499"}, "angle": "peer_proof", "multiplier": 3.0},
        {"when": {"role_family": "Finance"}, "angle": "roi_framing", "multiplier": 2.5},
        {"when": {"seniority": "C-level"}, "angle": "value_recap", "multiplier": 2.0},
        {"when": {"seniority": "IC"}, "angle": "feedback_ask", "multiplier": 2.2},
        {"when": {"role_family": "IT"}, "angle": "capacity_warning", "multiplier": 2.0},
        {"when": {"role_family": "Sales"}, "angle": "roi_framing", "multiplier": 1.8},
        {"when": {"role_family": "Marketing"}, "angle": "peer_proof", "multiplier": 0.6},
    ],
    "modifiers": {
        "sent_by_csm_and_account_has_open_tickets": 1.5,
        "generic_copy": 0.5,
        "contact_does_not_fit_cohort": 0.4,
    },
}


# --------------------------------------------------------------------------- main


def main() -> None:
    co = make_companies()
    plants = choose_plants(co)
    subtype = apply_company_plants(co, plants)
    ct = make_contacts(co, plants)
    apply_contact_plants(ct, plants)
    deals = make_deals(co, plants)
    tickets = make_tickets(co, plants, subtype)
    truth = compute_truth(co, ct, deals, tickets)
    usage = make_usage(co, plants, subtype)
    nps = make_nps(co, ct, plants, subtype)
    notes = make_notes(co, ct, plants, subtype)

    CRM_DIR.mkdir(parents=True, exist_ok=True)
    TRUTH_DIR.mkdir(parents=True, exist_ok=True)

    company_cols = ["hs_object_id", "name", "domain", "industry", "numberofemployees", "country",
                    "plan_tier", "seats_purchased", "seats_active", "mrr", "contract_start_date",
                    "renewal_date", "last_login_date", "key_features_adopted", "usage_pct_of_limit",
                    "limit_feature", "health_score", "nps_score", "csm_owner", "account_manager"]
    contact_cols = ["hs_object_id", "associatedcompanyid", "firstname", "lastname", "email", "jobtitle",
                    "is_champion", "is_billing_contact", "contact_status", "status_changed_date",
                    "createdate", "lifecyclestage", "hs_email_last_open_date", "hs_email_last_click_date",
                    "hs_email_last_reply_date", "emails_opened_90d", "emails_clicked_90d"]
    out = co[company_cols].copy()
    out["nps_score"] = out["nps_score"].astype("Int64")
    out.to_csv(CRM_DIR / "companies.csv", index=False)
    ct[contact_cols].to_csv(CRM_DIR / "contacts.csv", index=False)
    deals.to_csv(CRM_DIR / "deals.csv", index=False)
    tickets.to_csv(CRM_DIR / "tickets.csv", index=False)
    usage.to_csv(CRM_DIR / "usage_monthly.csv", index=False)
    nps.to_csv(CRM_DIR / "nps_responses.csv", index=False)
    notes.to_csv(CRM_DIR / "notes.csv", index=False)

    # ---- answer key (never shown to the agent)
    ct[["hs_object_id", "jobtitle", "role_family", "seniority"]].to_csv(
        TRUTH_DIR / "contact_roles.csv", index=False)
    row_to_id = co["hs_object_id"].to_dict()
    for key, rows in plants.items():
        truth[key]["planted_account_ids"] = sorted(int(row_to_id[i]) for i in rows)
    truth["_subtypes"] = {str(row_to_id[i]): s for i, s in subtype.items()}
    truth["_meta"] = {"seed": SEED, "today": TODAY.isoformat()}
    (TRUTH_DIR / "playbook_truth.json").write_text(json.dumps(truth, indent=2))
    (TRUTH_DIR / "response_model.json").write_text(json.dumps(RESPONSE_MODEL, indent=2))

    # ---- summary
    print(f"companies {len(co):,}  contacts {len(ct):,}  deals {len(deals):,}  tickets {len(tickets):,}")
    print(f"usage rows {len(usage):,}  NPS responses {len(nps):,} ({(nps['comment'] != '').sum():,} with comments)"
          f"  CSM notes {len(notes):,}")
    print(f"total ARR ${co['mrr'].sum() * 12:,.0f}\n")
    print(f"{'playbook':<24}{'planted':>8}{'qualify':>9}{'contacts':>10}{'ARR at stake':>16}")
    for key in PLANTS:
        t = truth[key]
        print(f"{key:<24}{len(t['planted_account_ids']):>8}{len(t['account_ids']):>9}"
              f"{len(t['contact_ids']):>10}{t['arr_at_stake']:>16,}")


if __name__ == "__main__":
    main()
