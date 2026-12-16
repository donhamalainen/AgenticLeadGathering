"""Polite, guarded web page fetching for the ContactResearcher.

Guardrails:
* http(s) only, no credentials in URLs, at most `max_pages_per_run` pages per run
* public hosts only: loopback/private/link-local addresses are refused (SSRF protection),
  also after redirects
* robots.txt is respected; a clear User-Agent is sent; size and time limits
* page text is returned as data and kept as evidence, so every recorded contact can be
  checked against the page it came from
"""

from __future__ import annotations

import io
import ipaddress
import re
import socket
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx

MAX_BYTES = 1_500_000
MAX_PDF_BYTES = 10_000_000
MAX_PDF_PAGES = 30
TEXT_RETURNED = 6000
CONTACT_HINTS = ("yhtey", "contact", "henkilöst", "henkilost", "meist", "about", "tiimi", "team", "johto", "organisa")
# Official documents that often name a responsible person or the controller's contact person.
DOCUMENT_HINTS = (".pdf", ".docx", "tietosuoja", "rekisteriseloste", "privacy", "gdpr", "omavalvonta", "henkilötie", "henkilotie",
                  "saavutettavuus", "seloste")


def pdf_text(data: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - only when requirements are not installed
        raise RuntimeError("PDF support is not installed: run pip install -r requirements.txt") from exc

    reader = PdfReader(io.BytesIO(data))
    return "\n".join((page.extract_text() or "") for page in reader.pages[:MAX_PDF_PAGES])

def docx_text(data: bytes) -> str:
    """Text of a Word document (paragraphs of word/document.xml), standard library only."""
    import zipfile
    from xml.etree import ElementTree

    with zipfile.ZipFile(io.BytesIO(data)) as z:
        info = z.getinfo("word/document.xml")
        if info.file_size > 20_000_000:
            raise ValueError("document is too large")
        root = ElementTree.fromstring(z.read(info))
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    paras = ("".join(t.text or "" for t in p.iter(f"{ns}t")) for p in root.iter(f"{ns}p"))
    return "\n".join(x for x in paras if x.strip())


EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(?:\+358|\b0)[\s-]?\d{1,3}(?:[\s-]?\d){5,9}\b")


def normalize_text(text: str) -> str:
    """Lower-case, de-obfuscate e-mail addresses and collapse whitespace."""
    t = text.replace("\xa0", " ").replace("\xad", "")
    t = re.sub(r"\s*(\(at\)|\[at\]|\(a\)|\[a\]| at )\s*", "@", t, flags=re.I)
    t = re.sub(r"\s*(\(dot\)|\[dot\]|\(piste\))\s*", ".", t, flags=re.I)
    return " ".join(t.split()).casefold()


def digits(text: str) -> str:
    return re.sub(r"\D", "", text)


def phone_variants(phone: str) -> set[str]:
    d = digits(phone)
    out = {d}
    if d.startswith("358"):
        out.add("0" + d[3:])
    elif d.startswith("0"):
        out.add("358" + d[1:])
    return out


class _TextAndLinks(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.links: list[tuple[str, str]] = []
        self.title = ""
        self._skip = 0
        self._in_title = False
        self._href: str | None = None
        self._anchor: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "svg"):
            self._skip += 1
        elif tag == "title":
            self._in_title = True
        elif tag == "a":
            self._href = dict(attrs).get("href")
            self._anchor = []
        if tag in ("p", "br", "div", "li", "tr", "h1", "h2", "h3", "h4", "section", "footer"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg") and self._skip:
            self._skip -= 1
        elif tag == "title":
            self._in_title = False
        elif tag == "a" and self._href is not None:
            self.links.append((self._href, " ".join("".join(self._anchor).split())))
            self._href = None

    def handle_data(self, data):
        if self._skip:
            return
        if self._in_title:
            self.title += data
        self.parts.append(data)
        if self._href is not None:
            self._anchor.append(data)


class WebFetcher:
    def __init__(self, user_agent: str, timeout_s: float, max_pages: int, allow_local: bool = False,
                 test_base: str | None = None) -> None:
        self.user_agent = user_agent
        # Tests only: send every request to a local mock site, but keep the original URLs.
        self.test_base = test_base.rstrip("/") if test_base and allow_local else None
        self.timeout_s = timeout_s
        self.max_pages = max_pages
        self.allow_local = allow_local
        self.pages_fetched = 0
        self._robots: dict[str, RobotFileParser | None] = {}

    # -- guards ---------------------------------------------------------------------------
    def check_url(self, url: str) -> str:
        parsed = urlparse(url.strip())
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError("Only absolute http(s) URLs are allowed")
        if parsed.username or parsed.password:
            raise ValueError("URLs with credentials are not allowed")
        if not self.allow_local:
            try:
                infos = socket.getaddrinfo(parsed.hostname, parsed.port or 443, proto=socket.IPPROTO_TCP)
            except socket.gaierror as exc:
                raise ValueError(f"Host {parsed.hostname} does not resolve") from exc
            for info in infos:
                ip = ipaddress.ip_address(info[4][0])
                if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                    raise ValueError("Requests to private or local network addresses are not allowed")
        return parsed.geturl()

    async def _guard_request(self, request: httpx.Request) -> None:
        self.check_url(str(request.url))  # re-checked for every redirect hop

    async def _allowed_by_robots(self, client: httpx.AsyncClient, url: str) -> bool:
        parsed = urlparse(url)
        base = f"{parsed.scheme}://{parsed.netloc}"
        if base not in self._robots:
            parser: RobotFileParser | None = RobotFileParser()
            try:
                resp = await client.get(base + "/robots.txt")
                if resp.status_code >= 400:
                    parser = None  # no robots.txt -> everything allowed
                else:
                    parser.parse(resp.text.splitlines())
            except httpx.HTTPError:
                parser = None
            self._robots[base] = parser
        parser = self._robots[base]
        return True if parser is None else parser.can_fetch(self.user_agent, url)

    # -- fetch ----------------------------------------------------------------------------
    async def fetch(self, url: str) -> dict:
        if self.pages_fetched >= self.max_pages:
            raise ValueError(f"Page budget for this run ({self.max_pages}) is used up")
        url = self.check_url(url)
        original = urlparse(url)
        request_url = url
        if self.test_base:
            request_url = self.test_base + (original.path or "/") + (f"?{original.query}" if original.query else "")
        async with httpx.AsyncClient(
            timeout=self.timeout_s, follow_redirects=True, max_redirects=3,
            headers={"User-Agent": self.user_agent, "Accept-Language": "fi,en;q=0.8"},
            event_hooks={"request": [self._guard_request]},
        ) as client:
            if not await self._allowed_by_robots(client, request_url):
                raise ValueError("robots.txt does not allow fetching this page")
            self.pages_fetched += 1
            resp = await client.get(request_url)
            resp.raise_for_status()
            ctype = resp.headers.get("content-type", "")
            path = resp.url.path.lower()
            is_docx = "wordprocessingml" in ctype or path.endswith(".docx")
            is_pdf = not is_docx and ("pdf" in ctype or path.endswith(".pdf"))
            if not (is_pdf or is_docx) and "html" not in ctype and "text" not in ctype:
                raise ValueError(f"Unsupported content type: {ctype or 'unknown'}")
            if (is_pdf or is_docx) and len(resp.content) > MAX_PDF_BYTES:
                raise ValueError("document is too large")
            body = "" if (is_pdf or is_docx) else resp.content[:MAX_BYTES].decode(resp.encoding or "utf-8",
                                                                                  errors="replace")
            pdf_bytes = resp.content if (is_pdf or is_docx) else b""
            final_url = str(resp.url)
            if self.test_base:
                final_url = f"{original.scheme}://{original.netloc}{resp.url.path}"

        if is_pdf or is_docx:
            raw = pdf_text(pdf_bytes) if is_pdf else docx_text(pdf_bytes)
            text = re.sub(r"[ \t]+", " ", raw.replace("\xad", ""))
            text = re.sub(r"\n\s*\n+", "\n", text).strip()
            norm = normalize_text(text)
            return {"url": final_url, "kind": "pdf" if is_pdf else "docx", "title": final_url.rsplit("/", 1)[-1][:120], "text": text,
                    "emails": sorted(set(EMAIL_RE.findall(norm))),
                    "phones": sorted({" ".join(p.split()) for p in PHONE_RE.findall(text)}), "links": []}
        parser = _TextAndLinks()
        parser.feed(body)
        text = re.sub(r"[ \t]+", " ", "".join(parser.parts).replace("\xad", ""))
        text = re.sub(r"\n\s*\n+", "\n", text).strip()
        norm = normalize_text(text + " " + " ".join(h for h, _ in parser.links if h and h.startswith("mailto:")))
        emails = sorted(set(EMAIL_RE.findall(norm)))
        phones = sorted({" ".join(p.split()) for p in PHONE_RE.findall(text)})
        host = urlparse(final_url).netloc
        links = []
        for href, label in parser.links:
            if not href or href.startswith(("mailto:", "tel:", "javascript:", "#")):
                continue
            absolute = urljoin(final_url, href)
            if urlparse(absolute).netloc != host:
                continue
            hay = (absolute + " " + label).casefold()
            links.append({"url": absolute, "text": label[:60],
                          "contact_hint": any(h in hay for h in CONTACT_HINTS),
                          "document_hint": any(h in hay for h in DOCUMENT_HINTS)})
        links = sorted({l["url"]: l for l in links}.values(),
                       key=lambda l: (not l["contact_hint"], not l["document_hint"]))[:30]
        return {
            "url": final_url, "kind": "html", "title": " ".join(parser.title.split())[:120],
            "text": text, "emails": emails, "phones": phones, "links": links,
        }
