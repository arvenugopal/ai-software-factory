"""Unit tests for Control Layer: identity/RBAC, budgets, kill switch, and audit chain."""

from __future__ import annotations

from pathlib import Path

import pytest

from factory.control import (
    AuditLogger,
    BudgetExceededError,
    BudgetTracker,
    KillSwitch,
    KillSwitchEngagedError,
    PermissionDeniedError,
    PermissionGuard,
)


def test_permission_guard_default_deny_and_protected_paths(tmp_path: Path, repo_root: Path) -> None:
    audit = AuditLogger(tmp_path / "audit.jsonl", run_id="perm-1")
    guard = PermissionGuard.from_yaml(repo_root / "policies" / "permissions.yaml", audit=audit)

    # Coder can write target source but cannot write tests or protected policies
    assert guard.authorize_write("coder", "demo_app/src/task_api/main.py").endswith("main.py")
    with pytest.raises(PermissionDeniedError):
        guard.authorize_write("coder", "demo_app/tests/test_tasks.py")
    with pytest.raises(PermissionDeniedError):
        guard.authorize_write("coder", "policies/rules.yaml")
    with pytest.raises(PermissionDeniedError):
        guard.authorize_write("coder", "../escape.py")

    # Planner is read-only
    with pytest.raises(PermissionDeniedError):
        guard.authorize_write("planner", "demo_app/src/task_api/main.py")

    # Tester writes tests only
    assert guard.authorize_write("tester", "demo_app/tests/test_new.py").endswith("test_new.py")
    with pytest.raises(PermissionDeniedError):
        guard.authorize_write("tester", "demo_app/src/task_api/main.py")

    # Release requires explicit approval
    with pytest.raises(PermissionDeniedError):
        guard.authorize_release("coder", release_approved=True)
    with pytest.raises(PermissionDeniedError):
        guard.authorize_release("release_manager", release_approved=False)
    guard.authorize_release("release_manager", release_approved=True)

    assert len(guard.violations) == 7


def test_budget_tracker_enforces_agent_and_run_caps(tmp_path: Path, repo_root: Path) -> None:
    audit = AuditLogger(tmp_path / "audit.jsonl", run_id="bud-1")
    tracker = BudgetTracker.from_yaml(
        repo_root / "policies" / "budgets.yaml",
        audit=audit,
        run_max_tokens_override=1500,
    )
    snap = tracker.check_and_record("planner", "mock-factory-v1", 600, 300)
    assert snap.run_total_tokens == 900
    assert snap.run_total_cost_usd > 0

    with pytest.raises(BudgetExceededError):
        tracker.check_and_record("coder", "mock-factory-v1", 500, 500)
    assert tracker.exceeded is True


def test_kill_switch_file_and_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    audit = AuditLogger(tmp_path / "audit.jsonl", run_id="ks-1")
    ks = KillSwitch(switch_file=tmp_path / "KILL_SWITCH", audit=audit)
    ks.assert_active("test")

    ks.engage("emergency drill", actor="oncall")
    with pytest.raises(KillSwitchEngagedError):
        ks.assert_active("coder")

    ks.clear(actor="oncall")
    ks.assert_active("coder")

    monkeypatch.setenv("FACTORY_KILL_SWITCH", "1")
    with pytest.raises(KillSwitchEngagedError):
        ks.assert_active("planner")


def test_audit_chain_detects_tampering(tmp_path: Path) -> None:
    log_path = tmp_path / "audit.jsonl"
    logger = AuditLogger(log_path, run_id="aud-1")
    logger.record(event_type="a", actor="u1", action="step1", decision="allow")
    logger.record(event_type="b", actor="u2", action="step2", decision="pass")

    ok, err = AuditLogger.verify_chain(log_path)
    assert ok and err is None

    # Tamper with the first record
    lines = log_path.read_text(encoding="utf-8").splitlines()
    lines[0] = lines[0].replace("step1", "tampered")
    log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    ok_after, err_after = AuditLogger.verify_chain(log_path)
    assert ok_after is False
    assert err_after is not None
