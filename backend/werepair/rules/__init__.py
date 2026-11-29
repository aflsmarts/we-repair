"""Rules engine and health scoring."""
from __future__ import annotations

from pathlib import Path

from werepair.core.platform import data_dir, resource_path
from werepair.rules.engine import Rule, RulesEngine, RulesError, load_rules

BUILTIN_RULES = resource_path("rules", "rules.yaml")


def rule_files() -> list[Path]:
    """Built-in rules first, then user rule files (which may override built-ins by id)."""
    user_dir = data_dir() / "rules"
    user = sorted(user_dir.glob("*.yaml")) if user_dir.exists() else []
    return [BUILTIN_RULES, *user]


def default_engine() -> RulesEngine:
    return RulesEngine(load_rules(rule_files()))


__all__ = ["Rule", "RulesEngine", "RulesError", "load_rules", "default_engine", "rule_files", "BUILTIN_RULES"]
