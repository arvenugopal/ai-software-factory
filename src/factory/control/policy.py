"""Declarative policy gate engine enforcing security, coverage, budget, and approval rules."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from factory.control.audit import AuditLogger
from factory.models import (
    CIReport,
    PolicyEvaluation,
    PolicyRuleResult,
    PolicySeverity,
)


@dataclass
class PolicyContext:
    ci_report: CIReport
    budget_exceeded: bool = False
    permission_violations: list[str] = field(default_factory=list)
    approved_checkpoints: set[str] = field(default_factory=set)
    required_checkpoints: set[str] = field(default_factory=lambda: {"plan"})


class PolicyEngine:
    """Evaluates rules from `policies/rules.yaml` deterministically."""

    def __init__(self, rules: list[dict[str, Any]], audit: AuditLogger | None = None) -> None:
        self._rules = rules
        self._audit = audit

    @classmethod
    def from_yaml(cls, path: Path, audit: AuditLogger | None = None) -> PolicyEngine:
        raw: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return cls(rules=list(raw.get("rules", [])), audit=audit)

    def _eval_rule(self, rule_id: str, ctx: PolicyContext) -> tuple[bool, str]:
        ci = ctx.ci_report
        if rule_id == "no_secrets_found":
            count = len(ci.secret_findings)
            if count > 0:
                return False, f"Detected {count} secret finding(s)"
            if ci.secret_scan.status == "fail":
                return False, ci.secret_scan.summary
            return True, "No secrets detected"

        if rule_id == "no_coverage_drop":
            if ci.coverage_percent < ci.baseline_coverage:
                return (
                    False,
                    f"Coverage dropped: {ci.coverage_percent:.1f}% < baseline "
                    f"{ci.baseline_coverage:.1f}%",
                )
            return (
                True,
                f"Coverage {ci.coverage_percent:.1f}% >= baseline {ci.baseline_coverage:.1f}%",
            )

        if rule_id == "lint_clean":
            return ci.lint.status == "pass", ci.lint.summary

        if rule_id == "unit_tests_pass":
            return ci.unit_tests.status == "pass", ci.unit_tests.summary

        if rule_id == "sast_no_high_or_critical":
            if ci.sast.status == "fail" or ci.sast.high_or_critical_count > 0:
                return (
                    False,
                    f"SAST reported {ci.sast.high_or_critical_count} HIGH/CRITICAL finding(s)",
                )
            return True, ci.sast.summary

        if rule_id == "dependency_vulns_block":
            if ci.dependency_scan.status == "fail":
                return False, ci.dependency_scan.summary
            return True, ci.dependency_scan.summary

        if rule_id == "budget_within_cap":
            if ctx.budget_exceeded:
                return False, "Token or USD budget cap exceeded"
            return True, "Budget within configured caps"

        if rule_id == "permission_violations_zero":
            if ctx.permission_violations:
                return (
                    False,
                    f"{len(ctx.permission_violations)} unauthorized action(s) recorded",
                )
            return True, "Zero permission violations"

        if rule_id == "human_approvals_complete":
            missing = sorted(ctx.required_checkpoints - ctx.approved_checkpoints)
            if missing:
                return False, f"Missing required human approval(s): {', '.join(missing)}"
            return True, "All required human approvals recorded"

        return True, f"Unknown rule {rule_id!r} skipped"

    def evaluate(self, ctx: PolicyContext) -> PolicyEvaluation:
        results: list[PolicyRuleResult] = []
        blocking_failures: list[str] = []
        warnings: list[str] = []

        for rule in self._rules:
            if not rule.get("enabled", True):
                continue
            rule_id = str(rule["id"])
            description = str(rule.get("description", ""))
            severity: PolicySeverity = "WARN" if rule.get("severity") == "WARN" else "BLOCK"
            passed, message = self._eval_rule(rule_id, ctx)
            results.append(
                PolicyRuleResult(
                    rule_id=rule_id,
                    description=description,
                    severity=severity,
                    passed=passed,
                    message=message,
                )
            )
            if not passed:
                if severity == "BLOCK":
                    blocking_failures.append(f"{rule_id}: {message}")
                else:
                    warnings.append(f"{rule_id}: {message}")

        evaluation = PolicyEvaluation(
            passed=len(blocking_failures) == 0,
            blocking_failures=blocking_failures,
            warnings=warnings,
            results=results,
        )
        if self._audit is not None:
            self._audit.record(
                event_type="policy_evaluation",
                actor="control-plane",
                action="policy.evaluate",
                decision="pass" if evaluation.passed else "fail",
                details={
                    "blocking_failures": blocking_failures,
                    "warnings": warnings,
                    "required_checkpoints": sorted(ctx.required_checkpoints),
                    "approved_checkpoints": sorted(ctx.approved_checkpoints),
                },
            )
        return evaluation
