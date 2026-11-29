"""Rules engine: operators, iteration, templates, validation, the built-in rules file and scoring."""
from __future__ import annotations

import textwrap

import pytest

from werepair.core.models import Category, Severity
from werepair.fixes.actions import all_fixes
from werepair.rules import BUILTIN_RULES, RulesEngine, RulesError, default_engine, load_rules
from werepair.rules.engine import evaluate, parse_rule, render, resolve
from werepair.rules.scoring import CRITICAL_CAP, score

CTX = {"cpu": {"temp": 91.5, "model": "Ryzen", "ok": True, "flags": ["a", "b"]},
       "memory": {"speed": 2133, "rated": 3600}, "disks": [{"m": "C:", "free": 3}, {"m": "D:", "free": 50}]}


@pytest.mark.parametrize("cond,expected", [
    ({"fact": "cpu.temp", "op": "ge", "value": 90}, True),
    ({"fact": "cpu.temp", "op": "lt", "value": 90}, False),
    ({"fact": "cpu.model", "op": "eq", "value": "Ryzen"}, True),
    ({"fact": "cpu.model", "op": "ne", "value": "Intel"}, True),
    ({"fact": "cpu.model", "op": "contains", "value": "ryz"}, True),
    ({"fact": "cpu.model", "op": "matches", "value": "^ry"}, True),
    ({"fact": "cpu.model", "op": "in", "value": ["Ryzen", "Xeon"]}, True),
    ({"fact": "cpu.model", "op": "not_in", "value": ["Ryzen"]}, False),
    ({"fact": "cpu.ok", "op": "true"}, True),
    ({"fact": "cpu.ok", "op": "false"}, False),
    ({"fact": "cpu.flags", "op": "len_gt", "value": 1}, True),
    ({"fact": "cpu.flags", "op": "contains", "value": "a"}, True),
    ({"fact": "cpu.nothing", "op": "missing"}, True),
    ({"fact": "cpu.nothing", "op": "exists"}, False),
    ({"fact": "cpu.nothing", "op": "gt", "value": 0}, False),          # missing data never triggers
    ({"fact": "memory.speed", "op": "lt", "value": {"fact": "memory.rated", "mul": 0.9}}, True),
    ({"fact": "disks.0.free", "op": "lt", "value": 5}, True),
    ({"all": [{"fact": "cpu.temp", "op": "gt", "value": 1}, {"not": {"fact": "cpu.ok", "op": "false"}}]}, True),
    ({"any": [{"fact": "cpu.temp", "op": "lt", "value": 1}, {"fact": "cpu.ok", "op": "true"}]}, True),
])
def test_operators(cond, expected):
    assert evaluate(cond, CTX) is expected


def test_resolve_and_render():
    assert resolve(CTX, "disks.1.m") == "D:" and resolve(CTX, "disks.9.m") is None
    assert render("CPU {cpu.model} at {cpu.temp:.0f} °C, {cpu.missing}", CTX) == "CPU Ryzen at 92 °C, ?"
    assert render("{cpu.temp}", CTX) == 91.5                         # whole-placeholder keeps the type
    assert render({"p": ["{cpu.model}"]}, CTX) == {"p": ["Ryzen"]}


def test_for_each_produces_one_issue_per_item():
    rule = parse_rule({"id": "t.disk", "category": "storage", "severity": "warning", "for_each": "disks", "as": "d",
                       "key": "{d.m}", "title": "{d.m} low", "when": {"fact": "d.free", "op": "lt", "value": 10},
                       "fix": {"id": "clear_temp_files", "params": {"drive": "{d.m}"}}})
    issues = RulesEngine([rule]).evaluate(CTX)
    assert [i.id for i in issues] == ["t.disk:C:"]
    assert issues[0].fix == {"id": "clear_temp_files", "params": {"drive": "C:"}}
    assert issues[0].evidence == {"d.free": 3}


