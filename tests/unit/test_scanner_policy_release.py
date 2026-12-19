"""Unit tests for SecretScanner, PolicyEngine, and Release helpers."""

from __future__ import annotations

from pathlib import Path

from factory.control import PolicyContext, PolicyEngine
from factory.execution.release import bump_semver
from factory.execution.secret_scanner import SecretScanner
from factory.models import CheckResult, CIReport


def _clean_ci_report(coverage: float = 95.0, baseline: float = 90.0) -> CIReport:
    return CIReport(
        passed=True,
        baseline_coverage=baseline,
        coverage_percent=coverage,
        coverage_delta=coverage - baseline,
        lint=CheckResult(name="lint", status="pass", summary="ok"),
        unit_tests=CheckResult(name="unit_tests", status="pass", summary="ok"),
        sast=CheckResult(name="sast", status="pass", summary="ok"),
        dependency_scan=CheckResult(name="dependency_scan", status="pass", summary="ok"),
        secret_scan=CheckResult(name="secret_scan", status="pass", summary="ok"),
    )


def test_secret_scanner_detects_synthetic_patterns() -> None:
    scanner = SecretScanner()
    fake_aws = "".join(["AK", "IA", "IOSF", "ODNN", "7EXA", "MPLE"])
    fake_gh = "".join(["gh", "p_", "A" * 24])
    pem_hdr = "-----BEGIN " + "PRIVATE KEY-----"

    findings = scanner.scan_text(
        f'key = "{fake_aws}"\ntok = "{fake_gh}"\n{pem_hdr}\n', file_path="demo.py"
    )
    rules = {f.rule_id for f in findings}
    assert "aws_access_key_id" in rules
    assert "github_token" in rules
    assert "private_key_header" in rules

    benign = scanner.scan_text('API_KEY = "example_placeholder_value_123"\n', file_path="cfg.py")
    assert benign == []


def test_policy_engine_blocks_each_violation(repo_root: Path) -> None:
    engine = PolicyEngine.from_yaml(repo_root / "policies" / "rules.yaml")

    ok = engine.evaluate(
        PolicyContext(ci_report=_clean_ci_report(), approved_checkpoints={"plan", "pr"})
    )
    assert ok.passed is True

    # Coverage drop
    low_cov = engine.evaluate(
        PolicyContext(ci_report=_clean_ci_report(coverage=80.0, baseline=90.0))
    )
    assert not low_cov.passed
    assert any("no_coverage_drop" in f for f in low_cov.blocking_failures)

    # Secret found
    sec_ci = _clean_ci_report()
    sec_ci.secret_scan = CheckResult(
        name="secret_scan", status="fail", summary="found 1", high_or_critical_count=1
    )
    sec_eval = engine.evaluate(PolicyContext(ci_report=sec_ci))
    assert not sec_eval.passed
    assert any("no_secrets_found" in f for f in sec_eval.blocking_failures)

    # Budget exceeded
    bud_eval = engine.evaluate(PolicyContext(ci_report=_clean_ci_report(), budget_exceeded=True))
    assert not bud_eval.passed
    assert any("budget_within_cap" in f for f in bud_eval.blocking_failures)

    # Permission violations
    perm_eval = engine.evaluate(
        PolicyContext(ci_report=_clean_ci_report(), permission_violations=["coder:write:x"])
    )
    assert not perm_eval.passed
    assert any("permission_violations_zero" in f for f in perm_eval.blocking_failures)

    # Missing human approval
    appr_eval = engine.evaluate(
        PolicyContext(
            ci_report=_clean_ci_report(),
            approved_checkpoints={"plan"},
            required_checkpoints={"plan", "pr"},
        )
    )
    assert not appr_eval.passed
    assert any("human_approvals_complete" in f for f in appr_eval.blocking_failures)


def test_bump_semver() -> None:
    assert bump_semver("0.1.0", "patch") == "0.1.1"
    assert bump_semver("0.1.0", "minor") == "0.2.0"
    assert bump_semver("0.1.5", "major") == "1.0.0"
