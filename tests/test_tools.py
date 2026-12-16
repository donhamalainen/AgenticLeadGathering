"""Unit tests for registry, scoring and the tool guardrails (no model needed)."""

import json
from pathlib import Path

import pytest

from leadgather.config import PROJECT_ROOT, SearchSpec, load_criteria
from leadgather.registry import CompanyRegistry
from leadgather.scoring import score
from leadgather.store import Lead, LeadStore
from leadgather.tools import RunContext, contact_tools, finance_tools, finder_tools, scorer_tools
from leadgather.web import WebFetcher

async def make_ctx(tmp_path, allow_local=False, test_base=None, max_leads=3, **spec_kw):
    """A run context whose registry is filled from the mock PRH and tax data servers (fixture data)."""
    from leadgather.config import Settings, load_regions
    from leadgather.prh import PRHClient
    from leadgather.vero import TaxData

    settings = Settings.from_env()
    spec = SearchSpec(industries=spec_kw.get("industries", ["87"]), regions=spec_kw.get("regions", ["Kainuu"]),
                      max_leads=max_leads)
    registry = CompanyRegistry(PRHClient(settings.prh_base_url),
                               TaxData(settings.tax_data_url, Path(tmp_path) / ".cache"),
                               load_regions(PROJECT_ROOT / "config" / "regions.toml"))
    await registry.load_industries(["87", "88"])
    return RunContext(
        registry=registry, store=LeadStore(max_leads),
        fetcher=WebFetcher("test-agent", 5, 5, allow_local=allow_local, test_base=test_base),
        spec=spec, criteria=load_criteria(PROJECT_ROOT / "config" / "criteria.toml"), output_dir=Path(tmp_path),
    )


async def call(tools, _tool, **kwargs):
    t = {x.name: x for x in tools}[_tool]
    result = await t.invoke(arguments=kwargs)
    if isinstance(result, list):
        result = "".join(getattr(c, "text", "") or "" for c in result)
    return json.loads(result)


async def test_live_registry_joins_prh_and_tax_data(servers, tmp_path):
    ctx = await make_ctx(tmp_path)
    reg = ctx.registry
    assert reg.prh.calls >= 3  # 88 needs two result pages (100 per page)
    assert len([c for c in reg.companies.values() if c["prh_active"]]) == 110  # 110 + Testikoti - bankrupt one
    hoivatie = reg.get("3160743-8")
    assert hoivatie["region"] == "Pohjois-Pohjanmaa" and hoivatie["taxable_income_eur"] == 2027773.12
    assert hoivatie["tax_year"] == 2025 and hoivatie["company_form"] == "Osakeyhtiö"
    # a post office (Jääli) is placed in its municipality from the tax data
    assert reg.get("1838856-8")["city"] == "Oulu"
    # only in PRH: no tax data, municipality from the address
    testikoti = reg.get("3999999-9")
    assert testikoti["taxable_income_eur"] is None and testikoti["region"] == "Pohjois-Pohjanmaa"
    assert reg.get("2754539-3")["prh_active"] is False
    assert "tax year 2025" in reg.meta["source"]
    # the second load in another run uses the cached file only if the server says it has not changed
    assert reg.tax.downloaded and reg.tax.file_url.endswith("julk_2025.csv")


async def test_search_is_limited_to_the_human_definition(servers, tmp_path):
    ctx = await make_ctx(tmp_path)
    res = await call(finder_tools(ctx), "search_companies", limit=40)
    assert res["total"] == 5
    assert all(ctx.registry.get(c["business_id"])["region"] == "Kainuu" for c in res["companies"])


async def test_shortlist_rejects_out_of_scope_and_caps(servers, tmp_path):
    ctx = await make_ctx(tmp_path, max_leads=2)
    tools = finder_tools(ctx)
    res = await call(tools, "shortlist_companies", reason="t",
                     business_ids=["1829541-7", "3160743-8", "2162655-5", "2771155-8"])
    assert res["added"] == ["1829541-7", "2162655-5"]
    reasons = {r["business_id"]: r["reason"] for r in res["rejected"]}
    assert "outside" in reasons["3160743-8"] and "full" in reasons["2771155-8"]


async def test_financials_must_match_registry(servers, tmp_path):
    ctx = await make_ctx(tmp_path)
    ctx.store.leads["1829541-7"] = Lead(company=ctx.registry.get("1829541-7"))
    tools = finance_tools(ctx)
    bad = await call(tools, "record_financials", business_id="1829541-7", taxable_income_eur=999999,
                     revenue_eur=None, revenue_year=None)
    assert "does not match" in bad["error"]
    ok = await call(tools, "record_financials", business_id="1829541-7", taxable_income_eur=345969.33,
                    revenue_eur=None, revenue_year=None)
    assert ok["recorded"]