@pytest.mark.parametrize("raw,msg", [
    ({"category": "cpu", "severity": "info", "title": "t", "when": {"fact": "a", "op": "eq"}}, "without id"),
    ({"id": "x", "category": "nope", "severity": "info", "title": "t", "when": {"fact": "a", "op": "eq"}}, "x:"),
    ({"id": "x", "category": "cpu", "severity": "info", "title": "t", "when": {"fact": "a", "op": "bogus"}}, "operator"),
    ({"id": "x", "category": "cpu", "severity": "info", "title": "t", "when": {"all": []}}, "non-empty"),
    ({"id": "x", "category": "cpu", "severity": "info", "when": {"fact": "a", "op": "eq"}}, "missing 'title'"),
])
def test_validation_errors(raw, msg):
    with pytest.raises(RulesError, match=msg):
        parse_rule(raw)


def test_yaml_bare_true_is_accepted(tmp_path):
    f = tmp_path / "r.yaml"
    f.write_text(textwrap.dedent("""
        rules:
          - id: t.flag
            category: cpu
            severity: info
            title: flag
            when: {fact: cpu.ok, op: true}
    """))
    assert RulesEngine(load_rules([f])).evaluate(CTX)[0].rule_id == "t.flag"


def test_user_rules_override_builtin(tmp_path):
    user = tmp_path / "user.yaml"
    user.write_text("rules:\n  - {id: cpu.temp.high, category: cpu, severity: critical, title: custom, "
                    "when: {fact: cpu.temperature_c, op: ge, value: 50}}\n")
    rules = {r.id: r for r in load_rules([BUILTIN_RULES, user])}
    assert rules["cpu.temp.high"].severity is Severity.CRITICAL and rules["cpu.temp.high"].title == "custom"


def test_duplicate_ids_in_one_file(tmp_path):
    f = tmp_path / "dup.yaml"
    rule = "  - {id: a, category: cpu, severity: info, title: t, when: {fact: x, op: exists}}\n"
    f.write_text("rules:\n" + rule + rule)
    with pytest.raises(RulesError, match="duplicate"):
        load_rules([f])


def test_builtin_rules_file_is_valid_and_large():
    engine = default_engine()
    assert len(engine.rules) >= 40
    fix_ids = {f.id for f in all_fixes()}
    for r in engine.rules:
        assert r.explanation and r.steps, f"{r.id} needs an explanation and steps"
        if r.fix:
            assert r.fix["id"] in fix_ids, f"{r.id} references unknown fix {r.fix['id']}"
        for lm in r.learn_more:
            assert lm["url"].startswith("https://")
    assert {r.category for r in engine.rules} == set(Category)


def test_demo_scan_triggers_expected_issues(demo_sections):
    issues = default_engine().evaluate(demo_sections)
    ids = {i.rule_id for i in issues}
    assert {"security.firewall.off", "storage.free.low", "startup.heavy", "power.plan.saver", "services.failed",
            "drivers.problem_devices", "network.wifi.weak", "gpu.tdr.resets"} <= ids
    assert "storage.free.critical" not in ids
    assert issues[0].severity is Severity.CRITICAL                    # sorted by severity
    assert len({i.id for i in issues}) == len(issues)                 # ids are unique


def test_healthy_machine_has_no_critical(demo_sections):
    s = demo_sections
    s["security"].update(firewall_all_on=True, firewall_off_profiles=[])
    issues = default_engine().evaluate(s)
    assert not [i for i in issues if i.severity is Severity.CRITICAL]


def test_scoring(demo_sections):
    issues = default_engine().evaluate(demo_sections)
    h = score(issues, set(demo_sections))
    assert 0 <= h.overall <= CRITICAL_CAP                             # firewall-off critical caps the score
    assert h.categories["memory"] == 100
    assert h.categories["security"] < h.categories["network"]
    assert score([], {"cpu"}).categories["gpu"] is None               # no data -> no score
    assert score([], {"cpu"}).overall == 100
