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


def choose_models(settings: Settings) -> Settings:
    names = list(LEHMUS_MODELS)
    print("\nModel / Malli")
    for i, name in enumerate(names, 1):
        note = MODEL_NOTES.get(name, "")
        print(f"  {i}. {name:18} {note}")
    combo_no = len(names) + 1
    print(f"  {combo_no}. {COMBO[0]} + {COMBO[1]}  supervisor {COMBO[0]}, specialists {COMBO[1]} "
          f"/ supervisor {COMBO[0]}, asiantuntijat {COMBO[1]}")
    sup, wrk = model_name(settings.supervisor_model), model_name(settings.worker_model)
    if (sup, wrk) == COMBO:
        default = str(combo_no)
    elif sup == wrk and sup in names:
        default = str(names.index(sup) + 1)
    else:
        default = sup if sup == wrk else f"{sup}+{wrk}"
    while True:
        answer = _ask("Choose a number or a name / Valitse numero tai nimi", default)
        if answer.isdigit() and 1 <= int(answer) <= combo_no:
            if int(answer) == combo_no:
                return with_models(settings, COMBO[0], worker=COMBO[1])
            return with_models(settings, names[int(answer) - 1])
        if "+" in answer:
            a, b = (x.strip() for x in answer.split("+", 1))
            return with_models(settings, a, worker=b)
        if answer in LEHMUS_MODELS:
            return with_models(settings, answer)
        if not answer.isdigit() and _ask(f"  '{answer}' is not in the list. Use it as a Lehmus model id? / "
                                         "Ei listalla. Käytetäänkö Lehmuksen mallitunnuksena? (y/n)", "n"
                                         ).casefold() in {"y", "yes", "k", "kyllä"}:
            return with_models(settings, answer)
        print(f"  Give a number 1-{combo_no} / Anna numero 1-{combo_no}")


def default_scale(criteria: dict) -> dict[str, int]:
    """The weights of criteria.toml on a 0-10 scale (the largest weight = 10)."""
    top = max((float(c["weight"]) for c in criteria.values()), default=0) or 1
    return {name: round(float(c["weight"]) / top * 10) for name, c in criteria.items()}


def choose_weights(criteria: dict) -> dict:
    defaults = default_scale(criteria)
    print("\nRating criteria: importance 0-10 (0 = not used) / Pisteytyskriteerit: tärkeys 0-10 (0 = ei käytössä)")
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
