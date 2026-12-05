"""Plain data objects passed between the collector, the diagnosers and the remediator."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Severity(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


@dataclass
class PodSnapshot:
    """What we know about one unhealthy pod at collection time."""

    namespace: str
    name: str
    phase: str
    owner_kind: str | None = None
    owner_name: str | None = None
    restart_count: int = 0
    waiting_reason: str | None = None
    last_terminated_reason: str | None = None
    last_exit_code: int | None = None
    events: list[str] = field(default_factory=list)
    log_tail: str = ""

    @property
    def ref(self) -> str:
        return f"{self.namespace}/{self.name}"


@dataclass
class Action:
    """A remediation the agent may propose. Only kinds in remediation.ALLOWED_ACTIONS can run."""

    kind: str
    namespace: str
    target: str
    params: dict = field(default_factory=dict)

    def describe(self) -> str:
        extra = f" {self.params}" if self.params else ""
        return f"{self.kind} {self.namespace}/{self.target}{extra}"


@dataclass
class Diagnosis:
    pod: str
    issue: str
    likely_cause: str
    severity: Severity
    evidence: list[str] = field(default_factory=list)
    suggested_action: Action | None = None
    manual_steps: list[str] = field(default_factory=list)
    source: str = "rules"  # "rules" or "llm"
