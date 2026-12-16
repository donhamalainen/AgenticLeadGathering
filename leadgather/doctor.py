"""Setup check: python main.py --check

Checks everything a real run needs, in order, and says how to fix each problem in English and
Finnish: Python version, packages, the .env file and its values, the search and criteria files,
the output folder, the Lehmus API (key, VPN, models) and the PRH open data API.
Uses only the standard library for the network checks, so it also works when a package is missing.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import urllib.error
import urllib.request

from .config import ENV_FILE, KEY_PLACEHOLDER, LEHMUS_MODELS, PROJECT_ROOT, model_name

OK, FAIL, WARN = "OK  ", "FAIL", "WARN"


class Report:
    def __init__(self) -> None:
        self.failed = 0

    def line(self, status: str, what: str, fix_en: str = "", fix_fi: str = "") -> None:
        print(f"  [{status}] {what}")
        if fix_en:
            print(f"         Fix:    {fix_en}")
        if fix_fi:
            print(f"         Korjaa: {fix_fi}")
        if status == FAIL:
            self.failed += 1


def _post(url: str, key: str, body: dict, timeout: float = 60) -> tuple[int, str]:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"authorization": f"Bearer {key}", "content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode(errors="replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode(errors="replace")


def _ping_request(settings, model: str) -> tuple[str, dict]:
    if settings.api_mode == "chat":
        return settings.base_url + "/chat/completions", {
            "model": model, "messages": [{"role": "user", "content": "Reply with the word OK."}], "max_tokens": 20}
    return settings.base_url + "/responses", {"model": model, "input": "Reply with the word OK.", "store": False,
                                              "max_output_tokens": 200}


def model_status(settings, model: str, timeout: float = 45) -> str:
    """'ok', 'down' (the model does not answer), 'network' (Lehmus not reachable) or 'key' (key rejected)."""
    url, body = _ping_request(settings, model)
    try:
        status, _ = _post(url, settings.api_key, body, timeout)
    except (urllib.error.URLError, TimeoutError, OSError):
        return "network"
    if status in (401, 403):
        return "key"
    return "ok" if status == 200 else "down"


def _check_model(rep: Report, settings, model: str, role: str, timeout: float = 60) -> None:
    if settings.api_mode == "chat":
        url = settings.base_url + "/chat/completions"
        body = {"model": model, "messages": [{"role": "user", "content": "Reply with the word OK."}],
                "max_tokens": 20}
    else:
        url = settings.base_url + "/responses"
        body = {"model": model, "input": "Reply with the word OK.", "store": False, "max_output_tokens": 200}
    name = f"{model_name(model)} ({role})"
    try:
        status, text = _post(url, settings.api_key, body, timeout)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        rep.line(FAIL, f"Lehmus API not reachable at {settings.base_url} ({getattr(exc, 'reason', exc)})",
                 "Lehmus works only in the University network. Off campus, connect to the University VPN. "
                 "Also check LEHMUS_BASE_URL in .env.",
                 "Lehmus toimii vain yliopiston verkossa. Kampuksen ulkopuolella yhdistä yliopiston VPN:ään. "
                 "Tarkista myös .env-tiedoston LEHMUS_BASE_URL.")
        raise _Stop from exc
    if status in (401, 403):
        rep.line(FAIL, f"Lehmus rejected the API key (HTTP {status})",
                 "Check LEHMUS_API_KEY in .env: the whole key, no spaces or quotes.",
                 "Tarkista .env-tiedoston LEHMUS_API_KEY: koko avain, ei välilyöntejä eikä lainausmerkkejä.")
        raise _Stop
    if status == 200:
        rep.line(OK, f"Model {name} answers")
        return
    hint = text.replace("\n", " ")[:160]
    names = ", ".join(LEHMUS_MODELS)
    rep.line(FAIL, f"Model {name} did not answer (HTTP {status}: {hint})",
             f"Choose another model (from the list, or LEHMUS_MODEL in .env). Names: {names}. "
             "A model can be down on Lehmus for a while.",
             f"Valitse toinen malli (listalta tai .env-tiedoston LEHMUS_MODEL). Nimet: {names}. "
             "Malli voi olla hetken pois käytöstä Lehmuksessa.")


class _Stop(Exception):
    """The remaining API checks would fail the same way."""


def preflight(settings, failed: set[str] | None = None) -> bool:
    """Quick check before a run: does every chosen model answer? Saves waiting for the data fetch first.
    Names of models that did not answer are added to `failed`."""
    rep = Report()
    print("\nChecking the models / Tarkistetaan mallit")
    models = [(settings.supervisor_model, "supervisor")]
    if settings.worker_model != settings.supervisor_model:
        models.append((settings.worker_model, "specialists"))
    try:
        for model, role in models:
            before = rep.failed
            _check_model(rep, settings, model, role, timeout=30)
            if rep.failed > before and failed is not None:
                failed.add(model_name(model))
    except _Stop:
        pass
    return rep.failed == 0


def run_checks(online: bool = True) -> int:
    rep = Report()
    print("Checking the setup / Tarkistetaan asennus\n")

    # 1. Python and packages
    if sys.version_info >= (3, 11):
        rep.line(OK, f"Python {sys.version.split()[0]}")
    else:
        rep.line(FAIL, f"Python {sys.version.split()[0]} is too old",
                 "Install Python 3.11 or newer and create the virtual environment again.",
                 "Asenna Python 3.11 tai uudempi ja luo virtuaaliympäristö uudelleen.")
    missing = [m for m in ("agent_framework", "httpx", "pypdf", "dotenv")
               if importlib.util.find_spec(m) is None]
    if missing:
        rep.line(FAIL, f"Missing packages: {', '.join(missing)}",
                 "Activate the virtual environment and run: pip install -r requirements.txt",
                 "Aktivoi virtuaaliympäristö ja aja: pip install -r requirements.txt")
    else:
        rep.line(OK, "Packages installed")
    if sys.version_info < (3, 11):
        return _done(rep)  # nothing else can work before Python is updated

    # 2. .env and its values
    if not ENV_FILE.exists():
        rep.line(FAIL, ".env file is missing",
                 "Copy the template and fill it in: cp .env.example .env  (Windows: copy .env.example .env)",
                 "Kopioi malli ja täytä se: cp .env.example .env  (Windows: copy .env.example .env)")
        return _done(rep)
    rep.line(OK, ".env file found")
    key = os.getenv("LEHMUS_API_KEY", "").strip().strip('"').strip("'")
    if not key or key == KEY_PLACEHOLDER:
        rep.line(FAIL, "LEHMUS_API_KEY is not set" if not key else "LEHMUS_API_KEY is still the example value",
                 "Put your own Lehmus API key in .env: LEHMUS_API_KEY=...",
                 "Lisää oma Lehmus-avaimesi .env-tiedostoon: LEHMUS_API_KEY=...")
        return _done(rep)
    rep.line(OK, "LEHMUS_API_KEY is set (not shown)")

    from .config import SearchSpec, Settings, load_criteria  # imported here: may raise a setup error

    try:
        settings = Settings.from_env()
    except SystemExit as exc:
        rep.line(FAIL, "Settings in .env are not valid", str(exc).strip().splitlines()[0])
        return _done(rep)
    rep.line(OK, f"Models: supervisor {model_name(settings.supervisor_model)}, "
                 f"specialists {model_name(settings.worker_model)}")

    # 3. Search, criteria and regions files
    from .config import check_spec_regions, load_regions

    loaded = {}
    for label, path, loader in (("Search file", settings.search_file, SearchSpec.load),
                                ("Criteria file", settings.criteria_file, load_criteria),
                                ("Regions file", settings.regions_file, load_regions)):
        rel = _rel(path)
        if not path.exists():
            rep.line(FAIL, f"{label} not found: {rel}", "Fix the path in .env or restore the file.",
                     "Korjaa polku .env-tiedostossa tai palauta tiedosto.")
            continue
        try:
            loaded[label] = loader(path)
            rep.line(OK, f"{label}: {rel}")
        except (SystemExit, Exception) as exc:  # noqa: BLE001
            reason = next((ln for ln in str(exc).strip().splitlines() if ln.strip()), "")
            rep.line(FAIL, f"{label} {rel} is not valid: {reason[:200]}",
                     "Compare the file with the example in the repository and README (Changing the search).",
                     "Vertaa tiedostoa repositorion esimerkkiin ja README-ohjeeseen (Haun muuttaminen).")
    if "Search file" in loaded and "Regions file" in loaded:
        try:
            check_spec_regions(loaded["Search file"], loaded["Regions file"])
            rep.line(OK, "Search area: " + ", ".join(loaded["Search file"].regions))
        except SystemExit as exc:
            reason = next((ln for ln in str(exc).strip().splitlines() if ln.strip()), "")
            rep.line(FAIL, reason[:240], "Add the region and its municipalities to config/regions.toml.",
                     "Lisää maakunta kuntineen tiedostoon config/regions.toml.")
    try:
        settings.output_dir.mkdir(parents=True, exist_ok=True)
        probe = settings.output_dir / ".write_test"
        probe.write_text("ok")
        try:
            probe.unlink()
        except OSError:
            pass
        rep.line(OK, f"Output folder is writable: {_rel(settings.output_dir)}")
    except OSError as exc:
        rep.line(FAIL, f"Cannot write to {settings.output_dir}: {exc}",
                 "Fix LEADS_OUTPUT_DIR in .env.", "Korjaa .env-tiedoston LEADS_OUTPUT_DIR.")

    if not online:
        return _done(rep)

    # 4. Lehmus API: key, network (VPN) and every model in use
    models = [(settings.supervisor_model, "supervisor")]
    if settings.worker_model != settings.supervisor_model:
        models.append((settings.worker_model, "specialists"))
    try:
        for model, role in models:
            _check_model(rep, settings, model, role)
    except _Stop:
        pass

    # 5. Official open data: PRH (companies) and Verohallinto (taxable income)
    try:
        url = settings.prh_base_url.rstrip("/") + "/companies?businessId=1956255-6"
        with urllib.request.urlopen(url, timeout=30) as resp:
            rep.line(OK, f"PRH open data API answers (HTTP {resp.status})")
    except Exception as exc:  # noqa: BLE001
        rep.line(FAIL, f"PRH open data API not reachable ({exc})",
                 "The company search needs it. Check the internet connection, or try again later "
                 "(avoindata.prh.fi can be down for maintenance).",
                 "Yrityshaku tarvitsee sen. Tarkista verkkoyhteys tai yritä myöhemmin uudelleen "
                 "(avoindata.prh.fi voi olla huoltokatkolla).")
    if settings.tax_data_url:
        try:
            from .vero import newest_file

            with urllib.request.urlopen(settings.tax_data_url, timeout=30) as resp:
                link = newest_file(resp.read().decode("utf-8", errors="replace"), resp.geturl())
            if link:
                rep.line(OK, f"Tax open data found: {link.rsplit('/', 1)[-1]}")
            else:
                rep.line(FAIL, f"No corporate income tax file found on {settings.tax_data_url}",
                         "The page may have changed. Turn the tax data off with LEADS_USE_TAX_DATA=false and remove "
                         "min_taxable_income_eur from config/search.toml.",
                         "Sivu on voinut muuttua. Poista verotiedot käytöstä (LEADS_USE_TAX_DATA=false) ja poista "
                         "min_taxable_income_eur tiedostosta config/search.toml.")
        except Exception as exc:  # noqa: BLE001
            rep.line(FAIL, f"Tax open data not reachable ({exc})",
                     "Check the connection, or set LEADS_USE_TAX_DATA=false (no taxable income data).",
                     "Tarkista yhteys tai aseta LEADS_USE_TAX_DATA=false (ei verotettavan tulon tietoja).")
    else:
        rep.line(WARN, "Tax data is off (LEADS_USE_TAX_DATA=false): no taxable income, so "
                       "min_taxable_income_eur filters out every company")
    return _done(rep)


def _rel(path) -> str:
    try:
        return str(path.relative_to(PROJECT_ROOT))
    except ValueError:
        return str(path)


def _done(rep: Report) -> int:
    if rep.failed:
        print(f"\n{rep.failed} problem(s) found. Fix them and run again: python main.py --check")
        print(f"{rep.failed} ongelma(a). Korjaa ne ja aja uudelleen: python main.py --check")
        return 1
    print("\nEverything is ready. Start a run: python main.py")
    print("Kaikki valmiina. Käynnistä ajo: python main.py")
    return 0
