"""Rules engine: map scan findings to issues.

Rules live in YAML (``rules.yaml`` plus any ``*.yaml`` in the user's ``rules`` folder, which can
override built-in rules by id). A rule looks like::

    - id: storage.free.low
      category: storage            # cpu|memory|storage|gpu|network|software|security|power
      severity: warning            # critical|warning|info
      for_each: storage.volumes    # optional: evaluate once per list item ...
      as: vol                      # ... exposed under this name (default "item")
      key: "{vol.mount}"           # optional: makes issue ids unique per item
      when:                        # condition tree: all / any / not / leaf
        all:
          - {fact: vol.free_percent, op: lt, value: 15}
          - {fact: vol.free_percent, op: ge, value: 5}
      title: "Drive {vol.mount} is low on space ({vol.free_percent}% free)"
      explanation: ...
      causes: [...]
      steps: [...]
      fix: {id: clear_temp_files}  # optional link to a fix executor, params may use templates
      learn_more: [{title: ..., url: ...}]
      search: "Windows free up disk space"

Leaf operators: eq ne lt le gt ge in not_in contains matches exists missing true false
len_gt len_ge. ``value`` may reference another fact: ``{fact: memory.rated_speed_mhz, mul: 0.9}``.
A leaf whose fact is missing (None) is false, so absent sensors never create issues.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

import yaml

from werepair.core.models import Category, Issue, Severity

log = logging.getLogger(__name__)

OPS = {"eq", "ne", "lt", "le", "gt", "ge", "in", "not_in", "contains", "matches", "exists", "missing", "true",
       "false", "len_gt", "len_ge"}
_TEMPLATE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_.]*)(?::([^{}]*))?\}")
_MISSING = object()


class RulesError(ValueError):
    """Raised when a rules file is malformed."""


@dataclass
class Rule:
    id: str
    category: Category
    severity: Severity
    title: str
    when: dict[str, Any]
    explanation: str = ""
    causes: list[str] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)
    for_each: str | None = None
    alias: str = "item"
    key: str | None = None
    fix: dict[str, Any] | None = None
    learn_more: list[dict[str, str]] = field(default_factory=list)
    search: str = ""
    penalty: int | None = None


# --------------------------------------------------------------------------- facts & templates

def resolve(ctx: dict[str, Any], path: str) -> Any:
    """Resolve a dotted path (``storage.volumes.0.mount``) in nested dicts/lists. Missing -> None."""
    cur: Any = ctx
    for part in path.split("."):
        if isinstance(cur, dict):
            cur = cur.get(part, _MISSING)
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return None
        if cur is _MISSING:
            return None
    return cur


def render(template: Any, ctx: dict[str, Any]) -> Any:
    """Fill ``{dotted.path[:format]}`` placeholders. A string that is exactly one placeholder keeps its type."""
    if isinstance(template, dict):
        return {k: render(v, ctx) for k, v in template.items()}
    if isinstance(template, list):
        return [render(v, ctx) for v in template]
    if not isinstance(template, str):
        return template
    whole = _TEMPLATE.fullmatch(template)
    if whole and not whole.group(2):
        return resolve(ctx, whole.group(1))

    def sub(m: re.Match[str]) -> str:
        val = resolve(ctx, m.group(1))
        if val is None:
            return "?"
        if m.group(2):
            try:
                return format(val, m.group(2))
            except (ValueError, TypeError):
                return str(val)
        if isinstance(val, float) and val.is_integer():
            val = int(val)
        if isinstance(val, list):
            return ", ".join(str(v) for v in val)
        return str(val)
    return _TEMPLATE.sub(sub, template)


# --------------------------------------------------------------------------- conditions

def _num(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _value(spec: Any, ctx: dict[str, Any]) -> Any:
    if isinstance(spec, dict) and "fact" in spec:
        v = resolve(ctx, spec["fact"])
        if v is not None and "mul" in spec:
            n = _num(v)
            v = None if n is None else n * float(spec["mul"])
        return v
    return spec


def evaluate(cond: dict[str, Any], ctx: dict[str, Any]) -> bool:
    """Evaluate a condition tree against a context."""
    if "all" in cond:
        return all(evaluate(c, ctx) for c in cond["all"])
    if "any" in cond:
        return any(evaluate(c, ctx) for c in cond["any"])
    if "not" in cond:
        return not evaluate(cond["not"], ctx)
    op = cond["op"]
    actual = resolve(ctx, cond["fact"])
    if op == "exists":
        return actual is not None
    if op == "missing":
        return actual is None
    if actual is None:
        return False
    if op == "true":
        return actual is True
    if op == "false":
        return actual is False
    expected = _value(cond.get("value"), ctx)
    if expected is None and op not in ("eq", "ne"):
        return False
    if op in ("lt", "le", "gt", "ge"):
        a, e = _num(actual), _num(expected)
        if a is None or e is None:
            return False
        return {"lt": a < e, "le": a <= e, "gt": a > e, "ge": a >= e}[op]
    if op == "eq":
        return actual == expected
    if op == "ne":
        return actual != expected
    if op == "in":
        return actual in (expected or [])
    if op == "not_in":
        return actual not in (expected or [])
    if op == "contains":
        if isinstance(actual, str):
            return str(expected).lower() in actual.lower()
        return expected in actual if isinstance(actual, (list, dict)) else False
    if op == "matches":
        return re.search(str(expected), str(actual), re.I) is not None
    if op in ("len_gt", "len_ge"):
        if not hasattr(actual, "__len__"):
            return False
        n = len(actual)
        return n > int(expected) if op == "len_gt" else n >= int(expected)
    raise RulesError(f"Unknown operator {op!r}")


# --------------------------------------------------------------------------- loading

def _validate_cond(cond: Any, rid: str) -> None:
    if not isinstance(cond, dict):
        raise RulesError(f"{rid}: condition must be a mapping")
    if "all" in cond or "any" in cond:
        items = cond.get("all", cond.get("any"))
        if not isinstance(items, list) or not items:
            raise RulesError(f"{rid}: all/any needs a non-empty list")
        for c in items:
            _validate_cond(c, rid)
    elif "not" in cond:
        _validate_cond(cond["not"], rid)
    else:
        if "fact" not in cond or "op" not in cond:
            raise RulesError(f"{rid}: leaf condition needs 'fact' and 'op'")
        if isinstance(cond["op"], bool):  # YAML 1.1 reads bare true/false as booleans
            cond["op"] = "true" if cond["op"] else "false"
        if cond["op"] not in OPS:
            raise RulesError(f"{rid}: unknown operator {cond['op']!r}")


def parse_rule(raw: dict[str, Any]) -> Rule:
    rid = raw.get("id")
    if not rid:
        raise RulesError("rule without id")
    for req in ("category", "severity", "title", "when"):
        if req not in raw:
            raise RulesError(f"{rid}: missing '{req}'")
    try:
        cat, sev = Category(raw["category"]), Severity(raw["severity"])
    except ValueError as exc:
        raise RulesError(f"{rid}: {exc}") from exc
    _validate_cond(raw["when"], rid)
    fix = raw.get("fix")
    if isinstance(fix, str):
        fix = {"id": fix}
    return Rule(id=rid, category=cat, severity=sev, title=raw["title"], when=raw["when"],
                explanation=raw.get("explanation", "").strip(), causes=list(raw.get("causes", [])),
                steps=list(raw.get("steps", [])), for_each=raw.get("for_each"), alias=raw.get("as", "item"),
                key=raw.get("key"), fix=fix, learn_more=list(raw.get("learn_more", [])),
                search=raw.get("search", ""), penalty=raw.get("penalty"))


def load_rules(paths: Iterable[Path]) -> list[Rule]:
    """Load and validate rules from YAML files. Later files override earlier ones by id."""
    rules: dict[str, Rule] = {}
    for path in paths:
        with open(path, encoding="utf-8") as fh:
            doc = yaml.safe_load(fh) or {}
        items = doc.get("rules", doc) if isinstance(doc, dict) else doc
        if not isinstance(items, list):
            raise RulesError(f"{path}: expected a list of rules")
        seen_in_file: set[str] = set()
        for raw in items:
            rule = parse_rule(raw)
            if rule.id in seen_in_file:
                raise RulesError(f"duplicate rule id {rule.id} in {path}")
            seen_in_file.add(rule.id)
            rules[rule.id] = rule
    return list(rules.values())


# --------------------------------------------------------------------------- engine

class RulesEngine:
    """Evaluate rules against scan section data."""

    def __init__(self, rules: list[Rule]) -> None:
        self.rules = rules

    def evaluate(self, sections: dict[str, dict[str, Any]]) -> list[Issue]:
        """``sections`` maps section name -> data dict (only sections that were collected)."""
        issues: list[Issue] = []
        for rule in self.rules:
            try:
                issues.extend(self._run_rule(rule, sections))
            except RulesError:
                raise
            except Exception:  # noqa: BLE001 - one bad rule must not break the scan
                log.exception("Rule %s failed", rule.id)
        order = {Severity.CRITICAL: 0, Severity.WARNING: 1, Severity.INFO: 2}
        issues.sort(key=lambda i: (order[i.severity], i.category.value, i.title))
        return issues

    def _run_rule(self, rule: Rule, sections: dict[str, dict[str, Any]]) -> list[Issue]:
        base: dict[str, Any] = dict(sections)
        if rule.for_each:
            items = resolve(base, rule.for_each)
            if not isinstance(items, list):
                return []
            contexts = [{**base, rule.alias: it, "index": i} for i, it in enumerate(items)]
        else:
            contexts = [base]
        out = []
        for ctx in contexts:
            if not evaluate(rule.when, ctx):
                continue
            key = render(rule.key, ctx) if rule.key else (str(ctx.get("index")) if rule.for_each else None)
            issue_id = f"{rule.id}:{key}" if key not in (None, "") else rule.id
            fix = None
            if rule.fix:
                fix = {"id": rule.fix["id"], "params": render(rule.fix.get("params", {}), ctx)}
            out.append(Issue(
                id=issue_id, rule_id=rule.id, title=render(rule.title, ctx), category=rule.category,
                severity=rule.severity, explanation=render(rule.explanation, ctx),
                causes=[render(c, ctx) for c in rule.causes], steps=[render(s, ctx) for s in rule.steps],
                evidence=_evidence(rule.when, ctx), fix=fix,
                learn_more=[{"title": render(lm.get("title", ""), ctx), "url": lm.get("url", "")} for lm in rule.learn_more],
                search_query=render(rule.search, ctx) if rule.search else render(rule.title, ctx),
                penalty=rule.penalty if rule.penalty is not None else 0,
            ))
        return out


def _evidence(cond: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    """Collect the fact values a rule looked at, for display as 'evidence'."""
    out: dict[str, Any] = {}

    def walk(c: dict[str, Any]) -> None:
        for k in ("all", "any"):
            for sub in c.get(k, []):
                walk(sub)
        if "not" in c:
            walk(c["not"])
        if "fact" in c:
            v = resolve(ctx, c["fact"])
            if not isinstance(v, (dict, list)) or (isinstance(v, list) and len(v) <= 10):
                out[c["fact"]] = v
    walk(cond)
    return out