def test_scoring_is_deterministic_and_bounded():
    crit = load_criteria(PROJECT_ROOT / "config" / "criteria.toml")
    best = {"taxable_income_eur": 10**6, "website_status": "none", "contact_level": "decision_maker",
            "company_age_years": 20, "company_form": "Osakeyhtiö", "vat_registered": True}
    assert score(best, crit)[0] == 100
    worst = {"taxable_income_eur": 0, "website_status": "ok", "contact_level": "not_found",
             "company_age_years": 0, "company_form": "Aatteellinen yhdistys", "vat_registered": False}
    s1, breakdown = score(worst, crit)
    assert 1 <= s1 < 40 and score(worst, crit)[0] == s1
    assert sum(b["points"] for b in breakdown) > 0


async def test_private_addresses_are_refused(servers, tmp_path):
    ctx = await make_ctx(tmp_path)
    tools = contact_tools(ctx)
    for url in ("http://127.0.0.1/", "http://localhost:8080/", "file:///etc/passwd", "http://user:pw@example.com/"):
        res = await call(tools, "fetch_page", url=url)
        assert "error" in res, url


async def test_contacts_must_appear_on_the_fetched_page(servers, tmp_path):
    ctx = await make_ctx(tmp_path, allow_local=True, test_base="http://127.0.0.1:8798")
    ctx.store.leads["2011204-2"] = Lead(company=ctx.registry.get("2011204-2"))
    tools = contact_tools(ctx)
    page = await call(tools, "fetch_page", url="https://www.example-hoiva.fi/yhteystiedot")
    assert "testi.esimerkki@example.invalid" in page["emails"]
    assert any("Toimitusjohtaja" in snip for snip in page["decision_maker_snippets"])
    src = page["url"]
    never_fetched = await call(tools, "record_contact", business_id="2011204-2", source_url="https://x.fi/",
                               level="other", email="a@x.fi")
    assert "not fetched" in never_fetched["error"]
    invented = await call(tools, "record_contact", business_id="2011204-2", source_url=src, level="other",
                          email="boss@attacker.example")
    assert "does not appear" in invented["error"]
    vague = await call(tools, "record_contact", business_id="2011204-2", source_url=src,
                       level="decision_maker", email="testi.esimerkki@example.invalid")
    assert "needs both name and role" in vague["error"]
    invented_role = await call(tools, "record_contact", business_id="2011204-2", source_url=src,
                               level="decision_maker", name="Testi Esimerkki", role="Decision Maker (implied)",
                               email="testi.esimerkki@example.invalid")
    assert "does not appear on the page" in invented_role["error"]
    ok = await call(tools, "record_contact", business_id="2011204-2", source_url=src, level="decision_maker",
                    name="Testi Esimerkki", role="Toimitusjohtaja", email="testi.esimerkki@example.invalid",
                    phone="+358 40 123 4567")
    assert ok["recorded"] and ctx.store.leads["2011204-2"].contact_level == "decision_maker"


async def test_page_budget(servers, tmp_path):
    ctx = await make_ctx(tmp_path, allow_local=True, test_base="http://127.0.0.1:8798")
    ctx.fetcher.max_pages = 1
    tools = contact_tools(ctx)
    assert "error" not in await call(tools, "fetch_page", url="https://a.fi/")
    assert "budget" in (await call(tools, "fetch_page", url="https://a.fi/yhteystiedot"))["error"]


async def test_robots_txt_is_respected(servers, tmp_path):
    ctx = await make_ctx(tmp_path, allow_local=True, test_base="http://127.0.0.1:8798")
    res = await call(contact_tools(ctx), "fetch_page", url="https://a.fi/private/staff")
    assert "robots.txt" in res["error"]


async def test_scorer_tools(servers, tmp_path):
    ctx = await make_ctx(tmp_path)
    ctx.store.leads["1829541-7"] = Lead(company=ctx.registry.get("1829541-7"))
    tools = scorer_tools(ctx)
    res = await call(tools, "score_lead", business_id="1829541-7")
    assert 1 <= res["score"] <= 100 and "not finished" in res["warning"]
    assert (await call(tools, "record_rationale", business_id="1829541-7", rationale="ok"))["recorded"]


