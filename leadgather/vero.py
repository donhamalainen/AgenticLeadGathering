"""Public corporate income tax data from the Finnish Tax Administration (Verohallinto) open data.

https://www.vero.fi/avoindata - one CSV per tax year, published every November, CC BY 4.0.
Columns: tax year; business ID; name; municipality ("564 Oulu"); taxable income; taxes; refund;
residual tax. Separator ';', decimal comma.

Every run reads the open data page again, picks the newest yearly file and checks that file
on the server. The download is kept in a local cache and only downloaded again when the
server says it has changed (ETag / Last-Modified), because the file is about 27 MB.
"""

from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path
from urllib.parse import urljoin

import httpx

TAX_SOURCE = "Verohallinto open data, corporate income tax, CC BY 4.0"
_LINK = re.compile(r"""href=["']([^"']+\.csv)["']""", re.I)


def _year(url: str) -> int:
    years = [int(y) for y in re.findall(r"(20\d\d)", url)]
    return max(years) if years else 0


def newest_file(index_html: str, base_url: str) -> str | None:
    """URL of the newest yearly corporate income tax CSV on the open data page."""
    links = [urljoin(base_url, h) for h in _LINK.findall(index_html)]
    yearly = [u for u in links if re.search(r"tuloverotu", u, re.I) and not re.search(r"muutos", u, re.I)]
    return max(yearly, key=_year) if yearly else None


def _number(text: str) -> float | None:
    text = text.strip().replace(" ", "").replace(" ", "")
    if not text:
        return None
    try:
        return float(text.replace(",", "."))
    except ValueError:
        return None


def parse_csv(data: bytes) -> dict[str, tuple[int, str, float | None]]:
    """business ID -> (tax year, municipality name, taxable income EUR)."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")
    rows: dict[str, tuple[int, str, float | None]] = {}
    for parts in csv.reader(io.StringIO(text), delimiter=";"):
        parts = [p.strip() for p in parts]
        if len(parts) < 5 or not parts[0].isdigit():
            continue  # header or empty line
        municipality = re.sub(r"^\d+\s*", "", parts[3]).strip()
        rows[parts[1]] = (int(parts[0]), municipality, _number(parts[4]))
    return rows


class TaxData:
    def __init__(self, index_url: str, cache_dir: Path, timeout_s: float = 60.0) -> None:
        self.index_url = index_url
        self.cache_dir = Path(cache_dir)
        self.timeout_s = timeout_s
        self.rows: dict[str, tuple[int, str, float | None]] | None = None
        self.file_url: str | None = None
        self.year: int | None = None
        self.downloaded = False

    async def load(self) -> None:
        if self.rows is not None:
            return
        async with httpx.AsyncClient(timeout=self.timeout_s, follow_redirects=True) as client:
            index = await client.get(self.index_url)
            index.raise_for_status()
            url = newest_file(index.text, str(index.url))
            if not url:
                raise ValueError(f"no corporate income tax CSV found on {self.index_url}")
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            name = re.sub(r"[^A-Za-z0-9._-]", "_", url.rsplit("/", 1)[-1])
            data_path, meta_path = self.cache_dir / name, self.cache_dir / (name + ".json")
            headers = {}
            if data_path.exists() and meta_path.exists():
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                if meta.get("etag"):
                    headers["If-None-Match"] = meta["etag"]
                if meta.get("last_modified"):
                    headers["If-Modified-Since"] = meta["last_modified"]
            resp = await client.get(url, headers=headers)
            if resp.status_code == 304:
                data = data_path.read_bytes()
            else:
                resp.raise_for_status()
                data = resp.content
                data_path.write_bytes(data)
                meta_path.write_text(json.dumps({"url": url, "etag": resp.headers.get("etag"),
                                                 "last_modified": resp.headers.get("last-modified")}), "utf-8")
                self.downloaded = True
        self.rows = parse_csv(data)
        self.file_url = url
        self.year = max((r[0] for r in self.rows.values()), default=None)

    def get(self, business_id: str) -> tuple[int, str, float | None] | None:
        return (self.rows or {}).get(business_id.strip())

    @property
    def source(self) -> str:
        return f"{TAX_SOURCE}, tax year {self.year}" if self.year else TAX_SOURCE
