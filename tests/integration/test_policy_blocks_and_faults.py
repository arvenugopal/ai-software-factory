"""Integration tests verifying policy blocks, budget hard-stops, and kill-switch halts."""

from __future__ import annotations

from dataclasses import replace

import pytest

from factory.config import FactorySettings
from factory.control import AuditLogger, BudgetExceededError, KillSwitchEngagedError
from factory.llm import FaultInjection
from factory.orchestration import FactoryEngine, FactoryRuntime


def test_injected_secret_blocks_pr_merge(factory_settings: FactorySettings) -> None:
    settings = replace(factory_settings, enable_dep_audit=False, max_iterations=1)
    spec = settings.specs_dir / "001-priority-filter.md"
    runtime = FactoryRuntime.create(
        run_id="it-secret",
        settings=settings,
        faults=FaultInjection(inject_secret=True),
    )
    engine = FactoryEngine(runtime)
    try:
        engine.start(spec)
        state = engine.resume(decision="approve", actor="venugopal")
        assert state["policy_evaluation"]["passed"] is False
        assert any(
            "no_secrets_found" in f for f in state["policy_evaluation"]["blocking_failures"]
        )

        # Even if human attempts to approve, deterministic gate blocks merge.
        after = engine.resume(decision="approve", actor="venugopal")
        assert after["status"] == "blocked_by_policy"
        assert runtime.git_mgr.list_tags() == []
    finally:
        engine.close()


def test_coverage_drop_blocks_pr_merge(factory_settings: FactorySettings) -> None:
    settings = replace(factory_settings, enable_dep_audit=False, max_iterations=1)
    spec = settings.specs_dir / "001-priority-filter.md"
    runtime = FactoryRuntime.create(
        run_id="it-cov",
        settings=settings,
        faults=FaultInjection(drop_coverage=True),
    )
    engine = FactoryEngine(runtime)
    try:
        engine.start(spec)
        state = engine.resume(decision="approve", actor="venugopal")
        assert state["policy_evaluation"]["passed"] is False
        assert any(
            "no_coverage_drop" in f for f in state["policy_evaluation"]["blocking_failures"]
        )
        after = engine.resume(decision="approve", actor="venugopal")
        assert after["status"] == "blocked_by_policy"
    finally:
        engine.close()


def test_sast_finding_blocks_pr_merge(factory_settings: FactorySettings) -> None:
    settings = replace(factory_settings, enable_dep_audit=False, max_iterations=1)
    spec = settings.specs_dir / "001-priority-filter.md"
    runtime = FactoryRuntime.create(
        run_id="it-sast",
        settings=settings,
        faults=FaultInjection(force_sast_issue=True),
    )
    engine = FactoryEngine(runtime)
    try:
        engine.start(spec)
        state = engine.resume(decision="approve", actor="venugopal")
        assert state["policy_evaluation"]["passed"] is False
        assert any(
            "sast_no_high_or_critical" in f
            for f in state["policy_evaluation"]["blocking_failures"]
        )
    finally:
        engine.close()


def test_budget_exceeded_halts_run(factory_settings: FactorySettings) -> None:
    settings = replace(factory_settings, enable_dep_audit=False)
    spec = settings.specs_dir / "001-priority-filter.md"
    runtime = FactoryRuntime.create(
        run_id="it-budget",
        settings=settings,
        faults=FaultInjection(inflate_tokens=50000),
    )
    engine = FactoryEngine(runtime)
    try:
        with pytest.raises(BudgetExceededError):
            engine.start(spec)
        assert runtime.budget.exceeded is True
        ok, err = AuditLogger.verify_chain(runtime.audit.log_path)
        assert ok, err
    finally:
        engine.close()


def test_kill_switch_halts_mid_run(factory_settings: FactorySettings) -> None:
    settings = replace(factory_settings, enable_dep_audit=False)
    spec = settings.specs_dir / "001-priority-filter.md"
    runtime = FactoryRuntime.create(run_id="it-kill", settings=settings)
    engine = FactoryEngine(runtime)
    try:
        engine.start(spec)
        assert engine.pending_checkpoint()["checkpoint"] == "plan"  # type: ignore[index]

        runtime.kill_switch.engage("incident stop", actor="sre-oncall")
        with pytest.raises(KillSwitchEngagedError):
            engine.resume(decision="approve", actor="venugopal")
    finally:
        engine.close()
