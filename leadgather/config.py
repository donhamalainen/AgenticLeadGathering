"""Runtime settings (environment / .env) and the human-defined search and scoring files (TOML)."""

from __future__ import annotations

import os

try:
    import tomllib
except ImportError:  # Python < 3.11: main.py --check explains it
    tomllib = None
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = PROJECT_ROOT / ".env"


def _load_env_file(path: Path) -> None:
    """Read .env (python-dotenv if installed, else a simple KEY=value reader). Real environment wins."""
    try:
        from dotenv import load_dotenv
    except ImportError:
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                if "=" in line and not line.lstrip().startswith("#"):
                    key, value = line.split("=", 1)
                    os.environ.setdefault(key.strip(), value.split(" #")[0].strip().strip('"').strip("'"))
        return
    load_dotenv(path)


_load_env_file(ENV_FILE)
KEY_PLACEHOLDER = "your-lehmus-api-key-here"


def setup_error(en: str, fi: str) -> SystemExit:
    """A configuration problem, explained in English and Finnish, with the command that checks the setup."""
    return SystemExit(f"\nSetup problem: {en}\nAsetusvirhe: {fi}\n\n"
                      "Check the whole setup / Tarkista koko asennus:  python main.py --check\n")


def _path(name: str, default: Path) -> Path:
    """A path from .env; a relative path is relative to the project folder, not the current folder."""
    raw = os.getenv(name, "").strip()
    path = Path(raw).expanduser() if raw else default
    return path if path.is_absolute() else PROJECT_ROOT / path

# Model ids on Lehmus AI (University of Oulu): friendly name -> API model id.
LEHMUS_MODELS = {
    "gpt-oss-120b": "azsydsttjnlbfjbgqnwd",
    "gemma4-31b": "jwwqblcgkizlhxjjbkcp",
    "gemma4-26b-moe": "wnofibsjlomanbprgbdp",
    "qwen3.6-35b-a3b": "ctraxdkjuwfrlivzrhgt",
    "qwen3.8-27b": "Qwen3.8-27B",
    "qwen3.8-flash": "Qwen3.8-Flash-Next-NVFP4",
    "muse-glimmer-30b": "Muse-Glimmer-30B-NVFP4",
}


def _model(value: str) -> str:
    return LEHMUS_MODELS.get(value, value)


def model_name(model_id: str) -> str:
    """Friendly name for a Lehmus model id (for printing)."""
    return next((k for k, v in LEHMUS_MODELS.items() if v == model_id), model_id)


def with_models(settings: "Settings", model: str | None = None, supervisor: str | None = None,
                worker: str | None = None) -> "Settings":
    """Copy of the settings with other models (friendly names or raw ids)."""
    from dataclasses import replace

    sup = supervisor or model
    wrk = worker or model
    return replace(settings,
                   supervisor_model=_model(sup) if sup else settings.supervisor_model,
                   worker_model=_model(wrk) if wrk else settings.worker_model)


