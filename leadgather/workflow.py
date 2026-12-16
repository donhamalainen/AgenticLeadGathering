"""Runs one lead-research job: build the context, start the supervisor, collect the results."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from .agents import build_supervisor
from .config import SearchSpec, Settings, check_spec_regions, load_criteria, load_regions
from .prh import PRHClient
from .registry import CompanyRegistry
from .vero import TaxData
from .store import LeadStore
from .tools import RunContext
from .tracing import Tracer
from .web import WebFetcher


@dataclass
class RunResult:
    summary: str
    files: list[str] = field(default_factory=list)
    stats: dict = field(default_factory=dict)
    store: LeadStore | None = None


def build_context(settings: Settings, spec: SearchSpec, criteria: dict | None = None) -> RunContext:
    settings.output_dir.mkdir(parents=True, exist_ok=True)
    regions = load_regions(settings.regions_file)
    check_spec_regions(spec, regions)
    prh = PRHClient(settings.prh_base_url)
    tax = TaxData(settings.tax_data_url, settings.output_dir / ".cache") if settings.tax_data_url else None
    return RunContext(
        registry=CompanyRegistry(prh, tax, regions),
        store=LeadStore(spec.max_leads, spec.business_ids),
        fetcher=WebFetcher(settings.user_agent, settings.fetch_timeout_s, settings.max_pages_per_run,
                           allow_local=settings.allow_local_urls, test_base=settings.test_web_base),
        spec=spec,
        criteria=criteria or load_criteria(settings.criteria_file),
        output_dir=settings.output_dir,
    )


def check_requirements() -> None:
    """Fail early when a package from requirements.txt is missing (e.g. an old virtual environment)."""
    import importlib.util

    missing = [m for m in ("pypdf", "httpx", "agent_framework") if importlib.util.find_spec(m) is None]
    if missing:
        raise RuntimeError(f"missing packages: {', '.join(missing)}. Run: pip install -r requirements.txt")


MAX_RESUMES = 2  # restarts of a supervisor that stopped before export_leads


async def run_job(settings: Settings, spec: SearchSpec, tracer: Tracer, criteria: dict | None = None) -> RunResult:
    check_requirements()
    ctx = build_context(settings, spec, criteria)
    supervisor = build_supervisor(settings, ctx, tracer)
    task = (
        "Find, research and rate new sales leads for the user's company (it sells websites and digital services).\n"
        f"Search definition (set by the user, do not change): {spec.describe()}\n"
        f"Rating criteria (set by the user): {', '.join(ctx.criteria)}"
    )
    tracer.task(task)
    tracer._write("config", supervisor_model=settings.supervisor_model, worker_model=settings.worker_model,
                  prh=settings.prh_base_url, tax_data=settings.tax_data_url,
                  weights={n: c["weight"] for n, c in ctx.criteria.items()})
    response = await supervisor.run(task)
    resumes = 0
    # The shared LeadStore (blackboard) keeps every result, so a supervisor that stopped early can be
    # restarted from the current progress instead of starting the whole job again.
    for attempt in range(1, MAX_RESUMES + 1):
        if ctx.store.exported:
            break
        progress = json.dumps(ctx.store.progress(), ensure_ascii=False)
        resumes = attempt
        tracer._write("resume", attempt=attempt, reason="export_leads was not called")
        response = await supervisor.run(
            f"{task}\n\nThe job was started earlier but is NOT finished: export_leads has not been called. "
            f"Do not start over. Current progress from get_progress:\n{progress}\n"
            "Continue from here: finish the contact research and financials of leads that are still pending, "
            "score every unscored lead, call export_leads, then write the summary."
        )
    summary = response.text.strip() or "The supervisor finished without a summary (see the trace)."
    tracer.final(summary)
    if not ctx.store.exported:
        tracer.error("LeadSupervisor", "export_leads was not called; partial results are in the trace")
    stats = {**tracer.summary(), "resumes": resumes}
    return RunResult(summary=summary, files=list(ctx.store.exported), stats=stats, store=ctx.store)
