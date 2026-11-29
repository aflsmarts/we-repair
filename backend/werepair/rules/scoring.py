"""Health score: per-category scores (0-100) and a weighted overall score."""
from __future__ import annotations

from collections import defaultdict

from werepair.core.models import Category, HealthScore, Issue, Severity

DEFAULT_PENALTY = {Severity.CRITICAL: 40, Severity.WARNING: 12, Severity.INFO: 4}
#: sections that feed each category; a category with none of them collected gets no score
CATEGORY_SECTIONS: dict[Category, tuple[str, ...]] = {
    Category.CPU: ("cpu",),
    Category.MEMORY: ("memory",),
    Category.STORAGE: ("storage",),
    Category.GPU: ("gpu",),
    Category.NETWORK: ("network",),
    Category.SOFTWARE: ("os", "updates", "drivers", "startup", "apps", "services", "events", "processes", "perf"),
    Category.SECURITY: ("security",),
    Category.POWER: ("battery", "power"),
}
WEIGHTS = {Category.SECURITY: 1.5, Category.STORAGE: 1.5, Category.SOFTWARE: 1.2}
#: one critical issue caps the overall score so the dashboard never looks "green" with a failing disk
CRITICAL_CAP = 69


def score(issues: list[Issue], collected_sections: set[str]) -> HealthScore:
    """Compute category and overall scores.

    Repeated hits of the same rule (e.g. five old drivers) are capped at twice the rule's penalty
    so one noisy rule cannot zero a category. Rule penalties combine multiplicatively.
    """
    per_rule: dict[tuple[Category, str], int] = defaultdict(int)
    caps: dict[tuple[Category, str], int] = {}
    for i in issues:
        p = i.penalty or DEFAULT_PENALTY[i.severity]
        k = (i.category, i.rule_id)
        per_rule[k] += p
        caps[k] = 2 * p
    # Multiplicative: each rule removes a share of what is left, so many small issues lower the
    # score steadily without slamming it to zero.
    remaining: dict[Category, float] = defaultdict(lambda: 1.0)
    for k, v in per_rule.items():
        remaining[k[0]] *= max(0.0, 1 - min(v, caps[k]) / 100)

    cats: dict[str, int | None] = {}
    total = weight_sum = 0.0
    for cat, secs in CATEGORY_SECTIONS.items():
        if not collected_sections.intersection(secs):
            cats[cat.value] = None
            continue
        s = round(100 * remaining[cat])
        cats[cat.value] = s
        w = WEIGHTS.get(cat, 1.0)
        total += s * w
        weight_sum += w
    overall = round(total / weight_sum) if weight_sum else 0
    if any(i.severity is Severity.CRITICAL for i in issues):
        overall = min(overall, CRITICAL_CAP)
    return HealthScore(overall=max(0, min(100, overall)), categories=cats)
