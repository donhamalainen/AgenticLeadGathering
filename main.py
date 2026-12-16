"""Agentic lead gathering system.

The human defines the search in config/search.toml and the rating criteria in
config/criteria.toml (command-line options override the search file).

When started in a terminal, the program asks for the model and the weight (0-10) of each
rating criterion; Enter keeps the default. --no-input skips the questions.

Usage:
    python main.py                                      # asks the model and the criteria weights
    python main.py --no-input                           # no questions: .env and the config files as is
    python main.py --industries 87 --regions Kainuu     # override the field and area
    python main.py --municipalities Oulu Kempele --max-leads 4
    python main.py --model qwen3.8-flash                # choose the model for all agents
    python main.py --supervisor-model gemma4-31b --worker-model qwen3.8-flash
    python main.py --list-models
    python main.py --quiet                              # print only the summary
    python main.py --check                              # check .env, files, VPN and models
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from leadgather.config import LEHMUS_MODELS, SearchSpec, Settings, with_models


async def main() -> int:
    ap = argparse.ArgumentParser(description="Agentic lead gathering system")
    ap.add_argument("--industries", nargs="+", help="TOL industry codes, e.g. 87 88")
    ap.add_argument("--regions", nargs="+", help="Regions (maakunta), e.g. Pohjois-Pohjanmaa Kainuu")
    ap.add_argument("--municipalities", nargs="+", help="Optional municipalities, e.g. Oulu Kempele")
    ap.add_argument("--max-leads", type=int, help="How many companies to research")
    ap.add_argument("--search-file", help="Alternative search definition file")
    ap.add_argument("--model", help="Model for all agents: a name from --list-models or a raw Lehmus model id")
    ap.add_argument("--supervisor-model", help="Model for the LeadSupervisor only")
    ap.add_argument("--worker-model", help="Model for the four specialist agents only")
    ap.add_argument("--list-models", action="store_true", help="Show the model names you can use")
    ap.add_argument("--quiet", action="store_true", help="Only print the final summary")
    ap.add_argument("--debug", action="store_true", help="Show the full Python error if the run fails")
    ap.add_argument("--no-input", action="store_true",
                    help="Do not ask the model and the criteria weights; use .env and config/criteria.toml")
    ap.add_argument("--check", action="store_true",
                    help="Check the setup (.env, packages, files, Lehmus key, VPN, models, PRH) and exit")
    args = ap.parse_args()

    if args.check:
        from leadgather.doctor import run_checks

        return run_checks()

    if args.list_models:
        for name, model_id in LEHMUS_MODELS.items():
            print(f"  {name:18} {model_id}")
        return 0
    settings = with_models(Settings.from_env(), args.model, args.supervisor_model, args.worker_model)
    # imported here so that --check and --list-models work even before the packages are installed
    from leadgather import interactive
    from leadgather.config import load_criteria
    from leadgather.tracing import Tracer
    from leadgather.workflow import run_job

    spec = SearchSpec.load(
        args.search_file or settings.search_file,
        industries=args.industries, regions=args.regions,
        municipalities=args.municipalities, max_leads=args.max_leads,
    )
    from leadgather.doctor import preflight

    criteria = load_criteria(settings.criteria_file)
    ask = not args.no_input and sys.stdin.isatty()
    ask_model = ask and not (args.model or args.supervisor_model or args.worker_model)
    if ask:
        if ask_model:
            working, problem = interactive.available_models(settings)
            if problem or not working:
                what = {"key": "Lehmus rejected the API key / Lehmus hylkäsi API-avaimen",
                        "network": "Lehmus is not reachable: is the VPN on? / Lehmukseen ei saada yhteyttä: "
                                   "onko VPN päällä?"}.get(problem, "No model answers right now / "
                                                                   "Mikään malli ei vastaa juuri nyt")
                print(f"\n{what}\nCheck the setup / Tarkista asennus: python main.py --check")
                return 1
            settings = interactive.choose_models(settings, working)
        criteria = interactive.choose_weights(criteria)
        print(interactive.summary(settings, spec, criteria))
        if not interactive.confirm():
            print("Cancelled / Peruttu.")
            return 0
    else:
        print(interactive.summary(settings, spec, criteria))
    if not ask_model and not preflight(settings):  # models chosen in the terminal were checked already
        print("\nThe run was not started. Choose another model, or check the VPN: python main.py --check\n"
              "Ajoa ei aloitettu. Valitse toinen malli tai tarkista VPN: python main.py --check")
        return 1
    tracer = Tracer(settings.output_dir, verbose=not args.quiet)
    try:
        result = await run_job(settings, spec, tracer, criteria)
    except Exception as exc:  # noqa: BLE001
        if args.debug:
            raise
        text = f"{type(exc).__name__}: {exc}"
        timeout = any(k in text.casefold() for k in ("timed out", "timeout", "connect"))
        print(f"\nThe run stopped / Ajo keskeytyi: {text[:300]}")
        if timeout:
            print("Lehmus did not answer in time. Check the University VPN, or try another model.\n"
                  "Lehmus ei vastannut ajoissa. Tarkista yliopiston VPN tai kokeile toista mallia.")
        print(f"Trace / Loki: {tracer.path}\nFull error / Koko virhe: python main.py --debug")
        return 1

    if args.quiet:
        print(result.summary)
    print("\nFiles written:")
    for path in [*result.files, result.stats["trace_file"]]:
        print(f"  {path}")
    print(f"({result.stats['tool_calls']} tool calls, {result.stats['seconds']} s)")
    return 0 if result.files else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
