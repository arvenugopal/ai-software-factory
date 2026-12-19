"""Integration tests for LangGraph checkpoints, revise/reject paths, and bounded rework."""

from __future__ import annotations

from dataclasses import replace

from factory.config import FactorySettings
from factory.control import AuditLogger
from factory.llm import FaultInjection
from factory.orchestration import FactoryEngine, FactoryRuntime


def test_plan_revise_and_reject(factory_settings: FactorySettings) -> None:
    settings = replace(factory_settings, enable_dep_audit=False)
    spec = settings.specs_dir / "001-priority-filter.md"
    runtime = FactoryRuntime.create(run_id="it-revise", settings=settings)
    engine = FactoryEngine(runtime)
    try:
        engine.start(spec)
        pending = engine.pending_checkpoint()
        assert pending is not None and pending["checkpoint"] == "plan"

        # Request revision -> loops back to planner and pauses again at plan checkpoint
        engine.resume(decision="revise", actor="alice", comment="Clarify 422 edge case")
        pending2 = engine.pending_checkpoint()
        assert pending2 is not None and pending2["checkpoint"] == "plan"
        assert pending2["revision"] == 2

        # Reject -> halts cleanly
        state = engine.resume(decision="reject", actor="alice", comment="Defer sprint")
        assert state["status"] == "halted_plan_rejected"
        assert engine.pending_checkpoint() is None

        ok, err = AuditLogger.verify_chain(runtime.audit.log_path)
        assert ok, err
    finally:
        engine.close()


def test_reviewer_rework_loop_bounded(factory_settings: FactorySettings) -> None:
    settings = replace(factory_settings, enable_dep_audit=False, max_iterations=2)
    spec = settings.specs_dir / "001-priority-filter.md"
    runtime = FactoryRuntime.create(
        run_id="it-rework",
        settings=settings,
        faults=FaultInjection(force_review_changes=1),
    )
    engine = FactoryEngine(runtime)
    try:
        engine.start(spec)
        assert engine.pending_checkpoint()["checkpoint"] == "plan"  # type: ignore[index]

        state = engine.resume(decision="approve", actor="venugopal")
        assert state["iteration"] == 2
        assert engine.pending_checkpoint()["checkpoint"] == "pr"  # type: ignore[index]
        assert state["policy_evaluation"]["passed"] is True
        assert state["review_report"]["recommendation"] == "approve"
    finally:
        engine.close()
