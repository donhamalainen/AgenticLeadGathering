"""Compare models on the same companies with the same criteria.

    python -m eval.compare_models --models gemma4-31b qwen3.8-flash --companies 12
    python -m eval.compare_models --models gemma4-31b qwen3.8-27b --companies 10 --runs 2
    python -m eval.compare_models --models gemma4-31b+qwen3.8-flash --runs 3   # supervisor+workers

The companies are fixed in advance so every model researches exactly the same leads: the N
companies with the highest taxable income inside the search definition (config/search.toml,
here widened to the regions given with --regions), fetched live from PRH and the tax data. Each model then runs the whole multi-agent
system --runs times. Writes outputs/compare_<time>.md (table for the report), a JSON file, and
one SC1 verification sheet per model and run with the source text around every contact.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import traceback
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from leadgather.config import SearchSpec, Settings, load_criteria, model_name, with_models
from leadgather.tracing import Tracer
from leadgather.workflow import build_context, run_job

from .run_eval import check_run


async def pick_companies(settings: Settings, spec: SearchSpec, n: int) -> list[dict]:
    """The n companies with the highest taxable income in the search area, fetched live (PRH + tax data)."""
    ctx = build_context(settings, spec)
    await ctx.load_search_area()
    return ctx.search(sort="taxable_income")[:n]


def sheet_with_evidence(path: Path, files: list[str]) -> None:
    """SC1 sheet with the source text around each contact, so a human can check it quickly."""
    leads = json.loads(Path(next(f for f in files if Path(f).name.startswith("leads_") and f.endswith(".json")))
                       .read_text(encoding="utf-8"))
    evidence = json.loads(Path(next(f for f in files if Path(f).name.startswith("evidence_"))).read_text("utf-8"))
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["business_id", "name", "website", "contact_level", "contact_name", "contact_role",
                    "contact_email", "contact_source", "source_type", "evidence_text", "note", "correct", "comment"])
        for lead in leads:
            c = lead["company"]
            contacts = lead["contacts"] or [None]
            for ct in contacts[:1]:
                if ct is None:
                    w.writerow([c["business_id"], c["name"], c.get("website") or "", lead.get("contact_level") or
                                "not_found", "", "", "", "", "", "", lead.get("contact_note", ""), "", ""])
                    continue
                page = evidence.get(ct["source_url"], "")
                key = ct["name"] or ct["email"] or ""
                i = page.find(key) if key else -1
                snippet = " ".join(page[max(0, i - 150):i + 200].split()) if i >= 0 else ""
                w.writerow([c["business_id"], c["name"], c.get("website") or "", ct["level"], ct["name"] or "",
                            ct["role"] or "", ct["email"] or "", ct["source_url"], ct.get("source_type", ""),
                            snippet, "", "", ""])


def fmt(v) -> str:
    if v is None:
        return "–"
    return f"{v:.0%}" if isinstance(v, float) else str(v)


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="+", default=["gemma4-31b", "qwen3.8-flash"])
    ap.add_argument("--companies", type=int, default=12, help="How many companies (10-15 recommended)")
    ap.add_argument("--runs", type=int, default=1, help="Runs per model")
    ap.add_argument("--regions", nargs="+", default=["Pohjois-Pohjanmaa", "Kainuu"])
    args = ap.parse_args()

    base = Settings.from_env()
    spec = SearchSpec.load(base.search_file, regions=args.regions)
    criteria = load_criteria(base.criteria_file)
    print("Fetching the companies of the search area from PRH and the tax data ...", flush=True)
    picked = await pick_companies(base, spec, args.companies)
    ids = [c["business_id"] for c in picked]
    spec = replace(spec, business_ids=ids, max_leads=len(ids))
    print(f"{len(ids)} companies (same for every model): " + ", ".join(c["name"] for c in picked))
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    results: dict[str, list[dict]] = {}
    for model in args.models:
        # "A+B" = supervisor model A with worker model B (e.g. gemma4-31b+qwen3.8-flash)
        sup, _, wrk = model.partition("+")
        settings = replace(with_models(base, sup, worker=wrk or None),
                           max_pages_per_run=max(base.max_pages_per_run, 8 * len(ids)))
        name = model_name(settings.worker_model)
        if settings.supervisor_model != settings.worker_model:
            name = f"{model_name(settings.supervisor_model)}+{name}"
        results[name] = []
        for run in range(1, args.runs + 1):
            print(f"\n=== {name}, run {run}/{args.runs} ===", flush=True)
            try:
                res = await run_job(settings, spec, Tracer(settings.output_dir, verbose=False))
                if not res.files:
                    raise RuntimeError("nothing exported")
                row = {"run": run, "ok": True, **check_run(res.files, criteria),
                       "tool_calls": res.stats["tool_calls"], "seconds": res.stats["seconds"],
                       "resumes": res.stats.get("resumes", 0), "trace": Path(res.stats["trace_file"]).name}
                leads = json.loads(Path(next(f for f in res.files if f.endswith(".json")
                                             and Path(f).name.startswith("leads_"))).read_text("utf-8"))
                row["other_contact"] = sum(l.get("contact_level") == "other" for l in leads)
                row["not_found"] = sum(l.get("contact_level") in (None, "not_found") for l in leads)
                # leads whose best contact (decision-maker first) came from a document, not a contact page
                best = [sorted(l["contacts"], key=lambda c: c["level"] != "decision_maker")[:1] for l in leads]
                row["from_documents"] = sum(1 for b in best for c in b
                                            if c.get("source_type", "contact_page") != "contact_page")
                calls = [json.loads(x) for x in open(res.stats["trace_file"], encoding="utf-8")]
                rc = [c for c in calls if c.get("kind") == "tool_call" and c.get("tool") == "record_contact"]
                row["contacts_rejected"] = sum('"error"' in str(c.get("result", "")) for c in rc)
                row["contacts_tried"] = len(rc)
                sheet = settings.output_dir / f"verify_SC1_{name}_run{run}_{stamp}.csv"
                sheet_with_evidence(sheet, res.files)
                row["SC1_sheet"] = sheet.name
            except Exception as exc:  # noqa: BLE001
                traceback.print_exc()
                row = {"run": run, "ok": False, "error": str(exc)}
            results[name].append(row)
            print("   " + json.dumps(row), flush=True)

    lines = [f"# Model comparison ({datetime.now():%Y-%m-%d %H:%M})", "",
             f"Same {len(ids)} companies for every model ({', '.join(args.regions)}), same criteria, "
             f"{args.runs} run(s) per model.", "",
             "| Model | Runs OK (SC5) | Leads processed | Decision-maker found | Other contact | Not found | "
             "From documents | Contacts rejected by guardrails | Financials correct (SC2) | Sourced values (SC3) | "
             "Fabricated (SC3) | Traceable scores (SC4) | Avg time | Avg tool calls |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    summary = {}
    for name, rows in results.items():
        ok = [r for r in rows if r.get("ok")]
        avg = lambda k: sum(r[k] for r in ok) / len(ok) if ok else None  # noqa: E731
        worst = lambda k: min((r[k] for r in ok if r[k] is not None), default=None)  # noqa: E731
        s = {
            "runs_ok": f"{len(ok)}/{len(rows)}",
            "leads": f"{avg('leads'):.1f}/{len(ids)}" if ok else "–",
            "rejected": (f"{sum(r['contacts_rejected'] for r in ok)}/{sum(r['contacts_tried'] for r in ok)}"
                         if ok else "–"),
            "decision_maker": f"{avg('SC1_decision_maker_found'):.1f}/{len(ids)}" if ok else "–",
            "other": f"{avg('other_contact'):.1f}" if ok else "–",
            "not_found": f"{avg('not_found'):.1f}" if ok else "–",
            "from_documents": f"{avg('from_documents'):.1f}" if ok else "–",
            "SC2": worst("SC2_financials_correct"), "SC3": worst("SC3_sourced_values"),
            "fabricated": sum(r["SC3_fabricated_values"] for r in ok), "SC4": worst("SC4_traceable_scores"),
            "seconds": f"{avg('seconds'):.0f} s" if ok else "–", "tool_calls": f"{avg('tool_calls'):.0f}" if ok else "–",
        }
        summary[name] = s
        lines.append(f"| {name} | {s['runs_ok']} | {s['leads']} | {s['decision_maker']} | {s['other']} | "
                     f"{s['not_found']} | {s['from_documents']} | {s['rejected']} | {fmt(s['SC2'])} | {fmt(s['SC3'])} | {s['fabricated']} | "
                     f"{fmt(s['SC4'])} | {s['seconds']} | {s['tool_calls']} |")
    lines += ["", "SC1 (contact correct and correctly labelled) is checked by a human in the verify_SC1_*.csv "
              "sheets (evidence_text shows the source), then: python -m eval.run_eval --score-sheet FILE"]
    out = base.output_dir / f"compare_{stamp}"
    Path(f"{out}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    Path(f"{out}.json").write_text(json.dumps({"companies": ids, "summary": summary, "runs": results}, indent=2),
                                   encoding="utf-8")
    print("\n" + "\n".join(lines) + f"\n\nSaved {out}.md and {out}.json")


if __name__ == "__main__":
    asyncio.run(main())
