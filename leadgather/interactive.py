"""Questions asked in the terminal before a run: the model, and the weight of each rating criterion (0-10).

Enter keeps the default shown in brackets. Skipped with --no-input, or when the input is not a
terminal (for example in scripts), and the model question is skipped when a model is given on the
command line.
"""

from __future__ import annotations

import copy

from .config import LEHMUS_MODELS, SearchSpec, Settings, model_name, with_models

# Results of our model comparison (docs/EVALUATION.md)
MODEL_NOTES = {
    "gemma4-31b": "fast and steady / nopea ja tasainen",
    "qwen3.8-flash": "found the most decision-makers, slower / löysi eniten päättäjiä, hitaampi",
}
COMBO = ("gemma4-31b", "qwen3.8-flash")


def _ask(prompt: str, default: str) -> str:
    try:
        answer = input(f"{prompt} [{default}]: ").strip()
    except EOFError:
        return default
    return answer or default


def available_models(settings: Settings) -> tuple[list[str], str | None]:
    """Ask Lehmus which models answer right now (all at once, a few seconds).
    Returns the working model names and an error ('network' or 'key') if Lehmus itself failed."""
    from concurrent.futures import ThreadPoolExecutor

    from .doctor import model_status

    print("\nChecking which models answer on Lehmus ... / Tarkistetaan, mitkä mallit vastaavat ...", flush=True)
    names = list(LEHMUS_MODELS)
    with ThreadPoolExecutor(max_workers=len(names)) as pool:
        status = dict(zip(names, pool.map(lambda n: model_status(settings, LEHMUS_MODELS[n]), names)))
    for problem in ("key", "network"):
        if all(v == problem for v in status.values()):
            return [], problem
    return [n for n in names if status[n] == "ok"], None


def choose_models(settings: Settings, working: list[str]) -> Settings:
    """Lists only the models that answer; the recommended one is the default (Enter)."""
    options: list[tuple[str, str, str]] = []  # (label, supervisor, specialists)
    if all(m in working for m in COMBO):
        options.append((f"{COMBO[0]} + {COMBO[1]}", *COMBO))
    options += [(n, n, n) for n in working]
    print("\nModel / Malli")
    for i, (label, _, _) in enumerate(options, 1):
        if label == f"{COMBO[0]} + {COMBO[1]}":
            note = "recommended: steady supervisor, thorough research / suositus: vakaa ohjaaja, perusteellinen haku"
        else:
            note = MODEL_NOTES.get(label, "")
        print(f"  {i}. {label:28} {note}")
    current = (model_name(settings.supervisor_model), model_name(settings.worker_model))
    default = next((i for i, (_, a, b) in enumerate(options, 1) if (a, b) == current), 1)
    while True:
        answer = _ask("Choose a number / Valitse numero", str(default))
        if answer.isdigit() and 1 <= int(answer) <= len(options):
            _, sup, wrk = options[int(answer) - 1]
            return with_models(settings, sup, worker=wrk)
        print(f"  Give a number 1-{len(options)} / Anna numero 1-{len(options)}")


def default_scale(criteria: dict) -> dict[str, int]:
    """The weights of criteria.toml on a 0-10 scale (the largest weight = 10)."""
    top = max((float(c["weight"]) for c in criteria.values()), default=0) or 1
    return {name: round(float(c["weight"]) / top * 10) for name, c in criteria.items()}


def choose_weights(criteria: dict) -> dict:
    defaults = default_scale(criteria)
    print("\nRating criteria, importance 0-10 / Pisteytyskriteerit, tärkeys 0-10:")
    for name, c in criteria.items():
        print(f"  {defaults[name]:>2}  {name:15} {c.get('description_fi') or c.get('description', '')}")
    if _ask("Use these? / Käytetäänkö näitä? (y/n, k/e)", "y").casefold() in {"y", "yes", "k", "kyllä", "kylla"}:
        chosen = copy.deepcopy(criteria)
        for name, c in chosen.items():
            c["weight"] = defaults[name]
        return chosen
    print("Give each criterion 0-10 (0 = not used, Enter = keep) / Anna jokaiselle 0-10 (0 = ei käytössä, "
          "Enter = pidä)")
    while True:
        chosen = copy.deepcopy(criteria)
        for name, c in chosen.items():
            print(f"  {name}: {c.get('description', '')}")
            if c.get("description_fi"):
                print(f"  {' ' * len(name)}  {c['description_fi']}")
            while True:
                answer = _ask("    0-10", str(defaults[name]))
                if answer.isdigit() and 0 <= int(answer) <= 10:
                    c["weight"] = int(answer)
                    break
                print("    Give a whole number 0-10 / Anna kokonaisluku 0-10")
        if any(c["weight"] > 0 for c in chosen.values()):
            return chosen
        print("  At least one criterion must be above 0 / Vähintään yhden kriteerin pitää olla yli 0")


def summary(settings: Settings, spec: SearchSpec, criteria: dict) -> str:
    total = sum(float(c["weight"]) for c in criteria.values()) or 1
    weights = ", ".join(f"{n} {c['weight']} ({float(c['weight']) / total:.0%})"
                        for n, c in criteria.items() if float(c["weight"]) > 0)
    return (f"\nSearch / Haku: {spec.describe()}\n"
            f"Models / Mallit: supervisor {model_name(settings.supervisor_model)}, "
            f"specialists / asiantuntijat {model_name(settings.worker_model)}\n"
            f"Weights / Painot: {weights}")


def confirm() -> bool:
    answer = _ask("Start the run? / Aloitetaanko ajo? (y/n, k/e)", "y").casefold()
    return answer in {"y", "yes", "k", "kyllä", "kylla", "j", "ja"}
