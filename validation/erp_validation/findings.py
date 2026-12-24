"""Findings, severities and the aggregate report object."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Sequence

ERROR = "ERROR"
WARN = "WARN"
INFO = "INFO"

SEVERITY_ORDER = {ERROR: 0, WARN: 1, INFO: 2}


@dataclass(frozen=True)
class Finding:
    rule: str
    severity: str
    subject: str
    message: str
    detail: Dict[str, Any] = field(default_factory=dict)
    #: why the rule failed, with the numbers and documents involved
    explanation: str = ""
    #: the smallest concrete change that would make the rule pass
    suggested_fix: str = ""

    def __post_init__(self) -> None:
        if self.severity not in SEVERITY_ORDER:
            raise ValueError(f"unknown severity {self.severity!r}")

    def as_dict(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "rule": self.rule,
            "severity": self.severity,
            "subject": self.subject,
            "message": self.message,
        }
        if self.detail:
            payload["detail"] = self.detail
        if self.explanation:
            payload["explanation"] = self.explanation
        if self.suggested_fix:
            payload["suggested_fix"] = self.suggested_fix
        return payload

    def render(self) -> str:
        return f"[{self.severity:<5}] {self.rule:<9} {self.subject}: {self.message}"


class Findings:
    """Collects findings and answers questions about them."""

    def __init__(self) -> None:
        self._items: List[Finding] = []

    def add(
        self,
        rule: str,
        severity: str,
        subject: str,
        message: str,
        explanation: str = "",
        suggested_fix: str = "",
        **detail: Any,
    ) -> Finding:
        finding = Finding(
            rule=rule,
            severity=severity,
            subject=subject,
            message=message,
            detail=detail,
            explanation=explanation,
            suggested_fix=suggested_fix,
        )
        self._items.append(finding)
        return finding

    def error(self, rule: str, subject: str, message: str, **detail: Any) -> Finding:
        return self.add(rule, ERROR, subject, message, **detail)

    def warn(self, rule: str, subject: str, message: str, **detail: Any) -> Finding:
        return self.add(rule, WARN, subject, message, **detail)

    def info(self, rule: str, subject: str, message: str, **detail: Any) -> Finding:
        return self.add(rule, INFO, subject, message, **detail)

    def extend(self, others: Iterable[Finding]) -> None:
        self._items.extend(others)

    def replace_all(self, items: Iterable[Finding]) -> None:
        self._items = list(items)

    # -- queries ------------------------------------------------------------

    def __iter__(self):
        return iter(self._items)

    def __len__(self) -> int:
        return len(self._items)

    @property
    def all(self) -> Sequence[Finding]:
        return tuple(self._items)

    def of_severity(self, severity: str) -> List[Finding]:
        return [finding for finding in self._items if finding.severity == severity]

    @property
    def errors(self) -> List[Finding]:
        return self.of_severity(ERROR)

    @property
    def warnings(self) -> List[Finding]:
        return self.of_severity(WARN)

    @property
    def infos(self) -> List[Finding]:
        return self.of_severity(INFO)

    def sorted(self) -> List[Finding]:
        return sorted(self._items, key=lambda item: (SEVERITY_ORDER[item.severity], item.rule, item.subject))

    def has_errors(self) -> bool:
        return bool(self.errors)

    def rules_failed(self) -> List[str]:
        return sorted({finding.rule for finding in self.errors})

    def rules_passed(self, expected: Iterable[str]) -> List[str]:
        failed = set(self.rules_failed())
        return [rule for rule in expected if rule not in failed]

    def counts(self) -> Dict[str, int]:
        return {
            "total": len(self._items),
            "errors": len(self.errors),
            "warnings": len(self.warnings),
            "infos": len(self.infos),
        }

    def as_list(self) -> List[Dict[str, Any]]:
        return [finding.as_dict() for finding in self.sorted()]
