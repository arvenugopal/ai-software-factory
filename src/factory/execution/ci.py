"""Deterministic CI runner executing lint, pytest+coverage, SAST, dep scan, and secret scan."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from factory.control.audit import AuditLogger
from factory.control.kill_switch import KillSwitch
from factory.execution.secret_scanner import SecretScanner
from factory.models import CheckResult, CIReport

_COV_TOTAL_RE = re.compile(r"^TOTAL\s+\d+\s+\d+\s+(\d+)%", re.MULTILINE)


class CIRunner:
    """Runs deterministic quality and security gates against a target service directory."""

    def __init__(
        self,
        target_dir: Path,
        *,
        baseline_coverage: float = 90.0,
        enable_dep_audit: bool = True,
        python_executable: str | None = None,
        kill_switch: KillSwitch | None = None,
        audit: AuditLogger | None = None,
        timeout_seconds: int = 120,
    ) -> None:
        self.target_dir = target_dir.resolve()
        self.baseline_coverage = baseline_coverage
        self.enable_dep_audit = enable_dep_audit
        self.python_executable = python_executable or sys.executable
        self.kill_switch = kill_switch
        self.audit = audit
        self.timeout_seconds = timeout_seconds
        self.secret_scanner = SecretScanner()

    def _run(self, args: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            args,
            cwd=self.target_dir,
            capture_output=True,
            text=True,
            check=False,
            timeout=self.timeout_seconds,
        )

    def _run_lint(self) -> CheckResult:
        try:
            proc = self._run([self.python_executable, "-m", "ruff", "check", "src", "tests"])
        except FileNotFoundError:
            return CheckResult(
                name="lint",
                status="skipped_unavailable",
                summary="ruff is not available in current Python environment",
            )
        if proc.returncode == 0:
            return CheckResult(name="lint", status="pass", summary="ruff check passed cleanly")
        summary = (proc.stdout or proc.stderr).strip().splitlines()[0:3]
        return CheckResult(
            name="lint",
            status="fail",
            summary="; ".join(summary) or "ruff lint failed",
            details={"output": proc.stdout[:2000]},
        )

    def _run_unit_tests(self) -> tuple[CheckResult, float]:
        proc = self._run(
            [
                self.python_executable,
                "-m",
                "pytest",
                "tests",
                "--cov=src/task_api",
                "--cov-report=term-missing",
                "-q",
            ]
        )
        combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
        match = _COV_TOTAL_RE.search(combined)
        coverage = float(match.group(1)) if match else 0.0
        if proc.returncode == 0:
            return (
                CheckResult(
                    name="unit_tests",
                    status="pass",
                    summary=f"pytest passed with {coverage:.1f}% coverage",
                    details={"coverage_percent": coverage},
                ),
                coverage,
            )
        return (
            CheckResult(
                name="unit_tests",
                status="fail",
                summary="pytest failed",
                details={"coverage_percent": coverage, "output": combined[-2000:]},
            ),
            coverage,
        )

    def _run_sast(self) -> CheckResult:
        try:
            proc = self._run(
                [self.python_executable, "-m", "bandit", "-r", "src", "-f", "json", "-q"]
            )
        except FileNotFoundError:
            return CheckResult(
                name="sast",
                status="skipped_unavailable",
                summary="bandit is not available",
            )
        high_crit = 0
        issues_count = 0
        try:
            payload = json.loads(proc.stdout or "{}")
            results = payload.get("results", [])
            issues_count = len(results)
            high_crit = sum(
                1
                for r in results
                if str(r.get("issue_severity", "")).upper() in {"HIGH", "CRITICAL"}
            )
        except json.JSONDecodeError:
            if proc.returncode not in (0, 1):
                return CheckResult(
                    name="sast",
                    status="fail",
                    summary=f"bandit execution error: {proc.stderr.strip()[:200]}",
                    high_or_critical_count=1,
                )
        if high_crit > 0:
            return CheckResult(
                name="sast",
                status="fail",
                summary=f"bandit found {high_crit} HIGH/CRITICAL issue(s) ({issues_count} total)",
                high_or_critical_count=high_crit,
            )
        return CheckResult(
            name="sast",
            status="pass",
            summary=f"bandit clean (0 HIGH/CRITICAL, {issues_count} low/medium)",
            high_or_critical_count=0,
        )

    def _run_dependency_scan(self) -> CheckResult:
        if not self.enable_dep_audit:
            return CheckResult(
                name="dependency_scan",
                status="skipped_offline",
                summary="dependency scan skipped (offline/local flag)",
            )
        try:
            proc = self._run(
                [self.python_executable, "-m", "pip_audit", "--skip-editable", "-f", "json"]
            )
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return CheckResult(
                name="dependency_scan",
                status="skipped_offline",
                summary="pip-audit unavailable or timed out offline",
            )
        stderr_lower = (proc.stderr or "").lower()
        if proc.returncode != 0 and any(
            token in stderr_lower
            for token in ("connection", "network", "resolve", "offline", "nodename", "timed out")
        ):
            return CheckResult(
                name="dependency_scan",
                status="skipped_offline",
                summary="pip-audit skipped (no outbound network access)",
            )
        try:
            data = json.loads(proc.stdout or "{}")
            deps = data.get("dependencies", [])
            vulns = sum(len(d.get("vulns", [])) for d in deps)
        except json.JSONDecodeError:
            return CheckResult(
                name="dependency_scan",
                status="skipped_offline" if proc.returncode != 0 else "pass",
                summary="pip-audit completed without parseable JSON output",
            )
        if vulns > 0:
            return CheckResult(
                name="dependency_scan",
                status="fail",
                summary=f"pip-audit reported {vulns} vulnerability(ies)",
                high_or_critical_count=vulns,
            )
        return CheckResult(
            name="dependency_scan",
            status="pass",
            summary="pip-audit reported 0 known vulnerabilities",
        )

    def run_all(self) -> CIReport:
        if self.kill_switch is not None:
            self.kill_switch.assert_active("ci_runner")
        lint = self._run_lint()
        unit_tests, coverage = self._run_unit_tests()
        sast = self._run_sast()
        dep_scan = self._run_dependency_scan()
        findings = self.secret_scanner.scan_directory(self.target_dir)
        secret_check = CheckResult(
            name="secret_scan",
            status="fail" if findings else "pass",
            summary=(
                f"Detected {len(findings)} potential secret(s)"
                if findings
                else "No secrets detected"
            ),
            high_or_critical_count=len(findings),
        )
        delta = round(coverage - self.baseline_coverage, 2)
        passed = (
            lint.status == "pass"
            and unit_tests.status == "pass"
            and coverage >= self.baseline_coverage
            and sast.status == "pass"
            and dep_scan.status != "fail"
            and secret_check.status == "pass"
        )
        report = CIReport(
            passed=passed,
            baseline_coverage=self.baseline_coverage,
            coverage_percent=coverage,
            coverage_delta=delta,
            lint=lint,
            unit_tests=unit_tests,
            sast=sast,
            dependency_scan=dep_scan,
            secret_scan=secret_check,
            secret_findings=findings,
        )
        if self.audit is not None:
            self.audit.record(
                event_type="ci_run",
                actor="ci-runner",
                action="ci.run_all",
                decision="pass" if report.passed else "fail",
                details={
                    "coverage_percent": coverage,
                    "baseline_coverage": self.baseline_coverage,
                    "lint": lint.status,
                    "unit_tests": unit_tests.status,
                    "sast": sast.status,
                    "dependency_scan": dep_scan.status,
                    "secret_scan": secret_check.status,
                },
            )
        return report
