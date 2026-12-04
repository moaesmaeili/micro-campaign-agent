"""Load the CRM export and derive the signals playbooks need.

Everything here is plain code. The LLM never touches raw rows.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property

import numpy as np
import pandas as pd

from .config import CRM_DIR, TODAY

TODAY_TS = pd.Timestamp(TODAY)


def _days_since(col: pd.Series) -> pd.Series:
    return (TODAY_TS - pd.to_datetime(col)).dt.days


def _band(values: pd.Series, edges: list[float], labels: list[str]) -> pd.Series:
    return pd.cut(values, bins=[-np.inf, *edges, np.inf], labels=labels, right=False).astype(str)


@dataclass
class CRM:
    companies: pd.DataFrame
    contacts: pd.DataFrame
    deals: pd.DataFrame
    tickets: pd.DataFrame

    @classmethod
    def load(cls) -> "CRM":
        read = lambda name: pd.read_csv(CRM_DIR / f"{name}.csv")
        return cls(read("companies"), read("contacts"), read("deals"), read("tickets"))

    @cached_property
    def accounts(self) -> pd.DataFrame:
        """One row per company with derived lifecycle signals."""
        co = self.companies.copy()
        co["arr"] = co["mrr"] * 12
        co["days_to_renewal"] = -_days_since(co["renewal_date"])
        co["days_since_login"] = _days_since(co["last_login_date"])
        co["tenure_days"] = _days_since(co["contract_start_date"])
        co["seat_utilization"] = (co["seats_active"] / co["seats_purchased"]).round(3)

        t = self.tickets.assign(age=_days_since(self.tickets["createdate"]))
        recent = t[t["age"] <= 90]
        co["tickets_90d"] = co["hs_object_id"].map(recent.groupby("associatedcompanyid").size()).fillna(0).astype(int)
        co["open_tickets"] = co["hs_object_id"].map(
            t[t["hs_pipeline_stage"] == "open"].groupby("associatedcompanyid").size()).fillna(0).astype(int)
        co["top_ticket_category"] = co["hs_object_id"].map(
            recent.groupby("associatedcompanyid")["category"].agg(lambda s: s.mode().iat[0]))

        exp = self.deals[self.deals["dealtype"] == "expansion"].assign(age=_days_since(self.deals["closedate"]))
        is_open = ~exp["dealstage"].isin(["closedwon", "closedlost"])
        co["has_open_expansion"] = co["hs_object_id"].isin(exp[is_open]["associatedcompanyid"])
        lost = exp[(exp["dealstage"] == "closedlost")].sort_values("age")
        last_lost = lost.groupby("associatedcompanyid").first()
        co["lost_expansion_days_ago"] = co["hs_object_id"].map(last_lost["age"])
        co["lost_expansion_reason"] = co["hs_object_id"].map(last_lost["closed_lost_reason"])

        champ = self.contacts[self.contacts["is_champion"]].set_index("associatedcompanyid")
        co["champion_status"] = co["hs_object_id"].map(champ["contact_status"])
        co["champion_status_days"] = co["hs_object_id"].map(_days_since(champ["status_changed_date"]))
        co["champion_days_since_open"] = co["hs_object_id"].map(_days_since(champ["hs_email_last_open_date"]))

        # Bands used as similarity features.
        co["employee_band"] = _band(co["numberofemployees"], [50, 200, 500, 1000],
                                    ["1-49", "50-199", "200-499", "500-999", "1000+"])
        co["tenure_band"] = _band(co["tenure_days"], [365, 730, 1095], ["<1y", "1-2y", "2-3y", "3y+"])
        co["renewal_window"] = _band(co["days_to_renewal"], [60, 91, 181], ["<60d", "60-90d", "91-180d", "180d+"])
        inactive = co["days_since_login"] >= 21
        heavy = co["tickets_90d"] >= 3
        co["cooling_signal"] = np.select([inactive & heavy, inactive, heavy], ["both", "inactive", "support_heavy"], "none")
        low_adopt = co["key_features_adopted"] < 2
        low_seats = co["seat_utilization"] < 0.4
        co["stall_type"] = np.select([low_adopt & low_seats, low_adopt, low_seats], ["both", "low_adoption", "low_seats"], "none")
        return co

    @cached_property
    def people(self) -> pd.DataFrame:
        """One row per contact, joined with its account's signals."""
        ct = self.contacts.copy()
        ct["days_since_open"] = _days_since(ct["hs_email_last_open_date"])
        ct["jobtitle"] = ct["jobtitle"].fillna("")
        acc = self.accounts.rename(columns={"hs_object_id": "associatedcompanyid", "name": "company"})
        return ct.merge(acc.drop(columns=["domain"]), on="associatedcompanyid", how="left")

    def overview(self) -> dict:
        a, p = self.accounts, self.people
        return {
            "accounts": len(a),
            "contacts": len(p),
            "total_arr": int(a["arr"].sum()),
            "plans": a["plan_tier"].value_counts().to_dict(),
            "industries": a["industry"].value_counts().to_dict(),
            "data_quality": {
                "contacts_blank_title_pct": round((p["jobtitle"] == "").mean() * 100, 1),
                "contacts_unreachable_pct": round((p["contact_status"] != "active").mean() * 100, 1),
                "contacts_never_opened_pct": round(p["hs_email_last_open_date"].isna().mean() * 100, 1),
                "accounts_with_nps_pct": round(a["nps_score"].notna().mean() * 100, 1),
                "usage_fields_available": ["seats_active", "last_login_date", "key_features_adopted",
                                           "usage_pct_of_limit", "health_score"],
            },
        }
