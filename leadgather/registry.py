"""Company registry, fetched live in every run from official open data.

* PRH open data (YTJ): which companies exist in the industry, whether they are active, company
  form, founding date, website, address, VAT and employer registration.
* Verohallinto open data: home municipality and taxable income (newest published tax year).

Nothing is read from a stored company list: CompanyFinder's search triggers the fetch, and
the records live only for this run.
"""

from __future__ import annotations

from datetime import datetime

from .prh import PRH_SOURCE, PRHClient
from .vero import TaxData


class CompanyRegistry:
    def __init__(self, prh: PRHClient, tax: TaxData | None, regions: dict[str, list[str]]) -> None:
        self.prh = prh
        self.tax = tax
        self.regions = regions
        self._region_of = {m.casefold(): r for r, munis in regions.items() for m in munis}
        self.companies: dict[str, dict] = {}
        self._loaded_industries: set[str] = set()
        self.meta = {"source": PRH_SOURCE, "fetched": None}

    # ------------------------------------------------------------------ fetching
    async def _tax(self) -> None:
        if self.tax is not None:
            await self.tax.load()
            self.meta["source"] = f"{PRH_SOURCE}; {self.tax.source}"
        self.meta["fetched"] = datetime.now().isoformat(timespec="seconds")

    def _record(self, prh: dict) -> dict:
        tax = self.tax.get(prh["business_id"]) if self.tax else None
        municipality = tax[1] if tax and tax[1] else prh.get("postal_city")
        region = self._region_of.get((municipality or "").casefold())
        if region is None and prh.get("postal_city"):  # tax data has no row, or names differ
            municipality_postal = prh["postal_city"]
            region = self._region_of.get(municipality_postal.casefold())
            municipality = municipality_postal if region else municipality
        return {
            "business_id": prh["business_id"],
            "name": prh["name"],
            "company_form": prh.get("company_form"),
            "industry_code": prh.get("industry_code"),
            "industry_line": prh.get("industry_line"),
            "industry": prh.get("industry"),
            "city": municipality,
            "region": region,
            "street_address": prh.get("street_address"),
            "founded": prh.get("founded"),
            "taxable_income_eur": tax[2] if tax else None,
            "tax_year": tax[0] if tax else None,
            "revenue_eur": None,  # revenue is not in public open data
            "revenue_year": None,
            "website": prh.get("website"),
            "website_source": "PRH" if prh.get("website") else None,
            "website_status": None if prh.get("website") else "none",
            "vat_registered": prh.get("vat_registered"),
            "employer_registered": prh.get("employer_registered"),
            "prh_active": prh["active"],
            "prh_situations": prh["situations"],
            "prh_ended": prh["ended"],
            "source": self.meta["source"],
        }

    async def load_industries(self, industries: list[str]) -> int:
        """Fetch every company in these industries from PRH and join the tax data (once per run)."""
        todo = [i for i in industries if i not in self._loaded_industries]
        if not todo:
            return 0
        await self._tax()
        n = 0
        for code in todo:
            for prh in await self.prh.search_industry(code):
                self.companies[prh["business_id"]] = self._record(prh)
                n += 1
            self._loaded_industries.add(code)
        return n

    async def fetch(self, business_id: str) -> dict:
        """One company by business ID (fetched from PRH if this run has not seen it yet)."""
        bid = business_id.strip()
        if bid not in self.companies:
            await self._tax()
            prh = await self.prh.company(bid)
            if prh is None:
                raise ValueError(f"No company with business ID {bid} in the PRH register")
            self.companies[bid] = self._record(prh)
        return self.companies[bid]

    async def refresh(self, business_id: str) -> dict:
        """Fetch one company again from PRH (status, website, address) and keep the tax data."""
        bid = business_id.strip()
        self.prh._cache.pop(bid, None)
        prh = await self.prh.company(bid)
        if prh is None:
            raise ValueError(f"No company with business ID {bid} in the PRH register")
        old = self.companies.get(bid, {})
        rec = self._record(prh)
        if old.get("website") and not rec.get("website"):  # keep a website found by the agents
            rec.update({k: old[k] for k in ("website", "website_source", "website_status")})
        self.companies[bid] = rec
        return rec

    # ------------------------------------------------------------------ lookups
    def get(self, business_id: str) -> dict:
        company = self.companies.get(business_id.strip())
        if company is None:
            raise ValueError(f"Company {business_id} has not been fetched in this run; search or look it up first")
        return company

    def search(
        self,
        industries: list[str],
        regions: list[str],
        municipalities: list[str] | None = None,
        min_taxable_income_eur: float | None = None,
        founded_before: int | None = None,
        website_status: str | None = None,
        vat_registered: bool | None = None,
        name_contains: str | None = None,
        sort: str = "taxable_income",
        business_ids: list[str] | None = None,
        company_forms: list[str] | None = None,
        only_employers: bool = False,
        include_inactive: bool = False,
    ) -> list[dict]:
        munis = {m.casefold() for m in municipalities or []}
        forms = {f.casefold() for f in company_forms or []}
        only = set(business_ids or [])
        out = []
        for c in self.companies.values():
            if only and c["business_id"] not in only:
                continue
            if not include_inactive and not c["prh_active"]:
                continue
            if not any((c["industry_line"] or "").startswith(i) for i in industries) or c["region"] not in regions:
                continue
            if munis and (c["city"] or "").casefold() not in munis:
                continue
            if min_taxable_income_eur is not None and (c["taxable_income_eur"] or 0) < min_taxable_income_eur:
                continue
            if founded_before is not None and (c["founded"] or 9999) >= founded_before:
                continue
            if forms and (c["company_form"] or "").casefold() not in forms:
                continue
            if only_employers and not c["employer_registered"]:
                continue
            if website_status is not None and (c["website_status"] or "unknown") != website_status:
                continue
            if vat_registered is not None and c["vat_registered"] != vat_registered:
                continue
            if name_contains and name_contains.casefold() not in (c["name"] or "").casefold():
                continue
            out.append(c)
        keys = {
            "taxable_income": lambda c: -(c["taxable_income_eur"] or -1),
            "founded": lambda c: c["founded"] or 9999,
            "name": lambda c: (c["name"] or "").casefold(),
        }
        return sorted(out, key=keys.get(sort, keys["taxable_income"]))

    def in_spec(self, c: dict, spec) -> bool:
        return bool(self.search(spec.industries, spec.regions, spec.municipalities, spec.min_taxable_income_eur,
                                spec.founded_before, business_ids=[c["business_id"]],
                                company_forms=spec.company_forms, only_employers=spec.only_employers,
                                include_inactive=True))