def _flag(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    return default if raw is None else raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    api_key: str
    base_url: str
    api_mode: str  # "responses" or "chat"
    supervisor_model: str
    worker_model: str
    output_dir: Path
    search_file: Path
    criteria_file: Path
    regions_file: Path
    # Web access limits
    max_pages_per_run: int = 40
    fetch_timeout_s: float = 10.0
    user_agent: str = "LeadResearchBot/1.0 (University of Oulu course project; reads public pages only)"
    allow_local_urls: bool = False  # tests only: lets fetch_page reach the local mock web server
    test_web_base: str | None = None  # tests only: serve every page from this local mock site
    # Official open data, fetched again in every run
    prh_base_url: str = "https://avoindata.prh.fi/opendata-ytj-api/v3"
    tax_data_url: str | None = "https://www.vero.fi/avoindata"  # None = no taxable income data

    @classmethod
    def from_env(cls) -> "Settings":
        api_key = os.getenv("LEHMUS_API_KEY", "").strip().strip('"').strip("'")
        if not api_key:
            if not ENV_FILE.exists():
                raise setup_error("the .env file is missing. Copy .env.example to .env and put your Lehmus API "
                                  "key in it (cp .env.example .env).",
                                  ".env-tiedosto puuttuu. Kopioi .env.example nimelle .env ja lisää siihen "
                                  "Lehmus-avaimesi (cp .env.example .env).")
            raise setup_error("LEHMUS_API_KEY is empty in .env.", "LEHMUS_API_KEY on tyhjä .env-tiedostossa.")
        if api_key == KEY_PLACEHOLDER:
            raise setup_error("LEHMUS_API_KEY in .env is still the example value. Replace it with your own key.",
                              ".env-tiedoston LEHMUS_API_KEY on vielä esimerkkiarvo. Vaihda tilalle oma avaimesi.")
        mode = os.getenv("LEHMUS_API_MODE", "responses").strip().lower() or "responses"
        if mode not in {"responses", "chat"}:
            raise setup_error(f"LEHMUS_API_MODE must be 'responses' or 'chat', not '{mode}'.",
                              f"LEHMUS_API_MODE pitää olla 'responses' tai 'chat', ei '{mode}'.")
        default_model = os.getenv("LEHMUS_MODEL", "").strip() or "gemma4-31b"
        try:
            max_pages = int(os.getenv("LEADS_MAX_PAGES", "").strip() or 40)
            timeout = float(os.getenv("LEADS_FETCH_TIMEOUT", "").strip() or 10)
        except ValueError:
            raise setup_error("LEADS_MAX_PAGES and LEADS_FETCH_TIMEOUT must be numbers.",
                              "LEADS_MAX_PAGES ja LEADS_FETCH_TIMEOUT pitää olla numeroita.") from None
        return cls(
            api_key=api_key,
            base_url=(os.getenv("LEHMUS_BASE_URL", "").strip() or "https://api.lehmus-ai.oulu.fi/v1").rstrip("/"),
            api_mode=mode,
            supervisor_model=_model(os.getenv("LEHMUS_SUPERVISOR_MODEL", "").strip() or default_model),
            worker_model=_model(os.getenv("LEHMUS_WORKER_MODEL", "").strip() or default_model),
            output_dir=_path("LEADS_OUTPUT_DIR", PROJECT_ROOT / "outputs"),
            search_file=_path("LEADS_SEARCH_FILE", PROJECT_ROOT / "config" / "search.toml"),
            criteria_file=_path("LEADS_CRITERIA_FILE", PROJECT_ROOT / "config" / "criteria.toml"),
            regions_file=_path("LEADS_REGIONS_FILE", PROJECT_ROOT / "config" / "regions.toml"),
            max_pages_per_run=max_pages,
            fetch_timeout_s=timeout,
            user_agent=os.getenv("LEADS_USER_AGENT", "").strip() or cls.user_agent,
            allow_local_urls=_flag("LEADS_ALLOW_LOCAL_URLS"),
            test_web_base=os.getenv("LEADS_TEST_WEB_BASE") or None,
            prh_base_url=os.getenv("PRH_BASE_URL", "").strip() or "https://avoindata.prh.fi/opendata-ytj-api/v3",
            tax_data_url=None if not _flag("LEADS_USE_TAX_DATA", True)
            else (os.getenv("TAX_DATA_URL", "").strip() or "https://www.vero.fi/avoindata"),
        )


@dataclass
class SearchSpec:
    """What the human asks for. The agents may not search outside it."""

    industries: list[str]
    regions: list[str]
    municipalities: list[str] = field(default_factory=list)
    max_leads: int = 8
    min_taxable_income_eur: float | None = None
    founded_before: int | None = None
    notes: str = ""
    business_ids: list[str] = field(default_factory=list)  # optional fixed list of companies chosen by the human
    company_forms: list[str] = field(default_factory=list)  # e.g. ["Osakeyhtiö"]; empty = every form
    only_employers: bool = False  # only companies in the employer register

    @classmethod
    def load(cls, path: Path, **overrides) -> "SearchSpec":
        _need_tomllib()
        data = tomllib.loads(Path(path).read_text(encoding="utf-8")).get("search", {})
        data.update({k: v for k, v in overrides.items() if v not in (None, [], "")})
        spec = cls(
            industries=[str(i) for i in data.get("industries", [])],
            regions=list(data.get("regions", [])),
            municipalities=list(data.get("municipalities", [])),
            max_leads=int(data.get("max_leads", 8)),
            min_taxable_income_eur=data.get("min_taxable_income_eur"),
            founded_before=data.get("founded_before"),
            notes=data.get("notes", ""),
            business_ids=[str(b) for b in data.get("business_ids", [])],
            company_forms=list(data.get("company_forms", [])),
            only_employers=bool(data.get("only_employers", False)),
        )
        if not spec.industries or not spec.regions:
            raise setup_error(f"{path}: 'industries' and 'regions' must be set.",
                              f"{path}: 'industries' ja 'regions' pitää määrittää.")
        bad = [i for i in spec.industries if not i.isdigit() or not 2 <= len(i) <= 5]
        if bad:
            raise setup_error(f"industries must be TOL 2008 codes of 2-5 digits, e.g. \"87\" (got {bad}).",
                              f"industries-arvojen pitää olla 2-5-numeroisia TOL 2008 -koodeja, esim. \"87\" ({bad}).")
        if spec.business_ids:
            spec.max_leads = max(spec.max_leads, len(spec.business_ids))
        if not 1 <= spec.max_leads <= 25:
            raise setup_error("max_leads must be between 1 and 25.", "max_leads pitää olla välillä 1-25.")
        return spec

    def describe(self) -> str:
        parts = [f"industries (TOL) {', '.join(self.industries)}", f"regions {', '.join(self.regions)}"]
        if self.municipalities:
            parts.append(f"municipalities {', '.join(self.municipalities)}")
        if self.min_taxable_income_eur:
            parts.append(f"taxable income at least {self.min_taxable_income_eur:.0f} EUR")
        if self.founded_before:
            parts.append(f"founded before {self.founded_before}")
        if self.company_forms:
            parts.append(f"company forms {', '.join(self.company_forms)}")
        if self.only_employers:
            parts.append("only employers")
        if self.business_ids:
            parts.append(f"only these {len(self.business_ids)} companies chosen by the user: "
                         + ", ".join(self.business_ids))
        parts.append(f"at most {self.max_leads} leads")
        text = "; ".join(parts)
        return text + (f". Notes from the user: {self.notes}" if self.notes else "")


def _need_tomllib() -> None:
    if tomllib is None:
        raise setup_error("Python 3.11 or newer is needed.", "Tarvitaan Python 3.11 tai uudempi.")


def load_regions(path: Path) -> dict[str, list[str]]:
    """Region (maakunta) -> its municipalities, from config/regions.toml."""
    _need_tomllib()
    regions = tomllib.loads(Path(path).read_text(encoding="utf-8")).get("regions", {})
    if not regions:
        raise setup_error(f"{path}: no [regions] found.", f"{path}: [regions]-osio puuttuu.")
    return {str(r): [str(m) for m in munis] for r, munis in regions.items()}


def check_spec_regions(spec: "SearchSpec", regions: dict[str, list[str]]) -> None:
    unknown = [r for r in spec.regions if r not in regions]
    if unknown:
        raise setup_error(f"unknown region {unknown}. Known regions: {', '.join(regions)}. Add new regions with "
                          "their municipalities to config/regions.toml.",
                          f"tuntematon maakunta {unknown}. Tunnetut: {', '.join(regions)}. Lisää uusi maakunta "
                          "kuntineen tiedostoon config/regions.toml.")
    known = {m.casefold() for r in spec.regions for m in regions[r]}
    outside = [m for m in spec.municipalities if m.casefold() not in known]
    if outside:
        raise setup_error(f"municipalities {outside} are not in the regions {spec.regions} (config/regions.toml).",
                          f"kunnat {outside} eivät kuulu maakuntiin {spec.regions} (config/regions.toml).")


def load_criteria(path: Path) -> dict:
    _need_tomllib()
    data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    criteria = data.get("criteria", {})
    if not criteria:
        raise SystemExit(f"{path}: no [criteria.*] sections found.")
    for name, c in criteria.items():
        if "weight" not in c or "field" not in c or not ("bands" in c or "map" in c):
            raise SystemExit(f"{path}: criterion '{name}' needs weight, field and bands or map.")
    return criteria
