"""Core data models shared by collectors, the rules engine, fixes and the API."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class Severity(str, Enum):
    """How serious an issue is."""

    CRITICAL = "critical"
    WARNING = "warning"
    INFO = "info"


class Category(str, Enum):
    """Dashboard categories. Every rule maps to exactly one."""

    CPU = "cpu"
    MEMORY = "memory"
    STORAGE = "storage"
    GPU = "gpu"
    NETWORK = "network"
    SOFTWARE = "software"
    SECURITY = "security"
    POWER = "power"


class SectionStatus(str, Enum):
    """Outcome of a single collector run."""

    OK = "ok"
    PARTIAL = "partial"          # some fields were "Not available"
    UNAVAILABLE = "unavailable"  # the collector does not apply / sensor missing
    ERROR = "error"              # unexpected failure (logged, never fatal)


@dataclass
class SectionResult:
    """Data produced by one collector."""

    name: str
    label: str
    status: SectionStatus
    data: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    duration_ms: int = 0

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["status"] = self.status.value
        return d


@dataclass
class Issue:
    """A detected problem produced by a rule."""

    id: str                 # unique per scan: rule id + optional item key
    rule_id: str
    title: str
    category: Category
    severity: Severity
    explanation: str
    causes: list[str]
    steps: list[str]
    evidence: dict[str, Any] = field(default_factory=dict)
    fix: dict[str, Any] | None = None      # {"id": fix_id, "params": {...}}
    learn_more: list[dict[str, str]] = field(default_factory=list)
    search_query: str = ""
    penalty: int = 0

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["category"] = self.category.value
        d["severity"] = self.severity.value
        return d


@dataclass
class HealthScore:
    """Overall and per-category health (0-100)."""

    overall: int
    categories: dict[str, int | None]   # None = no data for that category

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
