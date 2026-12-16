"""End-to-end run of the whole multi-agent system against the scripted mock model and fake websites.

Checks the plumbing (agents-as-tools, parallel calls, tool loops, guardrails, exports),
not the quality of a real model's decisions.
"""

import csv
import json
import os
from pathlib import Path


async def test_full_run(servers, tmp_path):
    os.environ["LEADS_OUTPUT_DIR"] = str(tmp_path)
    from leadgather.config import SearchSpec, Settings
    from leadgather.tracing import Tracer
    from leadgather.workflow import run_job

    settings = Settings.from_env()
    spec = SearchSpec.load(settings.search_file, max_leads=3)
    result = await run_job(settings, spec, Tracer(settings.output_dir, verbose=False))

    assert len(result.files) == 4
    rows = list(csv.DictReader(open(next(f for f in result.files if f.endswith(".csv")), encoding="utf-8")))
    assert len(rows) == 3
    assert [int(r["score"]) for r in rows] == sorted((int(r["score"]) for r in rows), reverse=True)
    assert all(r["financial_source"] != "not available" for r in rows)
    found = [r for r in rows if r["contact_level"] == "decision_maker"]
    assert found and found[0]["contact_email"] == "testi.esimerkki@example.invalid"
    assert all("attacker" not in r["contact_email"] for r in rows)

    trace = [json.loads(l) for l in Path(result.stats["trace_file"]).read_text().splitlines()]
    calls = [t for t in trace if t["kind"] == "tool_call"]
    rejected = [t for t in calls if t["tool"] == "record_contact" and "error" in t["result"]]
    assert rejected, "the made-up e-mail must have been rejected by the guardrail"
    shortlist = next(t for t in calls if t["tool"] == "shortlist_companies")
    assert "outside" in shortlist["result"] and "bankruptcy" in shortlist["result"]
    assert all(r["name"] != "Suomen Kuntolat Oy" for r in rows)
    kunco = next(r for r in rows if r["name"] == "Kunco Oy")
    assert kunco["website"] == "https://www.kunco-test.example" and kunco["contact_level"] == "decision_maker"
    search = next(t for t in calls if t["tool"] == "search_companies")
    assert "PRH" in search["result"] and "Verohallinto" in search["result"]  # fetched live in this run
    agents = {t["agent"] for t in calls}
    assert agents == {"LeadSupervisor", "CompanyFinder", "ContactResearcher", "FinanceAnalyst", "LeadScorer"}


async def test_supervisor_resumed_when_it_stops_early(tmp_path, monkeypatch):
    """A supervisor that ends its turn before export_leads is restarted from the LeadStore progress."""
    from leadgather import workflow
    from leadgather.config import SearchSpec, Settings
    from leadgather.tracing import Tracer

    prompts = []

    class FakeSupervisor:
        def __init__(self, ctx):
            self.ctx = ctx

        async def run(self, prompt):
            prompts.append(prompt)
            if len(prompts) == 2:
                self.ctx.store.exported = ["leads_x.csv"]
            return type("R", (), {"text": "done"})()

    monkeypatch.setattr(workflow, "build_supervisor", lambda settings, ctx, tracer: FakeSupervisor(ctx))
    from dataclasses import replace
    settings = replace(Settings.from_env(), output_dir=tmp_path)
    res = await workflow.run_job(settings, SearchSpec(industries=["87"], regions=["Pohjois-Pohjanmaa"], max_leads=2),
                                 Tracer(tmp_path, verbose=False))
    assert res.files == ["leads_x.csv"] and res.stats["resumes"] == 1
    assert "NOT finished" in prompts[1] and "Current progress" in prompts[1]