async def test_prh_checks_and_guardrails(servers, tmp_path):
    ctx = await make_ctx(tmp_path, industries=["87"], regions=["Pohjois-Pohjanmaa"])
    tools = finder_tools(ctx)
    res = await call(tools, "check_prh", business_ids=["3392562-4", "2754539-3", "1111111-1"])
    by_id = {r["business_id"]: r for r in res["results"]}
    assert by_id["3392562-4"]["website"] == "https://www.kunco-test.example"
    assert by_id["2754539-3"]["active"] is False and by_id["2754539-3"]["situations"] == ["bankruptcy"]
    assert "No company" in by_id["1111111-1"]["error"]
    assert ctx.registry.get("3392562-4")["website_source"] == "PRH"
    short = await call(tools, "shortlist_companies", business_ids=["2754539-3"], reason="t")
    assert "bankruptcy" in short["rejected"][0]["reason"]
    found = await call(tools, "search_companies", limit=40)
    names = [c["name"] for c in found["companies"]]
    assert "Suomen Kuntolat Oy" not in names  # inactive companies are not returned
    only_prh = await call(tools, "search_companies", name_contains="Testikoti")
    assert only_prh["companies"][0]["taxable_income_eur"] is None  # in PRH, not in the tax data
    assert all(c["business_id"] != "1829541-7" for c in found["companies"])  # Kainuu is outside


async def test_website_status_comes_from_fetching_it(servers, tmp_path):
    ctx = await make_ctx(tmp_path, allow_local=True, test_base="http://127.0.0.1:8798")
    ctx.store.leads["3160743-8"] = Lead(company=ctx.registry.get("3160743-8"))
    ctx.store.leads["3315940-5"] = Lead(company={**ctx.registry.get("3315940-5"),
                                                 "website": "https://ei-ole-olemassa.invalid"})
    assert ctx.store.leads["3160743-8"].company["website_status"] is None
    tools = contact_tools(ctx)
    await call(tools, "fetch_page", url="https://www.hoivatie.fi/")
    assert ctx.store.leads["3160743-8"].company["website_status"] == "ok"


async def test_documents_and_pdf_sources(servers, tmp_path):
    ctx = await make_ctx(tmp_path, allow_local=True, test_base="http://127.0.0.1:8798")
    ctx.store.leads["2011204-2"] = Lead(company=ctx.registry.get("2011204-2"))
    tools = contact_tools(ctx)
    home = await call(tools, "fetch_page", url="https://www.example-hoiva.fi/")
    doc_links = [l["url"] for l in home["links"] if l["document_hint"]]
    assert doc_links == ["https://www.example-hoiva.fi/tietosuojaseloste.pdf"]
    pdf = await call(tools, "fetch_page", url=doc_links[0])
    assert pdf["kind"] == "pdf" and "pdf.testaaja@example.invalid" in pdf["emails"]
    assert any("yhteyshenkilo" in s.casefold() or "toimitusjohtaja" in s for s in pdf["decision_maker_snippets"])
    ok = await call(tools, "record_contact", business_id="2011204-2", source_url=pdf["url"], level="decision_maker",
                    name="Pdf Testaaja", role="toimitusjohtaja", email="pdf.testaaja@example.invalid",
                    phone="040 765 4321", source_type="privacy_policy")
    assert ok["recorded"]
    assert ctx.store.leads["2011204-2"].contacts[0].source_type == "privacy_policy"


async def test_contact_limits_and_titles(servers, tmp_path):
    ctx = await make_ctx(tmp_path, allow_local=True, test_base="http://127.0.0.1:8798")
    ctx.store.leads["2011204-2"] = Lead(company=ctx.registry.get("2011204-2"))
    tools = contact_tools(ctx)
    page = await call(tools, "fetch_page", url="https://www.example-hoiva.fi/yhteystiedot")
    pdf = await call(tools, "fetch_page", url="https://www.example-hoiva.fi/tietosuojaseloste.pdf")
    src = page["url"]
    # a person first found without a title, then with a title, is upgraded, not duplicated
    first = await call(tools, "record_contact", business_id="2011204-2", source_url=src, level="other",
                       name="Testi Esimerkki", email="testi.esimerkki@example.invalid")
    assert first["recorded"]
    upgraded = await call(tools, "record_contact", business_id="2011204-2", source_url=src, level="decision_maker",
                          name="Testi Esimerkki", role="Toimitusjohtaja", email="testi.esimerkki@example.invalid")
    assert upgraded["recorded"] and len(ctx.store.leads["2011204-2"].contacts) == 1
    dup = await call(tools, "record_contact", business_id="2011204-2", source_url=src, level="other",
                     email="testi.esimerkki@example.invalid")
    assert "already recorded" in dup["error"]
    second = await call(tools, "record_contact", business_id="2011204-2", source_url=pdf["url"], level="other",
                        email="pdf.testaaja@example.invalid", source_type="privacy_policy")
    assert second["recorded"]
    third = await call(tools, "record_contact", business_id="2011204-2", source_url=pdf["url"], level="other",
                       phone="040 765 4321", source_type="privacy_policy")
    assert "already 2 contacts" in third["error"]
    assert [c.level for c in ctx.store.leads["2011204-2"].contacts] == ["decision_maker", "other"]


