"""Live company data from the PRH open data API (YTJ, Opendata YTJ-Api v3).

https://avoindata.prh.fi/opendata-ytj-api/v3 - free, no API key.
Contains data from the Finnish Patent and Registration Office (PRH), licensed under CC BY 4.0.

Every run fetches the data again:
* search_industry: every company whose main business line starts with a TOL code (all pages)
* company: one company by business ID (Y-tunnus)
"""

from __future__ import annotations

import asyncio
import math

import httpx

PRH_SOURCE = "PRH open data (YTJ), CC BY 4.0"
PAGE_SIZE = 100
SITUATIONS = {"SANE": "restructuring", "SELTILA": "liquidation", "KONK": "bankruptcy"}
# YTJ registers in registeredEntries
VAT_REGISTER, EMPLOYER_REGISTER = "6", "7"


def _current(items: list[dict] | None) -> list[dict]:
    return [i for i in items or [] if not i.get("endDate")]


def _desc(item: dict | None, lang: str = "1") -> str | None:
    """PRH descriptions carry languageCode 1=fi, 2=sv, 3=en."""
    if not item:
        return None
    descs = item.get("descriptions") or []
    for d in descs:
        if str(d.get("languageCode")) == lang:
            return d.get("description")
    return descs[0].get("description") if descs else None


def _in_register(raw: dict, register: str) -> bool:
    return any(str(e.get("register")) == register for e in _current(raw.get("registeredEntries")))


def summarize(raw: dict) -> dict:
    """Flatten one PRH company record to the fields the agents need."""
    names = _current(raw.get("names"))
    name = next((n["name"] for n in names if str(n.get("type")) == "1"), names[0]["name"] if names else None)
    line = raw.get("mainBusinessLine") or {}
    forms = _current(raw.get("companyForms"))
    situations = [SITUATIONS.get(s.get("type"), s.get("type")) for s in _current(raw.get("companySituations"))]
    street = next((a for a in raw.get("addresses") or [] if str(a.get("type")) == "1"), None) \
        or next(iter(raw.get("addresses") or []), None)
    address = city = None
    if street:
        offices = street.get("postOffices") or []
        city = next((p.get("city") for p in offices if str(p.get("languageCode")) == "1"), None) \
            or next((p.get("city") for p in offices), None)
        address = " ".join(x for x in (street.get("street"), street.get("buildingNumber"), street.get("postCode"),
                                        city) if x)
    ended = raw.get("endDate")
    website = (raw.get("website") or {}).get("url")
    if website and not website.startswith("http"):
        website = "https://" + website
    reg_date = raw.get("registrationDate") or (raw.get("businessId") or {}).get("registrationDate")
    return {
        "business_id": (raw.get("businessId") or {}).get("value"),
        "name": name,
        "industry_code": (line.get("type") or "")[:2] or None,
        "industry_line": line.get("type"),
        "industry": _desc(line),
        "company_form": _desc(forms[0]) if forms else None,
        "website": website,
        "street_address": address,
        "postal_city": city.title() if city else None,
        "founded": int(reg_date[:4]) if reg_date else None,
        "vat_registered": _in_register(raw, VAT_REGISTER),
        "employer_registered": _in_register(raw, EMPLOYER_REGISTER),
        "active": not ended and not situations,
        "ended": ended,
        "situations": situations,
        "last_modified": raw.get("lastModified"),
    }


class PRHClient:
    def __init__(self, base_url: str, timeout_s: float = 30.0, max_calls: int = 400, concurrency: int = 4) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s
        self.max_calls = max_calls
        self.calls = 0
        self._sem = asyncio.Semaphore(concurrency)
        self._cache: dict[str, dict | None] = {}

    async def _get(self, client: httpx.AsyncClient, params: dict) -> dict:
        if self.calls >= self.max_calls:
            raise ValueError(f"PRH call budget for this run ({self.max_calls}) is used up")
        self.calls += 1
        async with self._sem:
            for attempt in range(4):
                try:
                    resp = await client.get(f"{self.base_url}/companies", params=params)
                    if resp.status_code == 404:
                        return {"totalResults": 0, "companies": []}
                    if resp.status_code in (429, 500, 502, 503, 504) and attempt < 3:
                        await asyncio.sleep(2 ** attempt)
                        continue
                    resp.raise_for_status()
                    return resp.json()
                except (httpx.TimeoutException, httpx.TransportError):
                    if attempt == 3:
                        raise
                    await asyncio.sleep(2 ** attempt)
        raise RuntimeError("PRH request failed")

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=self.timeout_s, headers={"Accept": "application/json"})

    async def company(self, business_id: str) -> dict | None:
        bid = business_id.strip()
        if bid not in self._cache:
            async with self._client() as client:
                data = await self._get(client, {"businessId": bid})
            companies = data.get("companies") or []
            self._cache[bid] = summarize(companies[0]) if companies else None
        return self._cache[bid]

    async def search_industry(self, industry_code: str) -> list[dict]:
        """Every company (active or not) whose main business line starts with industry_code, all pages."""
        async with self._client() as client:
            first = await self._get(client, {"mainBusinessLine": industry_code, "page": 1})
            pages = math.ceil((first.get("totalResults") or 0) / PAGE_SIZE)
            rest = await asyncio.gather(*(self._get(client, {"mainBusinessLine": industry_code, "page": p})
                                          for p in range(2, pages + 1)))
        found = []
        for chunk in [first, *rest]:
            for raw in chunk.get("companies") or []:
                s = summarize(raw)
                if s["business_id"] and (s["industry_line"] or "").startswith(industry_code):
                    self._cache[s["business_id"]] = s
                    found.append(s)
        return found
