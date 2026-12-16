"""Deterministic lead scoring (1-100) from human-defined criteria (config/criteria.toml).

The LLM never invents a score: the LeadScorer agent calls this code through a tool, and the
breakdown shows exactly which criterion produced how many points (success criterion SC4).
"""

from __future__ import annotations


def _subscore(criterion: dict, value) -> tuple[float, str]:
    if value is None:
        return float(criterion.get("missing", 0.0)), "missing"
    if "bands" in criterion:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return float(criterion.get("missing", 0.0)), "missing"
        sub = None
        for threshold, s in sorted(criterion["bands"], key=lambda b: b[0]):
            if number >= threshold:
                sub = s
        return float(sub if sub is not None else 0.0), str(value)
    key = str(value).lower() if isinstance(value, bool) else str(value)
    mapping = criterion["map"]
    if key in mapping:
        return float(mapping[key]), key
    return float(criterion.get("missing", 0.0)), f"{key} (not in map)"


def score(view: dict, criteria: dict) -> tuple[int, list[dict]]:
    total_weight = sum(float(c["weight"]) for c in criteria.values())
    weighted = 0.0
    breakdown = []
    for name, c in criteria.items():
        sub, shown = _subscore(c, view.get(c["field"]))
        points = float(c["weight"]) * sub
        weighted += points
        breakdown.append({
            "criterion": name, "field": c["field"], "value": shown, "subscore": round(sub, 3),
            "weight": c["weight"], "points": round(points, 2),
        })
    final = round(1 + 99 * weighted / total_weight) if total_weight else 1
    return max(1, min(100, final)), breakdown