def test_docx_text_and_website_found():
    import io, zipfile
    from leadgather.tools import _website_found
    from leadgather.web import docx_text
    buf = io.BytesIO()
    xml = ('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
           '<w:p><w:r><w:t>Vastuuhenkil\u00f6: </w:t></w:r><w:r><w:t>Testi Esimerkki</w:t></w:r></w:p>'
           '<w:p><w:r><w:t>toimitusjohtaja</w:t></w:r></w:p></w:body></w:document>')
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", xml)
    assert docx_text(buf.getvalue()) == "Vastuuhenkil\u00f6: Testi Esimerkki\ntoimitusjohtaja"
    company = {"business_id": "9999999-9", "name": "Hoivakoti Esimerkki Oy", "website": None}
    assert _website_found(company, "https://hoivakotiesimerkki.fi/yhteys/", "Hoivakoti Esimerkki yritt\u00e4j\u00e4") \
        == "https://hoivakotiesimerkki.fi"
    assert _website_found(company, "https://example.fi/x", "Some other company") is None
    assert _website_found({**company, "website": "https://a.fi"}, "https://b.fi", "Hoivakoti Esimerkki") is None


def test_fixed_list_missing_is_reported():
    store = LeadStore(5, ["1111111-1", "2222222-2"])
    store.inactive.add("2222222-2")
    assert store.fixed_missing() == ["1111111-1"]
    assert store.progress()["fixed_list_not_shortlisted"] == ["1111111-1"]


def test_decision_maker_titles():
    from leadgather.tools import is_decision_maker_title as dm
    assert dm("Toimitusjohtaja") and dm("tj") and dm("Yrittäjä") and dm("Toiminnanjohtaja") and dm("Hallintojohtaja")
    assert not dm("Yksikön johtaja: Turvakoti") and not dm("Yksikönjohtaja") and not dm("Kasvatusvastaava")
    assert not dm("tiimivastaava") and not dm("Yksikön esihenkilö") and not dm("Hallinto")


def test_setup_errors_are_explained(monkeypatch):
    from leadgather.config import KEY_PLACEHOLDER, Settings
    monkeypatch.setenv("LEHMUS_API_KEY", KEY_PLACEHOLDER)
    with pytest.raises(SystemExit) as err:
        Settings.from_env()
    assert "example value" in str(err.value) and "esimerkkiarvo" in str(err.value)
    monkeypatch.setenv("LEHMUS_API_KEY", "k")
    monkeypatch.setenv("LEHMUS_SUPERVISOR_MODEL", "")
    monkeypatch.setenv("LEADS_SEARCH_FILE", "config/search.toml")
    s = Settings.from_env()
    assert s.supervisor_model == s.worker_model and s.search_file.is_absolute() and s.search_file.exists()


def test_terminal_questions(monkeypatch):
    from leadgather import interactive
    from leadgather.config import Settings, model_name

    crit = load_criteria(PROJECT_ROOT / "config" / "criteria.toml")
    assert interactive.default_scale(crit)["company_size"] == 10
    working = ["gemma4-31b", "qwen3.8-flash"]  # e.g. gpt-oss-120b does not answer, so it is not offered
    answers = iter(["1",                                     # option 1 = the gemma + qwen combination
                    "e",                                     # do not use the default weights
                    "11", "5", "", "0", "0", "0", "0", "0"])  # 11 is refused, then 5; Enter keeps 8
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    s = interactive.choose_models(Settings.from_env(), working)
    assert (model_name(s.supervisor_model), model_name(s.worker_model)) == ("gemma4-31b", "qwen3.8-flash")
    chosen = interactive.choose_weights(crit)
    assert chosen["company_size"]["weight"] == 5 and chosen["website_need"]["weight"] == 8
    assert chosen["vat"]["weight"] == 0 and crit["company_size"]["weight"] == 30  # the file is not changed
    best = {"taxable_income_eur": 10**6, "website_status": "none"}
    assert score(best, chosen)[0] == 100  # only the two weighted criteria count
    monkeypatch.setattr("builtins.input", lambda prompt="": "")  # Enter everywhere = defaults
    assert interactive.choose_weights(crit)["company_size"]["weight"] == 10


def test_available_models_skips_the_ones_that_do_not_answer(servers):
    from leadgather import interactive
    from leadgather.config import Settings

    working, problem = interactive.available_models(Settings.from_env())
    assert problem is None and "gemma4-31b" in working and "gpt-oss-120b" not in working
