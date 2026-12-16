"""Shared state of one run (a 'blackboard').

The agents never pass lead data to each other as free text. Each specialist writes what
it found into the LeadStore through a tool, and the tool checks the data before storing
it. This keeps every value traceable to its source (success criteria SC1-SC4).
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path


@dataclass
class Contact:
    name: str | None
    role: str | None
    email: str | None
    phone: str | None
    level: str  # "decision_maker" or "other"
    source_url: str
    source_type: str = "contact_page"  # contact_page / privacy_policy / self_monitoring_plan / other_document


@dataclass
class Lead:
    company: dict
    shortlist_reason: str = ""
    contacts: list[Contact] = field(default_factory=list)
    contact_status: str = "pending"  # pending / found / not_found
    contact_note: str = ""
    financials: dict | None = None
    score: int | None = None
    score_breakdown: list[dict] = field(default_factory=list)
    rationale: str = ""

    @property
    def business_id(self) -> str:
        return self.company["business_id"]

    @property
    def contact_level(self) -> str:
        if any(c.level == "decision_maker" for c in self.contacts):
            return "decision_maker"
        if self.contacts:
            return "other"
        return "not_found" if self.contact_status == "not_found" else None

    def scoring_view(self) -> dict:
        """Flat dict of every field a scoring criterion may refer to."""
        c = self.company
        fin = self.financials or {}
        founded = c.get("founded")
        return {
            **c,
            "taxable_income_eur": fin.get("taxable_income_eur", c.get("taxable_income_eur")),
            "revenue_eur": fin.get("revenue_eur", c.get("revenue_eur")),
            "website_status": c.get("website_status") or ("none" if not c.get("website") else None),
            "contact_level": self.contact_level,
            "company_age_years": (date.today().year - founded) if founded else None,
        }


class LeadStore:
    def __init__(self, max_leads: int, fixed_ids: list[str] | None = None) -> None:
        self.max_leads = max_leads
        self.fixed_ids = list(fixed_ids or [])  # companies the user chose (eval / comparison runs)
        self.inactive: set[str] = set()
        self.leads: dict[str, Lead] = {}
        self.pages: dict[str, str] = {}  # url -> text of every page fetched in this run (source evidence)
        self.exported: list[str] = []

    def require(self, business_id: str) -> Lead:
        lead = self.leads.get(business_id)
        if lead is None:
            known = ", ".join(self.leads) or "none"
            raise ValueError(f"{business_id} is not on the shortlist (shortlisted: {known})")
        return lead

    def progress(self) -> dict:
        rows = []
        for lead in self.leads.values():
            rows.append({
                "business_id": lead.business_id, "name": lead.company["name"],
                "contact_status": lead.contact_status, "contacts": len(lead.contacts),
                "financials": "done" if lead.financials is not None else "pending",
                "score": lead.score,
            })
        out = {"shortlisted": len(rows), "max_leads": self.max_leads, "leads": rows,
               "pages_fetched": len(self.pages), "exported": self.exported}
        if self.fixed_missing():
            out["fixed_list_not_shortlisted"] = self.fixed_missing()
        return out

    def fixed_missing(self) -> list[str]:
        """Companies on the user's fixed list that are neither shortlisted nor found inactive."""
        return [b for b in self.fixed_ids if b not in self.leads and b not in self.inactive]

    def ranked(self) -> list[Lead]:
        return sorted(self.leads.values(), key=lambda l: (l.score is None, -(l.score or 0)))

    def to_json(self) -> str:
        return json.dumps(
            [{**asdict(l), "contact_level": l.contact_level} for l in self.ranked()],
            ensure_ascii=False, indent=1, default=str,
        )

    def save_evidence(self, path: Path) -> None:
        """Keep the fetched page texts so a human (or the evaluation) can re-check every finding."""
        path.write_text(json.dumps(self.pages, ensure_ascii=False, indent=1), encoding="utf-8")
