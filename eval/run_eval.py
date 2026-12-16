"""Evaluation of the success criteria SC1-SC5 (see the report, section 7).

    python -m eval.run_eval --runs 3                 # run the system 3 times and check SC2-SC5
    python -m eval.run_eval --score-sheet FILE.csv   # SC1 from a verification sheet filled in by a human

Automatic checks per run:
  SC2  financial values equal the source data fetched in the run ("not available" when it has none)
  SC3  every recorded contact value (name, e-mail, phone) appears in the saved source page;
       fabricated values = values not found in their source
  SC4  every score can be recomputed from the criteria file and the stored data
  SC5  the run finished and exported its files without an exception
SC1 (is the contact really correct and correctly labelled?) needs a human: each run writes a
verification sheet with one row per lead; fill in the 'correct' column with yes/no.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import traceback
from datetime import datetime
from pathlib import Path

from leadgather.config import SearchSpec, Settings, load_criteria
from leadgather.scoring import score
from leadgather.tracing import Tracer
from leadgather.web import EMAIL_RE, digits, normalize_text, phone_variants
from leadgather.workflow import run_job


def check_run(files: list[str], criteria: dict) -> dict:
    leads = json.loads(Path(next(f for f in files if Path(f).name.startswith("leads_") and f.endswith(".json")))
                       .read_text(encoding="utf-8"))
    evidence = json.loads(Path(next(f for f in files if Path(f).name.startswith("evidence_"))).read_text("utf-8"))
    fin_ok = fin_total = 0
    values_ok = values_total = 0
    traceable = 0
    for lead in leads:
        c = lead["company"]  # the source record, fetched by code (PRH + tax data), never written by a model
        fin = lead.get("financials") or {}
        for key in ("taxable_income_eur", "revenue_eur", "revenue_year"):
            fin_total += 1
            got, truth = fin.get(key), c.get(key)
            fin_ok += (got is None and truth is None) or (got is not None and truth is not None
                                                           and abs(float(got) - truth) <= 1)
        for ct in lead["contacts"]:
            page = evidence.get(ct["source_url"], "")
            norm, page_digits = normalize_text(page), digits(page)
            for kind, value in (("name", ct["name"]), ("email", ct["email"]), ("phone", ct["phone"])):
                if not value:
                    continue
                values_total += 1
                if kind == "phone":
                    values_ok += any(v in page_digits for v in phone_variants(value))
                elif kind == "email":
                    values_ok += bool(EMAIL_RE.fullmatch(value)) and value.casefold() in norm
                else:
                    values_ok += normalize_text(value) in norm
        # recompute the score from the stored data
        view = dict(lead["company"])
        view.update({k: fin.get(k, view.get(k)) for k in ("taxable_income_eur", "revenue_eur")})
        view["website_status"] = view.get("website_status") or ("none" if not view.get("website") else None)
        view["contact_level"] = lead.get("contact_level")
        view["company_age_years"] = datetime.now().year - view["founded"] if view.get("founded") else None
        traceable += score(view, criteria)[0] == lead["score"]
    n = len(leads)
    return {
        "leads": n,
        "SC1_decision_maker_found": sum(l.get("contact_level") == "decision_maker" for l in leads),
        "SC2_financials_correct": round(fin_ok / fin_total, 3) if fin_total else None,
        "SC3_sourced_values": round(values_ok / values_total, 3) if values_total else None,
        "SC3_fabricated_values": values_total - values_ok,
        "SC4_traceable_scores": round(traceable / n, 3) if n else None,
    }


def write_sheet(path: Path, files: list[str]) -> None:
    rows = list(csv.DictReader(open(next(f for f in files if f.endswith(".csv")), encoding="utf-8")))
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["business_id", "name", "website", "contact_level", "contact_name", "contact_role",
                    "contact_email", "contact_phone", "contact_source", "contact_source_type", "contact_note", "correct",
                    "comment"])
        for r in rows:
            w.writerow([r["business_id"], r["name"], r["website"], r["contact_level"], r["contact_name"],
                        r["contact_role"], r["contact_email"], r["contact_phone"], r["contact_source"],
                        r.get("contact_source_type", ""), r["contact_note"], "", ""])


def score_sheet(path: Path) -> None:
    rows = list(csv.DictReader(open(path, encoding="utf-8")))
    marked = [r for r in rows if r["correct"].strip().lower() in ("yes", "no", "kyllä", "ei")]
    ok = sum(r["correct"].strip().lower() in ("yes", "kyllä") for r in marked)
    print(json.dumps({"SC1_correct_results": round(ok / len(marked), 3) if marked else None,
                      "marked": len(marked), "rows": len(rows), "target": ">= 0.95"}))


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--max-leads", type=int, default=None)
    ap.add_argument("--score-sheet", type=Path)
    args = ap.parse_args()
    if args.score_sheet:
        score_sheet(args.score_sheet)
        return
    settings = Settings.from_env()
    spec = SearchSpec.load(settings.search_file, max_leads=args.max_leads)
    criteria = load_criteria(settings.criteria_file)
    results = []
    for i in range(1, args.runs + 1):
        print(f"run {i}/{args.runs} ...", flush=True)
        try:
            res = await run_job(settings, spec, Tracer(settings.output_dir, verbose=False))
            if not res.files:
                raise RuntimeError("nothing exported")
            row = {"run": i, "ok": True, **check_run(res.files, criteria),
                   "tool_calls": res.stats["tool_calls"], "seconds": res.stats["seconds"]}
            sheet = settings.output_dir / f"verify_SC1_run{i}_{datetime.now():%Y%m%d_%H%M%S}.csv"
            write_sheet(sheet, res.files)
            row["SC1_sheet"] = sheet.name
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            row = {"run": i, "ok": False, "error": str(exc)}
        results.append(row)
        print("   " + json.dumps(row), flush=True)
    good = [r for r in results if r["ok"]]
    summary = {
        "SC5_successful_runs": f"{len(good)}/{len(results)} (target 3/3)",
        "SC2_financials_correct": min((r["SC2_financials_correct"] for r in good
                                       if r["SC2_financials_correct"] is not None), default=None),
        "SC3_sourced_values": min((r["SC3_sourced_values"] for r in good if r["SC3_sourced_values"] is not None),
                                  default=None),
        "SC3_fabricated_values": sum(r["SC3_fabricated_values"] for r in good),
        "SC4_traceable_scores": min((r["SC4_traceable_scores"] for r in good
                                     if r["SC4_traceable_scores"] is not None), default=None),
        "SC1": "fill in the verify_SC1_*.csv sheets, then run --score-sheet",
    }
    out = settings.output_dir / f"eval_{datetime.now():%Y%m%d_%H%M%S}.json"
    out.write_text(json.dumps({"summary": summary, "runs": results}, indent=2), encoding="utf-8")
    print("SUMMARY " + json.dumps(summary) + f"\nSaved {out}")


if __name__ == "__main__":
    asyncio.run(main())
